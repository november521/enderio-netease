from copy import deepcopy
import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.slice_and_splice import BLOCK, SINGLE_SLOTS
    from EnderIOScripts.slice_and_splice.inventory import SlicerInventory
    from EnderIOScripts.machines.inventory import ProcessingPort
    from EnderIOScripts.slice_and_splice.machine import advance, STATE
    from EnderIOScripts.slice_and_splice.recipes import SlicingRecipes, accepts_slot


def item(name, aux=0, count=1, **fields):
    return dict(newItemName=name, newAuxValue=aux, count=count, **fields)


TAGS = {"enderio:soularium_ingot": "c:ingots/soularium", "example:soul_ingot": "c:ingots/soularium",
        "enderio:energetic_alloy_ingot": "c:ingots/energetic_alloy", "enderio:silicon": "c:silicon",
        "minecraft:prismarine_shard": "c:dusts/prismarine", "minecraft:prismarine_crystals": "c:gems/prismarine"}
SILICON = "enderio:silicon"
ENERGETIC = "enderio:energetic_alloy_ingot"
SOULARIUM = "enderio:soularium_ingot"
BASIC = "enderio:basic_capacitor"
INPUTS = {
    "ender_resonator": [SOULARIUM, "enderio:enderman_head", SOULARIUM, SILICON, "enderio:vibrant_alloy_ingot", SILICON],
    "guardian_diode": [ENERGETIC, "minecraft:prismarine_shard", ENERGETIC, "minecraft:prismarine_crystals", BASIC,
                       "minecraft:prismarine_crystals"],
    "skeletal_contractor": [SOULARIUM, "minecraft:skeleton_skull", SOULARIUM, "minecraft:rotten_flesh", BASIC,
                            "minecraft:rotten_flesh"],
    "z_logic_controller": [SOULARIUM, "minecraft:zombie_head", SOULARIUM, SILICON, "minecraft:redstone", SILICON],
    "zombie_electrode": [ENERGETIC, "minecraft:zombie_head", ENERGETIC, SILICON, BASIC, SILICON],
}


class Items:
    def __init__(self):
        self.slots = [None] * 10

    def GetContainerItem(self, pos, slot, dim, full):
        return deepcopy(self.slots[slot])

    def SpawnItemToContainer(self, stack, slot, pos, dim):
        self.slots[slot] = deepcopy(stack) if stack.get("count", 0) else None
        return True

    def GetItemTags(self, name, aux):
        return [TAGS[name]] if name in TAGS else []

    def GetItemBasicInfo(self, name, aux):
        if name.startswith("example:") and "axe" in name:
            return {"maxStackSize": 1, "itemType": "axe", "itemTierLevel": int(name == "example:stone_axe"),
                    "maxDurability": 200}
        return {"maxStackSize": 64, "maxDurability": 100}


class SlicingTests(unittest.TestCase):
    def setUp(self):
        self.items = Items()
        records = json.loads((BEHAVIOR / "modconfigs/enderio_slicing.json").read_bytes())["recipes"]
        self.recipes = SlicingRecipes(records, self.items)
        self.inv = SlicerInventory(self.items, 0, (1, 2, 3))

    def accepts(self, slot, stack):
        return accepts_slot(slot, stack, self.recipes.rules, self.items)

    def test_all_fixed_recipes_and_per_slot_rules(self):
        self.assertEqual(set(self.recipes.records), set(INPUTS))
        for name, row in INPUTS.items():
            stacks = list(map(item, row))
            self.assertTrue(all(self.accepts(slot, stack) for slot, stack in enumerate(stacks)))
            recipe = self.recipes.find(stacks)
            self.assertEqual((recipe["recipe"], recipe["energy"], recipe["output"]),
                             (name, 20000, item("enderio:" + name)))
            stacks[0], stacks[1] = stacks[1], stacks[0]
            self.assertIsNone(self.recipes.find(stacks))
            self.assertFalse(self.accepts(1, stacks[1]))
        for name, aux in (("skeletal_contractor", 0), ("z_logic_controller", 2)):
            stacks = list(map(item, INPUTS[name]))
            stacks[1] = item("minecraft:skull", aux)
            stacks[0] = item("example:soul_ingot")
            self.assertEqual(self.recipes.find(stacks)["recipe"], name)
            stacks[1] = item("minecraft:skull", 1)
            self.assertIsNone(self.recipes.find(stacks))

    def test_tools_and_sided_single_item_limits(self):
        port = ProcessingPort(self.inv, "both", SINGLE_SLOTS, (8,), self.accepts)
        for name, allowed in (("minecraft:golden_axe", True), ("minecraft:wooden_axe", False),
                              ("example:wood_axe", False), ("example:stone_axe", True),
                              ("minecraft:iron_pickaxe", False)):
            self.assertEqual(self.accepts(6, item(name)), allowed)
        offered = item(ENERGETIC, count=64, extraId="batch")
        self.assertEqual(port.insert(0, offered, True)["count"], 63)
        self.assertIsNone(port.get_stack(0))
        self.assertEqual(port.insert(0, offered)["count"], 63)
        self.assertEqual(port.insert(0, offered), offered)
        self.assertEqual(port.get_stack(0), dict(offered, count=1))
        self.assertEqual([port.get_slot_limit(i) for i in range(10)], [1] * 8 + [64, 1])
        self.assertEqual(port.insert(8, offered), offered)
        self.assertIsNone(port.extract(0, 1))
        self.assertFalse(self.accepts(7, item("minecraft:iron_axe")))
        self.assertTrue(self.accepts(7, item("minecraft:shears")))

    def test_paid_progress_survives_pauses_and_follows_matching_recipe(self):
        state = STATE.read({BLOCK: {}})
        state["energy"] = 800
        recipe = self.recipes.find(list(map(item, INPUTS["zombie_electrode"])))
        advanced, reason = advance(state, 3, True, recipe, True)
        self.assertEqual((advanced["task"]["spent"], advanced["energy"], reason), (270, 530, "active"))
        for level, enabled, tools, reason in ((0, True, True, "capacitor"), (2, False, True, "redstone"),
                                              (1, True, False, "tools")):
            self.assertEqual(advance(advanced, level, enabled, recipe, tools), (advanced, reason))
        self.assertEqual(advance(dict(advanced, energy=0), 1, True, recipe, True)[1], "energy")
        reset, reason = advance(advanced, 1, True, None, True)
        self.assertNotIn("task", reset)
        self.assertEqual((reason, reset["energy"]), ("empty", 530))
        data = {BLOCK: {}}
        self.assertTrue(STATE.save(data, advanced))
        restored = STATE.read(json.loads(json.dumps(data)))
        self.assertEqual(advance(restored, 2, True, recipe, True)[0]["task"]["spent"], 390)
        ready, reason = advance(dict(restored, task=dict(restored["task"], spent=19998)), 1, True, recipe, True)
        self.assertEqual((reason, ready["energy"], ready["task"]["spent"]), ("ready", 528, 20000))

    def test_delivery_waits_for_space_and_replays_each_debit_once(self):
        row = list(map(item, INPUTS["zombie_electrode"]))
        task = self.recipes.find(row)
        tool = item("minecraft:iron_axe", durability=3, customTips="keeper", extraId="original",
                    userData={"Damage": {"__type__": 3, "__value__": 9}, "owned": {"__value__": 1}})
        self.items.slots = row + [tool, item("minecraft:shears", durability=1), item("minecraft:stone"), item(BASIC)]
        original = deepcopy(self.items.slots)
        self.assertIsNone(self.inv.delivery(task))
        self.assertEqual(self.items.slots, original)
        self.items.slots[8] = item("enderio:zombie_electrode", count=63)
        journal = self.inv.delivery(task)
        for step in json.loads(json.dumps(journal))["steps"]:
            self.assertTrue(self.inv.apply_step(step))
            self.assertTrue(self.inv.apply_step(step))
        self.assertEqual(self.items.slots[:6], [None] * 6)
        self.assertIsNone(self.items.slots[7])
        self.assertEqual(self.items.slots[8], item("enderio:zombie_electrode", count=64))
        expected = deepcopy(tool)
        expected["durability"] -= 1
        expected["userData"]["Damage"]["__value__"] += 1
        self.assertEqual(self.items.slots[6], expected)

    def test_unbreaking_roll_is_fixed_before_native_writes(self):
        row = list(map(item, INPUTS["zombie_electrode"]))
        self.items.slots = row + [item("minecraft:iron_axe", durability=2, enchantData=[(17, 3)]),
                                  item("minecraft:shears", durability=2), None, item(BASIC)]
        with patch.dict(self.inv.delivery.__func__.__globals__, randrange=lambda n: n - 1):
            journal = self.inv.delivery(self.recipes.find(row))
        self.assertNotIn(6, [s["slot"] for s in journal["steps"]])
        for step in journal["steps"]:
            self.assertTrue(self.inv.apply_step(step))
        self.assertEqual((self.items.slots[6]["durability"], self.items.slots[7]["durability"]), (2, 1))

    def test_legacy_tool_with_only_native_damage_survives_restart_and_debits_once(self):
        row = list(map(item, INPUTS["zombie_electrode"]))
        for raw, worn in ((98, 99), ({"__type__": 3, "__value__": 98}, {"__type__": 3, "__value__": 99}),
                          ({"type": 3, "value": 98}, {"type": 3, "value": 99})):
            with self.subTest(raw=raw):
                self.items.slots = row + [item("minecraft:iron_axe", userData={"Damage": raw, "owner": "x"}),
                                          item("minecraft:shears", durability=100), None, item(BASIC)]
                task = self.recipes.find(row)
                journal = self.inv.delivery(task)
                step = next(s for s in journal["steps"] if s["slot"] == 6)
                self.assertEqual(step["durability"], 2)
                self.assertTrue(self.inv.apply_step(step))
                self.assertEqual(self.items.slots[6].pop("durability"), 1)
                self.assertEqual(self.items.slots[6]["userData"], {"Damage": worn, "owner": "x"})
                # This engine only reports Damage after a reload.
                loaded = SlicerInventory(self.items, 0, (1, 2, 3))
                self.assertTrue(loaded.apply_step(json.loads(json.dumps(step))))
                self.assertEqual(loaded.durability(loaded.read(6)), 1)
                next_step = next(s for s in loaded.delivery(task)["steps"] if s["slot"] == 6)
                self.assertTrue(loaded.apply_step(next_step))
                self.assertIsNone(loaded.read(6))
