from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.inventory import NativeInventory, ProcessingPort
from EnderIOScripts.machines.io_config import PULL
from EnderIOScripts.stirling import CAPACITOR_SLOT, FUEL_SLOT
from EnderIOScripts.stirling.fuel import burn_ticks


class Inventory(NativeInventory):
    single_slots = (CAPACITOR_SLOT,)

    def consume_fuel(self, stack):
        return self.write(FUEL_SLOT, dict(stack, count=stack["count"] - 1))


class FuelPort(ProcessingPort):
    def __init__(self, inventory):
        super(FuelPort, self).__init__(inventory, PULL, (FUEL_SLOT,), (), accepts)


def accepts(slot, stack, capacitor_installed=False):
    if slot not in (FUEL_SLOT, CAPACITOR_SLOT):
        return False
    if not stack or not stack.get("count", 0) or item_name(stack) == "minecraft:air":
        return True
    if slot == CAPACITOR_SLOT:
        return not capacitor_installed and capacitor_level(stack) > 0
    return burn_ticks(stack) > 0
