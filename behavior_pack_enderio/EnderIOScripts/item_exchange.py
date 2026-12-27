from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.inventory import stack_identity


class HeldExchange(object):
    """Exchange one held item and retain the exact slot or drop for rollback."""
    size = 36
    stack_limit = 1

    @staticmethod
    def matches(actual, expected):
        return (bool(actual) and stack_count(actual) == stack_count(expected)
                and stack_identity(actual) == stack_identity(expected))

    def verify(self, actual, expected, slot):
        return self.matches(actual, expected)

    def can_merge(self, result):
        return self.stack_limit > 1

    def __init__(self, server, player, pos_type, pressed_slot):
        self.server = server
        self.player = player
        self.items = server.factory.CreateItem(player)
        self.pos_type = pos_type
        self.slot = self.items.GetSelectSlotId()
        # Never apply a delayed click to a different selected slot.
        selected = type(pressed_slot) is int and 0 <= pressed_slot < 9 and pressed_slot == self.slot
        self.original = self.read(self.slot) if selected else None
        self.reset()

    def reset(self):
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
        return self.verify(self.read(slot), stack, slot)

    def drop_position(self):
        return self.server.factory.CreatePos(self.player).GetFootPos()

    def debit(self, remainder):
        return (self.items.SetInvItemNum(self.slot, remainder["count"])
                and self.matches(self.read(self.slot), remainder))

    def reserve(self, result, dimension):
        count = self.original["count"]
        if count == 1:
            if self.write(self.slot, result):
                return True
            self.write(self.slot, self.original)
            return False

        # Keep the rest in hand.
        free = None
        for slot in range(self.size):
            if slot == self.slot:
                continue
            current = self.read(slot)
            if not current or item_name(current) == "minecraft:air" or not current.get("count"):
                if free is None:
                    free = slot
            elif (self.can_merge(result) and stack_identity(current) == stack_identity(result)
                  and current["count"] < self.stack_limit):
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
            pos = self.drop_position()
            if pos is None:
                return False
            self.drop = self.server.CreateEngineItemEntity(result, dimension, pos)
            if not self.drop or self.drop in ("-1", -1):
                return False
            if not self.verify(self.items.GetDroppedItem(self.drop, True), result, "drop"):
                self.server.DestroyEntity(self.drop)
                return False
        if self.debit(dict(self.original, count=count - 1)):
            return True
        self.rollback()
        return False

    def rollback(self):
        if self.drop:
            self.server.DestroyEntity(self.drop)
        elif self.other is not None:
            self.write(self.other, self.previous)
        self.write(self.slot, self.original)
