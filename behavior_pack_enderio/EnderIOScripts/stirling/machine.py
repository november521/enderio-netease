from EnderIOScripts import redstone_control
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.stirling import BASIC_CAPACITOR
from EnderIOScripts.stirling.fuel import burn_ticks


DATA_KEY = "enderio:stirling_generator"
ENERGY_KEY = "enderio:stirling_energy"
ACTIVE_KEY = "enderio:active"
CAPACITY = 64000
GENERATION = 40
EFFICIENCY = 100


def has_capacitor(stack):
    return item_name(stack) == BASIC_CAPACITOR and stack.get("count") == 1


def tick(state, energy, installed, enabled, fuel, consume_fuel):
    """Match upstream's burn, ignition, then distribution order."""
    remaining = state.get("burn_time", 0)
    duration = state.get("burn_duration", 0)
    if remaining > 0:
        remaining -= 1
        if installed:
            energy = min(CAPACITY, energy + GENERATION)

    if not remaining and enabled and installed and energy < CAPACITY:
        new_duration = burn_ticks(fuel) * 3 // 8
        if new_duration > 0 and consume_fuel():
            remaining = duration = new_duration

    state["burn_time"] = remaining
    state["burn_duration"] = duration
    return energy


def distribute_energy(storage, receivers):
    remaining = storage.get_energy_stored()
    for index, receiver in enumerate(receivers):
        if not remaining:
            break
        count = len(receivers) - index
        share = remaining if remaining <= count else remaining // count
        accepted = receiver.receive_energy(share)
        if accepted:
            remaining -= storage.extract_energy(accepted)


def read_state(data):
    state = dict(data[DATA_KEY] or {})
    state.setdefault("redstone", redstone_control.ALWAYS_ACTIVE)
    state.setdefault("faces", {})
    return state
