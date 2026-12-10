from EnderIOScripts.alloy import INPUT_SLOTS, OUTPUT_SLOT
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.inventory import NativeInventory, stack_identity
from EnderIOScripts.machines.io_config import BOTH, NONE, PUSH, can_input


class SmelterInventory(NativeInventory):
    def inputs(self):
        return [self.read(slot) for slot in INPUT_SLOTS]

    def space(self, stack, current):
        if current and stack_identity(stack) != stack_identity(current):
            return 0
        return max(0, self.limit(stack) - stack_count(current))

    def insert(self, slot, stack, simulate=False):
        current = self.read(slot)
        count = min(stack_count(stack), self.space(stack, current))
        if count <= 0:
            return stack
        if not simulate and not self.write(slot, dict(current or stack, count=stack_count(current) + count)):
            return stack
        return dict(stack, count=stack["count"] - count) if count < stack["count"] else None

    def batch_writes(self, task, inputs):
        product = task["output"]
        output = self.read(OUTPUT_SLOT)
        if self.space(product, output) < product["count"]:
            return []
        changes = []
        for slot, count in enumerate(task["consume"]):
            if count:
                stack = inputs[slot]
                changes.append((slot, stack, dict(stack, count=stack["count"] - count)))
        changes.append((OUTPUT_SLOT, output, dict(output or product, count=stack_count(output) + product["count"])))
        return changes

    def apply_batch(self, changes, refund):
        """Debit inputs and publish the product last. Roll back a rejected native write."""
        for index, (slot, original, replacement) in enumerate(changes):
            if not self.write(slot, replacement):
                for previous_slot, previous, reduced in reversed(changes[:index]):
                    if not self.write(previous_slot, previous):
                        refund(previous_slot, dict(previous, count=previous["count"] - reduced["count"]))
                return False
        return True


class SmelterPort(object):
    def __init__(self, inventory, face_mode, accepts):
        self.inventory = inventory
        self.face_mode = face_mode
        self.accepts = accepts

    def get_slots(self):
        inputs = INPUT_SLOTS if can_input(self.face_mode) else ()
        outputs = (OUTPUT_SLOT,) if self.face_mode in (NONE, PUSH, BOTH) else ()
        return inputs + outputs

    def get_slot_key(self, slot):
        return self.inventory.dimension, self.inventory.position, slot

    def get_slot_limit(self, slot):
        return 64 if slot in self.get_slots() else 0

    def get_stack(self, slot):
        return self.inventory.read(slot) if slot in self.get_slots() else None

    def insert(self, slot, stack, simulate=False):
        if (not stack_count(stack) or not can_input(self.face_mode) or slot not in INPUT_SLOTS
                or not self.accepts(self.inventory.inputs(), slot, stack)):
            return stack
        return self.inventory.insert(slot, stack, simulate)

    def extract(self, slot, count, simulate=False):
        if slot != OUTPUT_SLOT or slot not in self.get_slots() or count <= 0:
            return None
        current = self.inventory.read(slot)
        count = min(count, stack_count(current))
        if not count or (not simulate and not self.inventory.write(slot, dict(current, count=current["count"] - count))):
            return None
        return dict(current, count=count)
