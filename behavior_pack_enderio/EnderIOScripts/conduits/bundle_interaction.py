import mod.server.extraServerApi as serverApi

from EnderIOScripts.block_faces import adjacent
from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCKS, item_part, family_part, ITEM_PARTS, PART_ITEMS, REDSTONE_HOST, REDSTONE_PART,
    install_part, remove_part,
)
from EnderIOScripts.conduits.host_state import update_host
from EnderIOScripts.conduits.layout import pick_part, pick_family
from EnderIOScripts.conduits.mining import MiningHints
from EnderIOScripts.conduits.port_views import chunk_key, face_mode
from EnderIOScripts.item_stack import item_name


def part_stack(part):
    return {"newItemName": PART_ITEMS[part], "newAuxValue": 0, "count": 1}


class BundleInteraction(object):
    """Modify one component; leave ordinary single-block placement and harvest to the engine."""

    def __init__(self, network):
        self.network = network
        self.server = network.server
        self.mining = MiningHints(network)
        self.handled = {}

    def on_block_use(self, args):
        if not args.get("cancel"):
            self.use_on(args, args["playerId"], "cancel", "block")

    def on_item_use(self, args):
        if not args.get("ret"):
            self.use_on(args, args["entityId"], "ret", "item")

    def use_on(self, args, player, cancel_key, source):
        part = ITEM_PARTS.get(item_name(args.get("itemDict")))
        if part is None:
            return
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        block = args["blockName"]
        if block not in BUNDLE_BLOCKS and args.get("face") in range(6):
            position = adjacent(position, args["face"])
            block = self.server.block_at(dimension, position)
        if block in BUNDLE_BLOCKS and self.try_install(player, part, dimension, position, block, source):
            args[cancel_key] = True

    def on_place(self, args):
        part = ITEM_PARTS.get(args["fullName"])
        if args.get("cancel") or part is None or args.get("face") not in range(6):
            return
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        block = self.server.block_at(dimension, position)
        if block not in BUNDLE_BLOCKS:
            # Placement supplies the destination; use the support behind its clicked face.
            position = adjacent(position, args["face"] ^ 1)
            block = self.server.block_at(dimension, position)
        if block in BUNDLE_BLOCKS and self.try_install(args["entityId"], part, dimension, position, block, "place"):
            args["cancel"] = True

    def try_install(self, player, part, dimension, position, block, source):
        key = (player, dimension, position, part)
        if key in self.handled and self.handled[key] != source:
            return True
        old = self.network.get_or_create_bundle(dimension, position)
        if old is None:
            return
        update, replaced = install_part(old, part)
        if update is None:
            # Using the same conduit again should place the next segment normally.
            return
        self.handled[key] = source
        if not self.can_edit(player, "build"):
            return True
        items = self.server.factory.CreateItem(player)
        slot = items.GetSelectSlotId()
        stack = items.GetPlayerItem(serverApi.GetMinecraftEnum().ItemPosType.INVENTORY, slot, True)
        if item_name(stack) != PART_ITEMS[part] or not stack.get("count"):
            return True
        creative = self.server.game.GetPlayerGameType(player) == 1
        if not creative and not items.SetInvItemNum(slot, stack["count"] - 1):
            return True
        if not self.commit(dimension, position, block, update):
            if not creative:
                self.return_one(items, player, dimension, position, part)
        elif replaced and not creative:
            self.return_one(items, player, dimension, position, replaced)
        return True

    def can_edit(self, player, ability):
        permissions = self.server.factory.CreatePlayer(player).GetPlayerAbilities()
        return bool(permissions and permissions.get(ability) and self.server.game.GetPlayerGameType(player) in (0, 1))

    def return_one(self, items, player, dimension, position, part):
        stack = part_stack(part)
        if not items.SpawnItemToPlayerInv(stack, player):
            self.network.drop_items(dimension, position, (stack,))

    def commit(self, dimension, position, block, bundle):
        host = block
        if block == REDSTONE_HOST and REDSTONE_PART not in bundle["parts"]:
            host = PART_ITEMS[sorted(bundle["parts"])[0]]
        if not update_host(self.network, dimension, position, block, host, bundle):
            return False
        self.network.energy.invalidate()
        self.network.initialize_bundle(dimension, position)
        self.network.queue_port_refresh(dimension, position)
        return True

    def on_break(self, args):
        block = args["fullName"]
        if args.get("cancel") or block not in BUNDLE_BLOCKS:
            return
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        bundle = self.network.read_bundle(dimension, position)
        if not bundle or len(bundle["parts"]) <= 1:
            return
        # A normal break of a bundle removes only the conduit under the cursor.
        args["cancel"] = True
        player = args["playerId"]
        if not self.can_edit(player, "mine"):
            return
        part = self.pick(player, dimension, position, block, bundle)
        if not part:
            return
        self.network.menu.invalidate(dimension, position)
        bundle = self.network.read_bundle(dimension, position)
        update = remove_part(bundle, part) if bundle else None
        if update is None:
            return
        filters = self.network.installed_filters.get((dimension, position), {}) if part == item_part(bundle) else {}
        if self.commit(dimension, position, block, update):
            drops = list(filters.values())
            if self.server.game.GetPlayerGameType(player) != 1 and args.get("spawnResources", True):
                drops.append(part_stack(part))
            self.network.drop_items(dimension, position, drops)

    def pick(self, player, dimension, position, block, bundle):
        ray = self.mining.take(player, dimension, position, block, bundle)
        if ray is None:
            factory = self.server.factory
            origin = factory.CreatePos(player).GetPos()
            rotation = factory.CreateRot(player).GetRot()
            if not origin or not rotation:
                return None
            ray = origin, serverApi.GetDirFromRot(rotation)
        self.network.refresh_ports(dimension, position)
        row = self.network.views.chunks.get(chunk_key(dimension, position), {}).get(position)
        if not row or len(row) < 8:
            return None
        if len(row) > 8:
            family = pick_family(ray[0], ray[1], position, row)
            return family_part(bundle, family) if family else None
        item = row[3] | sum(1 << face for face in range(6) if face_mode(row[0], face))
        energy = row[5] | sum(1 << face for face in range(6) if face_mode(row[4], face))
        selected = pick_part(ray[0], ray[1], position, item, energy)
        return family_part(bundle, selected) if selected else None
