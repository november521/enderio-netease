from EnderIOScripts.alloy import CAPACITOR_SLOT, INPUT_SLOTS, OUTPUT_SLOT
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.inventory import NativeInventory


class SmelterInventory(NativeInventory):
    single_slots = (CAPACITOR_SLOT,)

    def inputs(self):
        return [self.read(slot) for slot in INPUT_SLOTS]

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
