from EnderIOScripts import redstone_control
from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.process_state import crafting_progress


DATA_KEY = "enderio:alloy_smelter"
ENERGY_KEY = "enderio:alloy_energy"
ACTIVE_KEY = "enderio:active"
CAPACITY = 64000
USAGE = 20
MODES = ("furnace", "all", "alloys")


def read_state(data):
    state = dict(data[DATA_KEY] or {})
    state.setdefault("redstone", redstone_control.ALWAYS_ACTIVE)
    state.setdefault("faces", {})
    state.setdefault("mode", "all")
    task = state.get("task")
    if task and isinstance(task.get("inputs"), list):
        # Older builds used a [name, aux] pair or None at each slot.
        signatures = {str(slot): {"name": pair[0], "aux": pair[1]}
                      for slot, pair in enumerate(task["inputs"]) if pair}
        state["task"] = dict(task, inputs=signatures)
    return state


def input_types(inputs):
    # BlockEntityData requires homogeneous lists. Use named fields and omit
    # empty slots so even a single input can be persisted by the engine.
    return {str(slot): {"name": item_name(stack), "aux": stack.get("newAuxValue", stack.get("auxValue", 0))}
            for slot, stack in enumerate(inputs) if stack}


def advance(state, energy, level, enabled, inputs, find):
    """Calculate paid progress; the server commits it before touching inventory."""
    task = state.get("task")
    if task and task.get("mode") != state["mode"]:
        candidate = find(inputs, state["mode"])
        if candidate and all(task[key] == candidate[key] for key in ("output", "energy", "consume")):
            state["task"] = task = dict(task, mode=state["mode"])
        else:
            del state["task"]
            task = None
    if task and (task["inputs"] != input_types(inputs) or
                 any(stack_count(s) < count for s, count in zip(inputs, task["consume"]))):
        del state["task"]
        task = None
    if not enabled:
        return energy, "redstone"
    if not level:
        return energy, "capacitor"
    if not task:
        if not any(inputs):
            return energy, "empty"
        if not energy:
            return energy, "energy"
        recipe = find(inputs, state["mode"])
        if not recipe:
            return energy, "empty"
        task = dict(recipe, inputs=input_types(inputs), spent=0, mode=state["mode"])
    remaining = task["energy"] - task["spent"]
    if remaining and not energy:
        return energy, "energy"
    used = min(remaining, USAGE * level * level, energy)
    task = dict(task, spent=task["spent"] + used)
    state["task"] = task
    if task["spent"] >= task["energy"]:
        return energy - used, "ready"
    return energy - used, "active"


def snapshot(state, energy, level, reason, facing, completed=False):
    task = state.get("task")
    status = {"active": "active", "redstone": "disabled", "empty": "idle"}.get(reason, "error")
    capacity = CAPACITY * level * level
    return dict(mode=state["mode"], redstone=state["redstone"], faces=state["faces"], energy=min(energy, capacity),
                installed=bool(level), capacity=capacity, usage=USAGE * level * level,
                progress=crafting_progress(state, completed),
                progress_input=item_name(task["output"]) if task else "", completed=completed,
                status=status, reasons=[reason], active=reason == "active", facing=facing)
