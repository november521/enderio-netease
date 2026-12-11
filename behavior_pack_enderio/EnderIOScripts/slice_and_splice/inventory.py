from random import randrange

from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.inventory import NativeInventory, ProcessingPort, count_change
from EnderIOScripts.slice_and_splice import AXE_SLOT, INPUT_SLOTS, OUTPUT_SLOT, SHEARS_SLOT, SINGLE_SLOTS


class SlicerInventory(NativeInventory):
    def insert(self, slot, stack, simulate=False):
        if slot not in SINGLE_SLOTS:
            return super(SlicerInventory, self).insert(slot, stack, simulate)
        if not stack_count(stack) or self.read(slot):
            return stack
        if not simulate and not self.write(slot, dict(stack, count=1)):
            return stack
        return dict(stack, count=stack["count"] - 1) if stack["count"] > 1 else None

    def durability(self, stack):
        remaining = stack.get("durability")
        if remaining is not None and remaining > 0:
            return remaining
        info = self.items.GetItemBasicInfo(item_name(stack), stack.get("newAuxValue", 0)) or {}
        maximum = info.get("maxDurability", 0)
        if not maximum:
            return None
        damage = (stack.get("userData") or {}).get("Damage")
        if damage is None:
            return maximum if remaining is None else remaining
        if isinstance(damage, dict):
            damage = damage.get("__value__", damage.get("value", 0))
        return max(0, maximum - damage)

    def delivery(self, task):
        product = task["output"]
        output = self.read(OUTPUT_SLOT)
        if self.space(product, output) < product["count"]:
            return None
        steps = []
        for slot in INPUT_SLOTS:
            stack = self.read(slot)
            if not stack:
                return None
            steps.append(count_change(slot, stack["count"], stack["count"] - 1, stack))
        for slot in (AXE_SLOT, SHEARS_SLOT):
            stack = self.read(slot)
            if not stack:
                return None
            # The tool wear roll is persisted with the batch before any slot changes.
            unbreaking = max([level for enchant, level in (stack.get("enchantData") or ())
                              if enchant == 17] or [0])
            if unbreaking and randrange(unbreaking + 1):
                continue
            life = self.durability(stack)
            if life is None:
                continue  # The native item reports no damageable lifetime.
            if life <= 1:
                steps.append(count_change(slot, 1, 0, stack))
            else:
                steps.append(dict(slot=slot, name=item_name(stack), durability=life))
        steps.append(count_change(OUTPUT_SLOT, stack_count(output), stack_count(output) + product["count"], product))
        return {"next": 0, "steps": steps}

    def apply_step(self, step):
        if "durability" not in step:
            return super(SlicerInventory, self).apply_step(step)
        slot = step["slot"]
        stack = self.read(slot)
        if item_name(stack) != step["name"] or stack_count(stack) != 1:
            return False
        life = self.durability(stack)
        if life == step["durability"] - 1:
            return True
        if life != step["durability"]:
            return False
        replacement = dict(stack, durability=life - 1)
        # A native tool can expose its wear both in itemDict and in the NBT payload.
        tags = stack.get("userData") or {}
        if "Damage" in tags:
            damage = tags["Damage"]
            tags = dict(tags)
            if isinstance(damage, dict):
                key = "__value__" if "__value__" in damage else "value"
                if key in damage:
                    tags["Damage"] = dict(damage)
                    tags["Damage"][key] += 1
            else:
                tags["Damage"] = damage + 1
            replacement["userData"] = tags
        if not self.write(slot, replacement):
            return False
        result = self.read(slot)
        return item_name(result) == step["name"] and self.durability(result) == life - 1


class SlicerPort(ProcessingPort):
    def get_slot_limit(self, slot):
        if slot in SINGLE_SLOTS and slot in self.get_slots():
            return 1
        return super(SlicerPort, self).get_slot_limit(slot)
