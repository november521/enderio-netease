"""8.2.14-beta fermenting and engine rules, using native item tags when available."""
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.inventory import count_change


def generate(state, level, enabled, fuels):
    fuel = fuels.get(state.get("soul"))
    if not enabled:
        return state, "redstone"
    if not fuel:
        return state, "unbound"
    if not level:
        return state, "capacitor"
    if not state.get("input_mb") or state["input"] != fuel["fluid"].lstrip("#"):
        return state, "fluid"
    energy = fuel["power/mb"]
    if state["energy"] + energy > 100000 * level * level:
        return state, "full"
    burned = state.get("burned", 0)
    if burned < fuel["tick/mb"]:
        return dict(state, burned=burned + level), "active"
    return dict(state, energy=state["energy"] + energy, input_mb=state["input_mb"] - 1,
                burned=burned - fuel["tick/mb"]), "active"


class Fermentation(object):
    def __init__(self, config, items):
        self.items = items
        self.rows = config["fermenting"]
        self.inputs = set(row["input"].get("fluid") or row["input"].get("tag") for row in self.rows)
        self.modifiers = config["reagents"]
        self.tags = {key: set(values) for key, values in config["members"].items()}
        self.memberships = {}

    def groups(self, stack):
        name = item_name(stack)
        if not name:
            return ()
        key = name, stack.get("newAuxValue", stack.get("auxValue", 0))
        if key not in self.memberships:
            native = set(self.items.GetItemTags(*key) or ())
            self.memberships[key] = [k for k, v in self.tags.items() if name in v or k in native]
        return self.memberships[key]

    def match(self, stacks, fluid):
        left, right = [self.groups(s) for s in stacks]
        for row in self.rows:
            source = row["input"]
            if fluid != (source.get("fluid") or source.get("tag")):
                continue
            a, b = row["left_reagent"], row["right_reagent"]
            if a in right and b in left:
                a, b = b, a
            elif a not in left or b not in right:
                continue
            amount = row["output"]["amount"]
            factor = 1.0
            for stack, tag in zip(stacks, (a, b)):
                factor *= self.modifiers.get(item_name(stack), {}).get("#" + tag, 1.0)
            return dict(product=row["output"]["id"], amount=int(amount * factor),
                        cost=source["amount"], ticks=row["ticks"], first=item_name(stacks[0]),
                        second=item_name(stacks[1]), fluid=fluid)

    def advance(self, state, inventory, enabled):
        if not enabled:
            return state, "redstone"
        if not state.get("input_mb"):
            return state, "fluid"
        stacks = [inventory.read(i) for i in (0, 1)]
        row = self.match(stacks, state["input"])
        if not row or row["cost"] > state["input_mb"]:
            updated = dict(state)
            updated.pop("task", None)
            return updated, "empty" if not row else "fluid"
        stored = state.get("output_mb", 0)
        if stored + row["amount"] > 8000 or (stored and state["output"] != row["product"]):
            return state, "blocked"
        task = state.get("task") or {}
        progress = task.get("progress", 0) if task.get("recipe") == row else 0
        updated = dict(state, task=dict(recipe=row, progress=progress + 1))
        return updated, "ready" if progress + 1 >= row["ticks"] else "active"

    def delivery(self, inventory, state):
        row = state["task"]["recipe"]
        stacks = [inventory.read(i) for i in (0, 1)]
        if self.match(stacks, state["input"]) != row:
            return None
        steps = [dict(count_change(i, s["count"], s["count"] - 1, s), source=s) for i, s in enumerate(stacks)]
        return {"next": 0, "steps": steps, "recipe": row}
