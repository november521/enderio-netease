from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.inventory import NativeInventory, stack_identity
from EnderIOScripts.stirling import CAPACITOR_SLOT, FUEL_SLOT
from EnderIOScripts.stirling.fuel import burn_ticks


class Inventory(NativeInventory):
    def consume_fuel(self, stack):
        return self.write(FUEL_SLOT, dict(stack, count=stack["count"] - 1))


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


def accepts(slot, stack, capacitor_installed=False):
    if slot not in (FUEL_SLOT, CAPACITOR_SLOT):
        return False
    if not stack or not stack.get("count", 0) or item_name(stack) == "minecraft:air":
        return True
    if slot == CAPACITOR_SLOT:
        return not capacitor_installed and capacitor_level(stack) > 0
    return burn_ticks(stack) > 0
