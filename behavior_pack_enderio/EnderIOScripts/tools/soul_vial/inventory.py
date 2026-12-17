from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial.soul import NBT_KEY, SOUL_KEY


def matches(stack, expected):
    if item_name(stack) != item_name(expected) or not stack or stack.get("count") != expected.get("count"):
        return False
    data = stack.get("userData") or {}
    wanted = expected.get("userData") or {}
    return all(data.get(k) == wanted.get(k) for k in (SOUL_KEY, NBT_KEY))


class BottleExchange(object):
    """Exchange one held bottle and retain the exact slot or drop for rollback."""
    def __init__(self, server, player, pos_type):
        self.server = server
        self.player = player
        self.items = server.factory.CreateItem(player)
        self.pos_type = pos_type
        self.slot = self.items.GetSelectSlotId()
        self.original = self.read(self.slot)
        self.other = None
        self.previous = None
        self.drop = None

    def read(self, slot):
        return self.items.GetPlayerItem(self.pos_type, slot, True)

    def write(self, slot, stack):
        if not stack or not stack.get("count"):
            return self.items.SetInvItemNum(slot, 0)
        key = (self.pos_type, slot)
        self.items.SetPlayerAllItems({key: stack})
        return matches(self.read(slot), stack)

    def reserve(self, result, dimension):
        count = self.original["count"]
        if count == 1:
            if self.write(self.slot, result):
                return True
            self.write(self.slot, self.original)
            return False

        # Keep the rest in hand. Only ordinary empty bottles can merge.
        free = None
        for slot in range(36):
            if slot == self.slot:
                continue
            current = self.read(slot)
            if not current or item_name(current) == "minecraft:air" or not current.get("count"):
                if free is None:
                    free = slot
            elif (item_name(current) == item_name(result) and not result.get("userData")
                  and not any(current.get(k) for k in ("userData", "extraId", "customTips", "enchantData"))
                  and current["count"] < 64):
                self.other, self.previous = slot, current
                break
        if self.other is None:
            self.other = free
        if self.other is not None:
            stack = dict(result, count=1 + (self.previous or {}).get("count", 0))
            if not self.write(self.other, stack):
                self.write(self.other, self.previous)
                return False
        else:
            pos = self.server.factory.CreatePos(self.player).GetFootPos()
            if pos is None:
                return False
            self.drop = self.server.CreateEngineItemEntity(result, dimension, pos)
            if not self.drop or self.drop == "-1":
                return False
            if not matches(self.items.GetDroppedItem(self.drop, True), result):
                self.server.DestroyEntity(self.drop)
                return False
        if self.items.SetInvItemNum(self.slot, count - 1):
            return True
        self.rollback()
        return False

    def rollback(self):
        if self.drop:
            self.server.DestroyEntity(self.drop)
        elif self.other is not None:
            self.write(self.other, self.previous)
        self.write(self.slot, self.original)
