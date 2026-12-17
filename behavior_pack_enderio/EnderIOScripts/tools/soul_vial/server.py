# -*- coding: utf-8 -*-
from math import sqrt
from random import uniform

import mod.server.extraServerApi as serverApi

from EnderIOScripts.block_faces import adjacent
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.soul_binder.recipes import CONFIG as BINDING_CONFIG
from EnderIOScripts.tools.soul_vial import EMPTY, FILLED
from EnderIOScripts.tools.soul_vial.inventory import BottleExchange
from EnderIOScripts.tools.soul_vial.soul import ALIASES, NATIVE_TYPES, contents, entity_snapshot, filled_stack


def tag_value(record, key):
    value = record.get(key)
    return value.get("__value__", value.get("value")) if isinstance(value, dict) else value


def native_record(nbt):
    return nbt.get("__value__", nbt) if isinstance(nbt, dict) else {}


class SoulVials(object):
    def __init__(self, server):
        self.captured_this_tick = set()
        self.server = server
        self.factory = server.factory
        self.samples = serverApi.GetModConfigJson(BINDING_CONFIG)["vials"]
        self.by_entity = {v["entity"]: v for v in self.samples.values()}
        self.rules = serverApi.GetModConfigJson("modconfigs/enderio_soul_vial.json")

    def tip(self, player, message):
        self.factory.CreateMsg(player).NotifyOneMessage(player, message.encode("utf-8"))

    def target_visible(self, player, target, dimension, point, reach):
        if not isinstance(point, (list, tuple)) or len(point) != 3:
            return False
        if not all(type(n) in (int, float) and -40000000 < n < 40000000 for n in point):
            return False
        origin = self.factory.CreatePos(player).GetPos()
        if origin is None:
            return False
        delta = tuple(b - a for a, b in zip(origin, point))
        distance = sqrt(sum(n * n for n in delta))
        if not 0 < distance <= reach:
            return False
        direction = tuple(n / distance for n in delta)
        mode = serverApi.GetMinecraftEnum().RayFilterType.BothEntitiesAndBlock
        hits = serverApi.getEntitiesOrBlockFromRay(dimension, origin, direction, reach, True, mode) or ()
        return next((hit.get("entityId") for hit in hits if hit.get("entityId") != player), None) == target

    def capture(self, args):
        player, target = args.get("__id__"), args.get("target")
        if not player or not isinstance(target, (str, type(u""))) or not target or target == player or target in self.captured_this_tick:
            return
        game_mode = self.server.game.GetPlayerGameType(player)
        if game_mode not in (0, 1, 2) or (self.factory.CreatePlayer(player).GetPlayerAbilities() or {}).get("attackmobs") is False:
            return
        exchange = BottleExchange(self.server, player, serverApi.GetMinecraftEnum().ItemPosType.INVENTORY)
        if item_name(exchange.original) != EMPTY:
            return
        dimension = self.factory.CreateDimension(player).GetPlayerDimensionId()
        if dimension is None or not self.target_visible(player, target, dimension, args.get("point"), 6 if game_mode == 1 else 5):
            return
        kind = self.factory.CreateEngineType(target)
        identifier = kind.GetEngineTypeStr()
        enum = serverApi.GetMinecraftEnum()
        if not identifier or not ((kind.GetEngineType() or 0) & enum.EntityType.Mob):
            return
        attrs = self.factory.CreateAttr(target)
        health = attrs.GetAttrValue(enum.AttrType.HEALTH)
        if health is None or health <= 0:
            return
        entity = ALIASES.get(identifier, identifier)
        families = attrs.GetTypeFamily() or ()
        blocked = entity in self.rules["blacklist"] or "boss" in families or "capturing_not_supported" in families
        if entity in ("minecraft:player", "minecraft:ender_dragon") or (blocked and entity not in self.rules["whitelist"]):
            self.tip(player, u"灵魂瓶无法捕捉这种生物")
            return
        definitions = self.factory.CreateEntityDefinitions(target)
        nbt = definitions.GetEntityNBTTags()
        record = native_record(nbt)
        if not isinstance(record, dict) or tag_value(record, "identifier") != identifier:
            self.tip(player, u"无法读取实体数据，生物仍在原处")
            return
        leashed = definitions.GetLeashHolder() not in (None, "", "-1", -1)
        if leashed or self.factory.CreateRide(target).GetRiders() or tag_value(record, "LeasherID") not in (None, 0, -1, "-1"):
            self.tip(player, u"请先解开拴绳或让乘客下坐骑")
            return
        info = self.by_entity.get(entity)
        if info is None:
            category = "misc"
            if "monster" in families:
                category = "monster"
            elif "animal" in families:
                category = "creature"
            info = {"entity": entity, "name": entity, "category": category}
        custom_name = tag_value(record, "CustomName")
        if isinstance(custom_name, bytes):
            custom_name = custom_name.decode("utf-8", "replace")
        # Upstream Soul drops movement, damage timers and identity before storing a mob.
        # Keep the native identifier, which CreateEngineEntityByNBT needs.
        for key in ("Air", "Brain", "DeathTime", "FallDistance", "FallFlying", "HurtByTimestamp",
                    "HurtTime", "Motion", "OnGround", "PortalCooldown", "Pos", "Rotation",
                    "SleepingX", "SleepingY", "SleepingZ", "UniqueID", "LeasherID"):
            record.pop(key, None)
        try:
            result = filled_stack(info, nbt, health, attrs.GetAttrMaxValue(enum.AttrType.HEALTH), custom_name)
        except (TypeError, ValueError, UnicodeError):
            self.tip(player, u"无法保存实体数据，生物仍在原处")
            return
        if not exchange.reserve(result, dimension):
            self.tip(player, u"装瓶失败，生物仍在原处")
            return
        self.captured_this_tick.add(target)
        try:
            removed = self.server.DestroyEntity(target)
        except Exception:
            self.captured_this_tick.discard(target)
            exchange.rollback()
            raise
        if not removed:
            self.captured_this_tick.discard(target)
            exchange.rollback()

    def release(self, args):
        name = item_name(args.get("itemDict"))
        if args.get("ret") or (name != FILLED and name not in self.samples):
            return
        args["ret"] = True
        player = args["entityId"]
        face = args.get("face")
        if face not in range(6) or self.server.game.GetPlayerGameType(player) not in (0, 1, 2):
            return
        dimension = self.factory.CreateDimension(player).GetPlayerDimensionId()
        if dimension != args.get("dimensionId"):
            return
        exchange = BottleExchange(self.server, player, serverApi.GetMinecraftEnum().ItemPosType.INVENTORY)
        if item_name(exchange.original) != name:
            return
        soul = contents(exchange.original, self.samples)
        nbt = entity_snapshot(exchange.original) if name == FILLED else None
        record = native_record(nbt)
        native = tag_value(record, "identifier") if isinstance(record, dict) else None
        if not soul or (name == FILLED and (not native or ALIASES.get(native, native) != soul["entity"])):
            self.tip(player, u"灵魂瓶数据不完整，已保留原瓶")
            return
        x, y, z = adjacent((args["x"], args["y"], args["z"]), face)
        position, rotation = (x + 0.5, y, z + 0.5), (0, uniform(-180, 180))
        if not exchange.reserve(dict(newItemName=EMPTY, newAuxValue=0, count=1), dimension):
            return
        try:
            if nbt:
                spawned = self.server.CreateEngineEntityByNBT(nbt, position, rotation, dimension)
            else:
                native = NATIVE_TYPES.get(soul["entity"], soul["entity"])
                spawned = self.server.CreateEngineEntityByTypeStr(native, position, rotation, dimension)
        except Exception:
            exchange.rollback()
            raise
        if not spawned or spawned == "-1":
            exchange.rollback()
            self.tip(player, u"放生失败，已保留原瓶")
