from EnderIOScripts import redstone_control
from EnderIOScripts.stirling.fuel import burn_ticks


DATA_KEY = "enderio:stirling_generator"
ENERGY_KEY = "enderio:stirling_energy"
ACTIVE_KEY = "enderio:active"


def energy_capacity(level):
    return 64000 * level * level


def generation_rate(level):
    return 40 * level


def fuel_efficiency(level):
    return 80 + 20 * level


def tick(state, energy, level, enabled, fuel, consume_fuel):
    """Match upstream's burn, ignition, then distribution order."""
    capacity = energy_capacity(level)
    remaining = state.get("burn_time", 0)
    duration = state.get("burn_duration", 0)
    if remaining > 0:
        remaining -= 1
        if energy < capacity:
            energy = min(capacity, energy + generation_rate(level))

    if not remaining and enabled and energy < capacity:
        # Java applies burn speed (3/8) and efficiency before rounding down.
        new_duration = burn_ticks(fuel) * 3 * fuel_efficiency(level) // 800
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
