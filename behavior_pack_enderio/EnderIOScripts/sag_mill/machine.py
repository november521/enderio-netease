from EnderIOScripts.machines.process_state import ProcessState
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.sag_mill.grinding_balls import apply_wear, remaining_fraction
from EnderIOScripts.sag_mill.recipes import roll_task


DATA_KEY = "enderio:sag_mill"
ACTIVE_KEY = "enderio:active"
CAPACITY = 64000
USAGE = 20


STATE = ProcessState(DATA_KEY, ("active", "delivery"))


def advance(state, level, enabled, stack, find_recipe):
    state = dict(state)
    task = state.get("task")
    name = item_name(stack)
    aux = stack.get("newAuxValue", stack.get("auxValue", 0)) if stack else 0
    if task and (name != task["input"] or aux != task["aux"]):
        del state["task"]
        task = None
    if not enabled:
        return state, "redstone"
    if not level:
        return state, "capacitor"
    if not name:
        return state, "empty"
    energy = state["energy"]
    ball = state.get("active", {})
    if task is None:
        if not energy:
            return state, "energy"
        recipe = find_recipe(stack)
        if recipe is None:
            return state, "empty"
        task = dict(roll_task(recipe, ball), input=name, aux=aux, spent=0)
    required = task["energy"] - task["spent"]
    if required and not energy:
        return state, "energy"
    used = min(required, energy, USAGE * level * level)
    state["energy"] = energy - used
    state["task"] = dict(task, spent=task["spent"] + used)
    if ball:
        active = apply_wear(ball, task["bonus"], used)
        if active:
            state["active"] = active
        else:
            del state["active"]
    return state, "ready" if used == required else "active"


def snapshot(state, level, reason, facing, completed):
    task = state.get("task")
    ball = state.get("active", {})
    status = {"active": "active", "redstone": "disabled", "empty": "idle"}.get(reason, "error")
    capacity = CAPACITY * level * level
    # Successful delivery clears the task before the menu is sampled.
    progress = float(task["spent"]) / max(1, task["energy"]) if task else float(completed)
    return dict(redstone=state["redstone"], faces=state["faces"], installed=bool(level),
                energy=min(state["energy"], capacity), capacity=capacity, usage=USAGE * level * level,
                progress=progress, progress_input=[task["input"], task["aux"]] if task else [], completed=completed,
                ball_remaining=remaining_fraction(ball), ball_data=ball.get("GrindingBal", {}),
                delivering="delivery" in state,
                status=status, reasons=[reason], active=reason == "active", facing=facing)
