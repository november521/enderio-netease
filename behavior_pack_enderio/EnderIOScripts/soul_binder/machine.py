from EnderIOScripts.machines.process_state import ProcessState
from EnderIOScripts.soul_binder import BLOCK

STATE = ProcessState(BLOCK)
CAPACITY = 128000
USAGE = 60
TANK = 10000
MB_PER_POINT = 20


def experience_cost(level):
    if level >= 32:
        points = (9 * level * level - 325 * level + 4440) // 2
    elif level >= 17:
        points = (5 * level * level - 81 * level + 720) // 2
    else:
        points = level * (level + 6)
    return points * MB_PER_POINT


def advance(state, level, enabled, key, recipe, vial):
    state = dict(state)
    required = recipe["experience"] if recipe else 0
    state["required_level"] = required
    task = state.get("task")
    if task and (task["recipe"] != key or task["vial"] != vial):
        del state["task"]
        task = None
    if not enabled:
        return state, "redstone"
    if not level:
        return state, "capacitor"
    if not recipe:
        return state, "empty"
    if state.get("xp", 0) < experience_cost(required):
        return state, "experience"
    remaining = recipe["energy"] - (task["spent"] if task else 0)
    if remaining and not state["energy"]:
        return state, "energy"
    used = min(USAGE * level * level, remaining, state["energy"])
    state["energy"] -= used
    state["task"] = dict(recipe=key, vial=vial, energy=recipe["energy"], spent=recipe["energy"] - remaining + used)
    return state, "ready" if used == remaining else "active"


def snapshot(state, level, reason, facing, completed):
    capacity = CAPACITY * level * level
    task = state.get("task")
    progress = float(task["spent"]) / task["energy"] if task else float(completed)
    status = {"active": "active", "redstone": "disabled", "empty": "idle"}.get(reason, "error")
    required = state.get("required_level", 0)
    return dict(redstone=state["redstone"], faces=state["faces"], installed=bool(level),
                energy=min(state["energy"], capacity), capacity=capacity, usage=USAGE * level * level,
                progress=progress, progress_input=task["recipe"] if task else "", completed=completed,
                xp=state.get("xp", 0), required_level=required, cost=experience_cost(required),
                delivering="delivery" in state, status=status, reasons=[reason], active=reason == "active", facing=facing)
