# -*- coding: utf-8 -*-
from EnderIOScripts.api.soul import SoulBindings
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.soul_binder import CAPACITOR, MATERIAL, VIAL


class SoulBindingRecipes(object):
    def __init__(self, config, items, souls=None):
        self.items = items
        self.souls = souls if souls is not None else SoulBindings(config["vials"])
        self.groups = config["soul_data"]
        self.records = config["recipes"]
        self.by_item = {}

    def candidates(self, stack):
        name = item_name(stack)
        if not name:
            return ()
        aux = stack.get("newAuxValue", stack.get("auxValue", 0))
        key = (name, aux)
        if key not in self.by_item:
            tags = {t.lstrip("#") for t in (self.items.GetItemTags(name, aux) or ())}
            self.by_item[key] = tuple(k for k, r in sorted(self.records.items())
                                      if r["input"].get("item") == name or r["input"].get("tag") in tags)
        return self.by_item[key]

    def accepts(self, slot, stack):
        if not stack or stack.get("count", 0) <= 0:
            return False
        if slot == VIAL:
            return self.souls.is_filled_vial(stack)
        if slot == CAPACITOR:
            return bool(capacitor_level(dict(stack, count=1)))
        return slot == MATERIAL and bool(self.candidates(stack))

    def find(self, vial, material):
        return self.match(self.souls.get_vial_soul(vial), material)

    def match(self, soul, material):
        if soul:
            for key in self.candidates(material):
                r = self.records[key]
                if ("entity_type" in r and r["entity_type"] != soul.entity_type
                        or "mob_category" in r and r["mob_category"] != soul.category
                        or "soul_data" in r and soul.entity_type not in self.groups[r["soul_data"]]):
                    continue
                return key

    def product(self, recipe, vial, material):
        soul = self.souls.get_vial_soul(vial)
        if not soul:
            return None
        name = recipe["output"]["id"]
        stack = dict(material) if recipe.get("copyInputComponents") else {}
        stack.update(newItemName=name, count=recipe["output"].get("count", 1), newAuxValue=0)
        if self.souls.can_bind_soul(stack):
            return self.souls.bind_soul(stack, soul)
        return stack
