from EnderIOScripts.item_stack import item_name
from EnderIOScripts.stirling import CAPACITOR_SLOT, FUEL_SLOT
from EnderIOScripts.stirling.fuel import burn_ticks
from EnderIOScripts.stirling.machine import has_capacitor


class Inventory(object):
    def __init__(self, items, dimension, position):
        self.items = items
        self.dimension = dimension
        self.position = position

    def read(self, slot):
        stack = self.items.GetContainerItem(self.position, slot, self.dimension, True)
        return stack if stack and stack.get("count", 0) > 0 and item_name(stack) != "minecraft:air" else None

    def write(self, slot, stack):
        return self.items.SpawnItemToContainer(stack or {}, slot, self.position, self.dimension)

    def consume_fuel(self, stack):
        return self.write(FUEL_SLOT, dict(stack, count=stack["count"] - 1))

    def limit(self, stack):
        info = self.items.GetItemBasicInfo(item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0))) or {}
        return info.get("maxStackSize", 64)


class FuelPort(object):
    """Expose the block's real fuel slot, never the capacitor slot."""

    def __init__(self, inventory):
        self.inventory = inventory

    def get_slots(self):
        return (FUEL_SLOT,)

    def get_slot_key(self, slot):
        return self.inventory.dimension, self.inventory.position, slot

    def get_slot_limit(self, slot):
        return 64 if slot == FUEL_SLOT else 0

    def get_stack(self, slot):
        return self.inventory.read(slot) if slot == FUEL_SLOT else None

    def extract(self, slot, count, simulate=False):
        return None

    def insert(self, slot, stack, simulate=False):
        if slot != FUEL_SLOT or not burn_ticks(stack) or (stack or {}).get("count", 0) <= 0:
            return stack
        current = self.get_stack(slot)
        if current and stack_identity(current) != stack_identity(stack):
            return stack
        stored = current["count"] if current else 0
        accepted = min(stack["count"], self.inventory.limit(stack) - stored)
        if accepted <= 0:
            return stack
        if not simulate and not self.inventory.write(slot, dict(current or stack, count=stored + accepted)):
            return stack
        remainder = stack["count"] - accepted
        return dict(stack, count=remainder) if remainder else None


def stack_identity(stack):
    return (item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0)),
            stack.get("userData") or {}, stack.get("extraId") or "",
            stack.get("customTips") or "", stack.get("enchantData") or [])


def accepts(slot, stack):
    if slot not in (FUEL_SLOT, CAPACITOR_SLOT):
        return False
    if not stack or not stack.get("count", 0) or item_name(stack) == "minecraft:air":
        return True
    return has_capacitor(stack) if slot == CAPACITOR_SLOT else burn_ticks(stack) > 0
