from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.inventory import NativeInventory, count_change, stack_identity
from EnderIOScripts.soul_binder import INPUTS, MATERIAL, OUTPUTS, VIAL
from EnderIOScripts.tools.soul_vial import empty_vial


class BinderInventory(NativeInventory):
    single_slots = INPUTS

    def delivery(self, product, cost):
        steps = []
        for slot in (VIAL, MATERIAL):
            stack = self.read(slot)
            if not stack:
                return None
            step = count_change(slot, stack["count"], stack["count"] - 1, stack)
            # All captured individuals share aux 1. A queued delivery must
            # never consume a replacement animal or a different bound spawner.
            if stack.get("userData") or stack.get("extraId"):
                step["source"] = stack
            steps.append(step)
        contents = {slot: self.read(slot) for slot in OUTPUTS}
        for stack in (product, empty_vial()):
            for slot in OUTPUTS:
                current = contents[slot]
                if self.space(stack, current) >= stack["count"]:
                    before = stack_count(current)
                    after = before + stack["count"]
                    step = count_change(slot, before, after, stack)
                    step["product"] = stack
                    steps.append(step)
                    contents[slot] = dict(stack, count=after)
                    break
            else:
                return None
        return {"next": 0, "steps": steps, "experience": cost}

    def apply_step(self, step):
        if "product" not in step:
            return super(BinderInventory, self).apply_step(step)
        current = self.read(step["slot"])
        stack = step["product"]
        if current and stack_identity(current) != stack_identity(stack):
            return False
        if stack_count(current) == step["after"]:
            return True
        if stack_count(current) != step["before"]:
            return False
        if not self.write(step["slot"], dict(stack, count=step["after"])):
            return False
        result = self.read(step["slot"])
        return stack_count(result) == step["after"] and stack_identity(result) == stack_identity(stack)
