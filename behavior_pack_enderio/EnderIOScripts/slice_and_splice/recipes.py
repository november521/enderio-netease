"""Fixed-position selectors from Ender IO's SlicingRecipe and SlicerRecipeManager."""
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.slice_and_splice import AXE_SLOT, CAPACITOR_SLOT, INPUT_SLOTS, SHEARS_SLOT

CONFIG_PATH = "modconfigs/enderio_slicing.json"
AXES = frozenset("minecraft:" + material + "_axe" for material in
                 ("stone", "iron", "golden", "diamond", "netherite", "copper"))
SKULLS = {0: "minecraft:skeleton_skull", 2: "minecraft:zombie_head"}


def ingredient_name(stack):
    name = item_name(stack)
    if name == "minecraft:skull":
        return SKULLS.get(stack.get("newAuxValue", stack.get("auxValue", 0)), name)
    return name


def matches_rule(stack, rule, items):
    if ingredient_name(stack) in rule["items"]:
        return True
    if not rule["tags"]:
        return False
    tags = items.GetItemTags(item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0))) or ()
    return any(tag.lstrip("#") in rule["tags"] for tag in tags)


def accepts_slot(slot, stack, input_rules, items):
    if not stack or stack.get("count", 0) <= 0:
        return False
    if slot in INPUT_SLOTS:
        return bool(input_rules) and matches_rule(stack, input_rules[slot], items)
    if slot == CAPACITOR_SLOT:
        return bool(capacitor_level(dict(stack, count=1)))
    if slot not in (AXE_SLOT, SHEARS_SLOT):
        return False
    name = item_name(stack)
    if (slot == AXE_SLOT and name in AXES) or (slot == SHEARS_SLOT and name == "minecraft:shears"):
        return True
    if name == "minecraft:wooden_axe":
        return False
    info = items.GetItemBasicInfo(name, stack.get("newAuxValue", stack.get("auxValue", 0))) or {}
    if slot == SHEARS_SLOT:
        return info.get("itemType") == "shears"
    return info.get("itemType") == "axe" and info.get("itemTierLevel", -1) > 0


class SlicingRecipes(object):
    def __init__(self, records, items):
        self.items = items
        self.records = records
        self.rules = []
        for slot in INPUT_SLOTS:
            selectors = [r["inputs"][slot] for r in records.values()]
            self.rules.append({"items": sorted({s["item"] for s in selectors if "item" in s}),
                               "tags": sorted({s["tag"] for s in selectors if "tag" in s})})
        self.matches = [{} for slot in INPUT_SLOTS]
        self.products = {}
        for recipe_id, recipe in records.items():
            product = recipe["output"]
            self.products[recipe_id] = dict(recipe=recipe_id, energy=recipe["energy"],
                                            output=dict(newItemName=product["id"], newAuxValue=0,
                                                        count=product.get("count", 1)))

    @classmethod
    def from_api(cls, api, items):
        return cls(api.GetModConfigJson(CONFIG_PATH)["recipes"], items)

    def _candidates(self, slot, stack):
        # Index individual ingredients by position. Mixed grids then share the same
        # tag lookups as valid grids without caching every six-item permutation.
        name = item_name(stack)
        aux = stack.get("newAuxValue", stack.get("auxValue", 0))
        cache = self.matches[slot]
        if (name, aux) not in cache:
            canonical = ingredient_name(stack)
            tags = None
            choices = set()
            for recipe_id, recipe in self.records.items():
                selector = recipe["inputs"][slot]
                if "tag" in selector:
                    if tags is None:
                        tags = {tag.lstrip("#") for tag in (self.items.GetItemTags(name, aux) or ())}
                    valid = selector["tag"] in tags
                else:
                    valid = selector["item"] == canonical
                if valid:
                    choices.add(recipe_id)
            if not choices:
                return choices
            cache[name, aux] = choices
        return cache[name, aux]

    def find(self, inputs):
        if len(inputs) != len(INPUT_SLOTS) or not all(inputs):
            return None
        choices = self._candidates(0, inputs[0])
        for slot in INPUT_SLOTS[1:]:
            if not choices:
                break
            choices = choices.intersection(self._candidates(slot, inputs[slot]))
        return self.products[min(choices)] if choices else None
