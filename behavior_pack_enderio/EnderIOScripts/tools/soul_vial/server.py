# -*- coding: utf-8 -*-
from math import sqrt
from random import uniform

import mod.server.extraServerApi as serverApi

from EnderIOScripts.api.soul.soul import Soul, entity_type, native_record, tag_value
from EnderIOScripts.block_faces import OFFSETS, adjacent
from EnderIOScripts.conduits.port_views import PORT_ACTOR_ID
from EnderIOScripts.foundation.entity_capture_utils import can_capture, mob_category
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial import FLUIDS, RESULT_EVENT, VIAL, empty_vial, vial_aux
from EnderIOScripts.tools.soul_vial.dispenser import SoulVialDispenser
from EnderIOScripts.tools.soul_vial.spawner import retarget
from EnderIOScripts.tools.soul_vial.inventory import (BottleExchange, filled_stack, update_vial_icon,
                                                     with_filled_layer)


class SoulVials(object):
    def __init__(self, server):
        self.captured_this_tick = set()
        self.released_this_tick = set()
        self.last_release = {}
        self.icon_slots = {}
        self.server = server
        self.factory = server.factory
        self.souls = server.souls
        self.rules = serverApi.GetModConfigJson("modconfigs/enderio_soul_vial.json")
        self.dispenser = SoulVialDispenser(self)

    def on_inventory_change(self, args):
        # Native templates already have their name, foil and full icon.
        stack = args.get("newItemDict")
        if item_name(stack) == VIAL and vial_aux(stack):
            self.icon_slots.setdefault(args["playerId"], set()).add(args["slot"])

    def play_effect(self, player, dimension, position, captured):
        if player is not None:
            self.server.NotifyToClient(player, RESULT_EVENT, {
                "dimension": dimension, "position": list(position), "captured": captured})

    def update(self):
        self.captured_this_tick.clear()
        self.released_this_tick.clear()
        if self.icon_slots:
            pending, self.icon_slots = self.icon_slots, {}
            area = serverApi.GetMinecraftEnum().ItemPosType.INVENTORY
            for player, slots in pending.items():
                items = self.factory.CreateItem(player)
                for slot in slots:
                    update_vial_icon(items, area, slot, self.souls)
                    # Writing the layer itself may have raised another event.
                    if player in self.icon_slots:
                        self.icon_slots[player].discard(slot)
        self.dispenser.update()

    def capture_point(self, player, target, dimension, point, reach):
        origin = self.factory.CreatePos(player).GetPos()
        if origin is None:
            return None
        if point is not None:
            if not isinstance(point, (list, tuple)) or len(point) != 3:
                return None
            if not all(type(n) in (int, float) and -40000000 < n < 40000000 for n in point):
                return None
            if sum((b - a) ** 2 for a, b in zip(origin, point)) > reach ** 2:
                return None
            if self.first_hit(player, dimension, origin, point, reach) == target:
                return point
        # A moving mob may no longer intersect the original ray. Recheck
        # against its current body, still stopping at the first obstruction.
        feet = self.factory.CreatePos(target).GetFootPos()
        size = self.factory.CreateCollisionBox(target).GetSize() if feet else None
        if not size:
            return None
        center = (feet[0], feet[1] + size[1] * 0.5, feet[2])
        if self.first_hit(player, dimension, origin, center, reach) == target:
            return center

    def is_fluid(self, dimension, pos, name):
        if name in FLUIDS:
            return True
        if not name or name.startswith("minecraft:") or not pos:
            return False
        # A waterlogged fence reports a liquid too. Only a matching primary
        # block may be skipped, including liquids supplied by other packs.
        liquid = self.server.blocks.GetLiquidBlock(tuple(pos), dimension)
        return bool(liquid and liquid.get("name") == name)

    def first_hit(self, player, dimension, origin, point, reach):
        delta = tuple(b - a for a, b in zip(origin, point))
        distance = sqrt(sum(n * n for n in delta))
        if not distance:
            return None
        direction = tuple(n / distance for n in delta)
        mode = serverApi.GetMinecraftEnum().RayFilterType.BothEntitiesAndBlock
        hits = serverApi.getEntitiesOrBlockFromRay(dimension, origin, direction, reach, True, mode) or ()
        for hit in hits:
            if hit.get("entityId") == player or hit.get("identifier") == PORT_ACTOR_ID:
                continue
            if not hit.get("entityId") and self.is_fluid(dimension, hit.get("pos"), hit.get("identifier")):
                continue
            return hit.get("entityId")

    def capture(self, args):
        player, target = args.get("__id__"), args.get("target")
        if not player or not isinstance(target, (str, type(u""))) or not target or target == player:
            return
        game_mode = self.server.game.GetPlayerGameType(player)
        if game_mode not in (0, 1, 2) or (self.factory.CreatePlayer(player).GetPlayerAbilities() or {}).get("attackmobs") is False:
            return
        exchange = BottleExchange(self.server, player, serverApi.GetMinecraftEnum().ItemPosType.INVENTORY,
                                  args.get("slot"))
        if not self.souls.is_empty_vial(exchange.original):
            return
        dimension = self.factory.CreateDimension(player).GetPlayerDimensionId()
        if dimension is None:
            return
        point = self.capture_point(player, target, dimension, args.get("point"), 6 if game_mode == 1 else 5)
        if point is None:
            return
        self.catch(exchange, target, dimension, player, point)

    def catch(self, exchange, target, dimension, player=None, point=None):
        # The dispenser may try another mob only before touching its inventory.
        if not target or target in self.captured_this_tick:
            return
        kind = self.factory.CreateEngineType(target)
        identifier = kind.GetEngineTypeStr()
        enum = serverApi.GetMinecraftEnum()
        if identifier == "minecraft:player":
            return
        if not identifier or not ((kind.GetEngineType() or 0) & enum.EntityType.Mob):
            return
        attrs = self.factory.CreateAttr(target)
        health = attrs.GetAttrValue(enum.AttrType.HEALTH)
        if health is None or health <= 0:
            return
        entity = entity_type(identifier)
        families = attrs.GetTypeFamily() or ()
        if not can_capture(entity, families, self.rules):
            return
        definitions = self.factory.CreateEntityDefinitions(target)
        nbt = definitions.GetEntityNBTTags()
        record = native_record(nbt)
        stored_type = tag_value(record, "identifier") if isinstance(record, dict) else None
        if not isinstance(stored_type, (str, type(u""))) or entity_type(stored_type) != entity:
            return
        leashed = definitions.GetLeashHolder() not in (None, "", "0", 0, "-1", -1)
        # GetRiders logs a native error for ordinary mobs without a rideable
        # component. Check links first, then distinguish passengers from other links.
        if definitions.GetEntityLinksTag() and self.factory.CreateRide(target).GetRiders():
            return
        if not leashed and tag_value(record, "LeasherID") not in (None, 0, "0", -1, "-1"):
            return
        template = self.souls.by_entity.get(entity) or Soul.of_type(entity, mob_category(families))
        custom_name = tag_value(record, "CustomName")
        if isinstance(custom_name, bytes):
            custom_name = custom_name.decode("utf-8", "replace")
        maximum = attrs.GetAttrMaxValue(enum.AttrType.HEALTH)
        try:
            soul = Soul.of(nbt, template.category, template.name)
            result = filled_stack(soul, health, maximum, custom_name, exchange.original)
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            print("[EnderIO][SoulVial] capture serialization failed {} {}".format(entity, type(error).__name__))
            return
        result = with_filled_layer(exchange.items, result)
        self.captured_this_tick.add(target)
        if not exchange.reserve(result, dimension):
            self.captured_this_tick.discard(target)
            return True
        lead = None
        removed = False
        try:
            # DestroyEntity is a discard, not a kill. Return the lead separately
            # and do not carry the old LeasherID into the recreated mob.
            if leashed:
                feet = self.factory.CreatePos(target).GetFootPos()
                if feet:
                    lead = self.server.CreateEngineItemEntity(
                        dict(newItemName="minecraft:lead", count=1, newAuxValue=0), dimension, feet)
                if not lead or lead in ("-1", -1):
                    lead = None
                    return True
            removed = self.server.DestroyEntity(target)
        finally:
            if not removed:
                self.captured_this_tick.discard(target)
                if lead:
                    self.server.DestroyEntity(lead)
                exchange.rollback()
        if removed:
            self.play_effect(player, dimension, point, True)
        else:
            print("[EnderIO][SoulVial] capture rollback: unable to remove {}".format(entity))
        return True

    def block_target(self, player, dimension, pos, face, click, reach):
        if (not isinstance(pos, (list, tuple)) or len(pos) != 3
                or not all(type(n) is int and -40000000 < n < 40000000 for n in pos)
                or (face is not None and (type(face) is not int or face not in range(6)))
                or not isinstance(click, (list, tuple)) or len(click) != 3
                or not all(type(n) in (int, float) and -0.01 <= n <= 1.01 for n in click)):
            return None
        origin = self.factory.CreatePos(player).GetPos()
        if not origin:
            return None
        # Aim just inside the clicked face. Validate both the first solid
        # block and which side faces the player, including slabs and stairs.
        normal = OFFSETS[face] if face is not None else (0, 0, 0)
        delta = tuple(p + c - 0.001 * step - a for p, c, step, a in zip(pos, click, normal, origin))
        distance = sqrt(sum(n * n for n in delta))
        if not 0 < distance <= reach + 0.01:
            return None
        block = self.server.block_at(dimension, tuple(pos))
        fluid = self.is_fluid(dimension, pos, block)
        if not fluid and (face is None or sum(n * step for n, step in zip(delta, normal)) >= 0):
            return None
        direction = tuple(n / distance for n in delta)
        mode = serverApi.GetMinecraftEnum().RayFilterType.OnlyBlocks
        hits = serverApi.getEntitiesOrBlockFromRay(dimension, origin, direction, reach, True, mode)
        for hit in hits or ():
            cell = tuple(hit.get("pos", ()))
            point = hit.get("hitPos")
            if cell != tuple(pos):
                if self.is_fluid(dimension, cell, hit.get("identifier")):
                    continue
                if fluid and point and sum((h-a)**2 for h, a in zip(point, origin)) > distance**2:
                    return block
                return None
            if not fluid and point and sum((p + c - h) ** 2 for p, c, h in zip(pos, click, point)) > 0.1 ** 2:
                return None
            return block
        # LiquidClipped can see a surface the ordinary block ray omits.
        return block if fluid else None

    def release(self, args):
        player, sequence = args.get("__id__"), args.get("sequence")
        if (not player or type(sequence) is not int or sequence <= self.last_release.get(player, 0)
                or player in self.released_this_tick):
            return
        self.last_release[player] = sequence
        mode = self.server.game.GetPlayerGameType(player)
        dimension = self.factory.CreateDimension(player).GetPlayerDimensionId()
        if mode not in (0, 1, 2) or dimension is None or dimension != args.get("dimension"):
            return
        exchange = BottleExchange(self.server, player, serverApi.GetMinecraftEnum().ItemPosType.INVENTORY,
                                  args.get("slot"))
        aux = vial_aux(exchange.original)
        if not aux or aux != args.get("aux"):
            return
        pos, face = args.get("pos"), args.get("face")
        block = self.block_target(player, dimension, pos, face, args.get("click"), 6 if mode == 1 else 5)
        if not block or block == "minecraft:air":
            return
        self.released_this_tick.add(player)
        if block == "minecraft:mob_spawner" and self.rules.get("allowSpawners"):
            abilities = self.factory.CreatePlayer(player).GetPlayerAbilities() or {}
            if mode == 2 or not abilities.get("build"):
                return
            self.release_one(exchange, dimension, tuple(pos), player, spawner=True)
        else:
            # If the surface itself was picked (e.g. deep water), put the
            # mob in that cell. A solid floor still uses its adjacent face.
            dest = tuple(pos) if self.is_fluid(dimension, pos, block) else adjacent(pos, face)
            self.release_one(exchange, dimension, dest, player)

    def release_one(self, exchange, dimension, dest, player=None, spawner=False):
        soul = self.souls.get_vial_soul(exchange.original)
        if not soul:
            return
        if not self.server.chunks.CheckChunkState(dimension, dest):
            return
        x, y, z = dest
        position = (x + 0.5, float(y), z + 0.5)
        rotation = (0.0, uniform(-180, 180))
        tag = None
        if not spawner and soul.has_snapshot:
            try:
                tag = soul.spawn_tag(position, rotation)
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                print("[EnderIO][SoulVial] invalid snapshot {} {}".format(soul.native_type, type(error).__name__))
                return
        if not exchange.reserve(empty_vial(), dimension):
            return
        success = False
        try:
            if spawner:
                success = retarget(self.server.blocks, dimension, dest, soul.native_type)
            else:
                if tag is not None:
                    spawned = self.server.CreateEngineEntityByNBT(tag, position, rotation, dimension)
                else:
                    spawned = self.server.CreateEngineEntityByTypeStr(soul.native_type, position, rotation, dimension)
                success = bool(spawned and spawned not in ("-1", -1))
        finally:
            if not success:
                exchange.rollback()
        if success:
            self.play_effect(player, dimension, position, False)
        else:
            print("[EnderIO][SoulVial] release rollback for {}".format(soul.native_type))
