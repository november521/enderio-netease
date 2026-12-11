"""Retain paid-for fluid when an external port accepts less than its simulation."""


WORLD_KEY = "enderio:pending_fluid"


class FluidReturns(object):
    def __init__(self, world):
        self.world = world
        self.records = world.GetExtraData(WORLD_KEY) or {}
        self.unsaved = False

    def save(self):
        self.unsaved = not self.world.SetExtraData(WORLD_KEY, self.records)
        return not self.unsaved

    @staticmethod
    def key(dimension, position, face):
        return "%s:%s:%s:%s:%s" % ((dimension,) + position + (face,))

    def blocks(self, dimension, position, face):
        return self.key(dimension, position, face) in self.records

    def stash(self, dimension, origin, target, stack):
        key = self.key(dimension, origin.position, origin.face)
        self.records[key] = {"dimension": dimension, "source": list(origin.position), "face": origin.face,
                             "target": list(target.position), "target_face": target.face,
                             "fluid": stack.fluid_id, "amount": stack.amount}
        if stack.components:
            self.records[key]["components"] = stack.components
        self.save()

    def retry(self, resolve, iml):
        if self.unsaved and not self.save():
            return
        for key, record in list(self.records.items()):
            if record.get("in_flight"):
                continue
            for pos, side in ((record["source"], record["face"]), (record["target"], record["target_face"])):
                port = resolve(record["dimension"], tuple(pos), side)
                stack = iml.create_fluid_stack(record["fluid"], record["amount"], record.get("components"))
                offered = port.fill(stack, simulate=True) if port else 0
                if not offered:
                    continue
                # Do not replay an ambiguous write on restart.
                record["in_flight"] = True
                if not self.save():
                    del record["in_flight"]
                    return
                record["amount"] -= port.fill(stack.copy_with_amount(offered))
                del record["in_flight"]
                if not record["amount"]:
                    del self.records[key]
                self.save()
                break
