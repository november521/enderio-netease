from EnderIOScripts.machines.process_state import ProcessState
from EnderIOScripts.slice_and_splice import BLOCK


CAPACITY = 100000
USAGE = 30
STATE = ProcessState(BLOCK)


def advance(state, level, enabled, recipe, tools_ready):
    state = dict(state)
    task = state.get("task")
    if task and (not recipe or recipe["recipe"] != task["recipe"]):
        del state["task"]
        task = None
    if not enabled:
        return state, "redstone"
    if not level:
        return state, "capacitor"
    if not recipe:
        return state, "empty"
    if not tools_ready:
        return state, "tools"
    if task is None:
        if not state["energy"]:
            return state, "energy"
        task = dict(recipe, spent=0)
    remaining = task["energy"] - task["spent"]
    if remaining and not state["energy"]:
        return state, "energy"
    used = min(USAGE * level * level, remaining, state["energy"])
    state["energy"] -= used
    state["task"] = dict(task, spent=task["spent"] + used)
    return state, "ready" if used == remaining else "active"


def snapshot(state, level, reason, facing, completed):
    task = state.get("task")
    capacity = CAPACITY * level * level
    progress = float(task["spent"]) / task["energy"] if task else float(completed)
    status = {"active": "active", "redstone": "disabled", "empty": "idle"}.get(reason, "error")
    return dict(redstone=state["redstone"], faces=state["faces"], installed=bool(level),
                energy=min(state["energy"], capacity), capacity=capacity, usage=USAGE * level * level,
                progress=progress, progress_input=task["recipe"] if task else "", completed=completed,
                delivering="delivery" in state, status=status, reasons=[reason], active=reason == "active",
                facing=facing)
