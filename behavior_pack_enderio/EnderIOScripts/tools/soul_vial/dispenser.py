"""Correlate a vanilla dispenser debit with the item spawned at its mouth."""
from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.tools.soul_vial import TEMPLATE_AUX, VIAL, vial_aux
from EnderIOScripts.tools.soul_vial.inventory import DispenserExchange


class SoulVialDispenser(object):
    def __init__(self, vials):
        self.vials = vials
        self.server = vials.server
        self.enabled = vials.rules.get("enableDispensers", True)
        self.debits = {}
        self.drops = {}
        self.processing = False

    def accepts(self, name):
        return self.enabled and not self.processing and (name == VIAL or name in TEMPLATE_AUX)

    def face(self, dim, pos, require_power=False):
        if self.server.block_at(dim, pos) != "minecraft:dispenser":
            return None
        states = self.server.factory.CreateBlockState(self.server.level_id).GetBlockStates(pos, dim) or {}
        if require_power and not (states.get("triggered_bit") or self.server.redstone.GetBlockPoweredState(pos, dim)):
            return None
        facing = states.get("minecraft:facing_direction", states.get("facing_direction"))
        if facing in FACES:
            return FACES.index(facing)
        return facing if facing in range(6) else None

    def on_slot(self, args):
        old = args.get("oldItemDict")
        if not self.accepts(item_name(old)) or not args.get("pos") or args.get("slot") not in range(9):
            return
        new = args.get("newItemDict")
        after = stack_count(new) if item_name(new) not in (None, "minecraft:air") else 0
        if stack_count(old) != after + 1 or (after and (item_name(new) != item_name(old)
                                                       or vial_aux(new) != vial_aux(old))):
            return
        dim, pos = args["dimensionId"], tuple(args["pos"])
        face = self.face(dim, pos, require_power=True)
        if face is None:
            return
        self.debits[(dim, pos, args["slot"])] = (face, old, after)

    def on_drop(self, args):
        if not self.accepts(args.get("itemName")):
            return
        point = tuple(args["pos" + k] for k in "XYZ")
        self.drops[args["id"]] = (args["dimensionId"], args.get("auxValue"), point, args["itemName"])

    def update(self):
        if not self.debits and not self.drops:
            return
        # Both notifications can arrive in either order during the same tick.
        # Never infer an ejection solely from a hopper, hand or conduit move.
        debits, drops = self.debits, self.drops
        self.debits, self.drops = {}, {}
        if not debits or not drops:
            return
        matches, ambiguous = {}, set()
        for key, (face, old, after) in debits.items():
            dim, pos, slot = key
            mouth = tuple(a + 0.5 + 0.7 * step for a, step in zip(pos, OFFSETS[face]))
            raw_aux = old.get("newAuxValue", old.get("auxValue", 0))
            ids = [actor for actor, (d, aux, point, name) in drops.items()
                   if d == dim and name == item_name(old) and (aux is None or aux == raw_aux)
                   and sum((a - b) ** 2 for a, b in zip(point, mouth)) <= 0.32 ** 2]
            if len(ids) == 1:
                matches.setdefault(ids[0], []).append(key)
            elif ids:
                ambiguous.update(ids)
        self.processing = True
        try:
            for actor, keys in matches.items():
                if len(keys) != 1 or actor in ambiguous:
                    continue
                dim, pos, slot = keys[0]
                face, old, after = debits[keys[0]]
                if self.face(dim, pos) != face:
                    continue
                dest = adjacent(pos, face)
                if not self.server.chunks.CheckChunkState(dim, dest):
                    continue
                exchange = DispenserExchange(self.server, dim, pos, slot, drops[actor][2])
                if not exchange.reclaim(actor, old, after):
                    continue
                if self.vials.souls.is_empty_vial(exchange.original):
                    upper = tuple(n + 1 for n in dest)
                    for target in self.server.game.GetEntitiesInSquareArea(None, dest, upper, dim) or ():
                        if target != actor and self.vials.catch(exchange, target, dim):
                            break
                else:
                    self.vials.release_one(exchange, dim, dest)
        finally:
            self.processing = False
