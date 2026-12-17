from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.io_config import BOTH, NONE, PUSH, can_input


def count_change(slot, before, after, stack):
    return {"slot": slot, "before": before, "after": after, "name": item_name(stack),
            "aux": stack.get("newAuxValue", stack.get("auxValue", 0))}


class NativeInventory(object):
    single_slots = ()

    def __init__(self, items, dimension, position):
        self.items = items
        self.dimension = dimension
        self.position = position

    def read(self, slot):
        stack = self.items.GetContainerItem(self.position, slot, self.dimension, True)
        return stack if stack and stack.get("count", 0) > 0 and item_name(stack) != "minecraft:air" else None

    def write(self, slot, stack):
        return self.items.SpawnItemToContainer(stack or {}, slot, self.position, self.dimension)

    def limit(self, stack):
        info = self.items.GetItemBasicInfo(item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0))) or {}
        return info.get("maxStackSize", 64)

    def space(self, stack, current):
        if current and stack_identity(stack) != stack_identity(current):
            return 0
        return max(0, self.limit(stack) - stack_count(current))

    def insertion_count(self, slot, stack, current):
        if slot in self.single_slots:
            return 1 if stack_count(stack) and not current else 0
        return min(stack_count(stack), self.space(stack, current))

    def insert(self, slot, stack, simulate=False):
        current = self.read(slot)
        count = self.insertion_count(slot, stack, current)
        if count <= 0:
            return stack
        if not simulate and not self.write(slot, dict(current or stack, count=stack_count(current) + count)):
            return stack
        return dict(stack, count=stack["count"] - count) if count < stack["count"] else None

    def apply_step(self, step):
        """An acknowledged slot write survives a rejected cursor save and can be replayed."""
        slot = step["slot"]
        current = self.read(slot)
        count = stack_count(current)
        if current and (item_name(current) != step["name"] or
                        current.get("newAuxValue", current.get("auxValue", 0)) != step["aux"]):
            return False
        if count == step["after"]:
            return True
        if count != step["before"]:
            return False
        base = current or {"newItemName": step["name"], "newAuxValue": step["aux"]}
        if not self.write(slot, dict(base, count=step["after"])):
            return False
        return stack_count(self.read(slot)) == step["after"]


def stack_identity(stack):
    return (item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0)),
            stack.get("userData") or {}, stack.get("extraId") or "",
            stack.get("customTips") or "", stack.get("enchantData") or [])


class ProcessingPort(object):
    def __init__(self, inventory, face_mode, inputs, outputs, accepts):
        self.inputs = inputs
        self.outputs = outputs
        self.inventory = inventory
        self.face_mode = face_mode
        self.accepts = accepts

    def get_slots(self):
        inputs = self.inputs if can_input(self.face_mode) else ()
        outputs = self.outputs if self.face_mode in (NONE, PUSH, BOTH) else ()
        return inputs + outputs

    def get_slot_key(self, slot):
        return self.inventory.dimension, self.inventory.position, slot

    def get_slot_limit(self, slot):
        if slot not in self.get_slots():
            return 0
        return 1 if slot in self.inventory.single_slots else 64

    def get_stack(self, slot):
        return self.inventory.read(slot) if slot in self.get_slots() else None

    def insert(self, slot, stack, simulate=False):
        if (not stack_count(stack) or not can_input(self.face_mode) or slot not in self.inputs
                or not self.accepts(slot, stack)):
            return stack
        return self.inventory.insert(slot, stack, simulate)

    def extract(self, slot, count, simulate=False):
        if slot not in self.outputs or slot not in self.get_slots() or count <= 0:
            return None
        current = self.inventory.read(slot)
        count = min(count, stack_count(current))
        if not count or (not simulate and not self.inventory.write(slot, dict(current, count=current["count"] - count))):
            return None
        return dict(current, count=count)
