from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.inventory import NativeInventory, ProcessingPort, count_change
from EnderIOScripts.sag_mill import BALL_SLOT, CAPACITOR_SLOT, INPUT_SLOT, OUTPUT_SLOTS
from EnderIOScripts.sag_mill.grinding_balls import claim_after_output


class MillInventory(NativeInventory):
    def insert(self, slot, stack, simulate=False):
        if slot != CAPACITOR_SLOT:
            return super(MillInventory, self).insert(slot, stack, simulate)
        single = dict(stack, count=1)
        if not stack_count(stack) or not capacitor_level(single) or self.read(slot):
            return stack
        if not simulate and not self.write(slot, single):
            return stack
        return dict(stack, count=stack["count"] - 1) if stack["count"] > 1 else None

    def delivery(self, state, definitions):
        """Plan all four output slots before spending one input or claiming a reserve ball."""
        task = state["task"]
        original = {slot: self.read(slot) for slot in OUTPUT_SLOTS}
        final = dict(original)
        for product in task["outputs"]:
            remaining = product["count"]
            for slot in OUTPUT_SLOTS:
                current = final[slot]
                amount = min(remaining, self.space(product, current))
                if amount:
                    final[slot] = dict(current or product, count=stack_count(current) + amount)
                    remaining -= amount
                if not remaining:
                    break
            if remaining:
                return None
        source = self.read(INPUT_SLOT)
        if (item_name(source) != task["input"] or not source
                or source.get("newAuxValue", source.get("auxValue", 0)) != task["aux"]):
            return None
        steps = [count_change(INPUT_SLOT, source["count"], source["count"] - 1, source)]
        reserve = self.read(BALL_SLOT)
        active, remainder = claim_after_output(state.get("active", {}), task["bonus"], reserve, definitions)
        if stack_count(reserve) != stack_count(remainder):
            steps.append(count_change(BALL_SLOT, reserve["count"], stack_count(remainder), reserve))
        for slot in OUTPUT_SLOTS:
            if final[slot] != original[slot]:
                steps.append(count_change(slot, stack_count(original[slot]), final[slot]["count"], final[slot]))
        return {"steps": steps, "next": 0, "active": active}

class MillPort(ProcessingPort):
    def get_slot_limit(self, slot):
        if slot == CAPACITOR_SLOT and slot in self.get_slots():
            return 1
        return super(MillPort, self).get_slot_limit(slot)
