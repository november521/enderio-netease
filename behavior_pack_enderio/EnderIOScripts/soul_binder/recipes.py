# -*- coding: utf-8 -*-
from EnderIOScripts.tools.soul_vial import EMPTY, FILLED
from EnderIOScripts.tools.soul_vial.soul import contents, NBT_KEY
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.soul_binder import CAPACITOR, MATERIAL, VIAL

CONFIG = "modconfigs/enderio_soul_binding.json"


class SoulBindingRecipes(object):
    def __init__(self, config, items):
        self.items = items
        self.vials = config["vials"]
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
            return item_name(stack) == FILLED or item_name(stack) in self.vials
        if slot == CAPACITOR:
            return bool(capacitor_level(dict(stack, count=1)))
        return slot == MATERIAL and bool(self.candidates(stack))

    def find(self, vial, material):
        soul = contents(vial, self.vials)
        if soul:
            for key in self.candidates(material):
                r = self.records[key]
                if ("entity_type" in r and r["entity_type"] != soul["entity"]
                        or "mob_category" in r and r["mob_category"] != soul["category"]
                        or "soul_data" in r and soul["entity"] not in self.groups[r["soul_data"]]):
                    continue
                return key

    def product(self, recipe, vial, material):
        name = recipe["output"]["id"]
        stack = dict(material) if recipe.get("copyInputComponents") else {}
        stack.update(newItemName=name, count=recipe["output"].get("count", 1), newAuxValue=0)
        if name == item_name(material):
            soul = contents(vial, self.vials)
            tags = dict(stack.get("userData") or {})
            tags["enderio:bound_soul"] = {"__type__": 8, "__value__": soul["entity"]}
            if item_name(vial) == FILLED:
                tags[NBT_KEY] = vial["userData"][NBT_KEY]
            else:
                tags.pop(NBT_KEY, None)
            stack.update(userData=tags, customTips=u"%%name%%\n§7绑定灵魂：%s§r" % soul["name"])
        return stack
