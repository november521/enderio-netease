import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.sag_mill.recipes import CONFIG_PATH, SagRecipes, accepts_input, roll_task


def stack(name, aux=0):
    return {"newItemName": name, "newAuxValue": aux, "count": 1}


class Items:
    def __init__(self, tags):
        self.tags = tags

    def GetItemTags(self, name, aux):
        return [tag for tag, members in self.tags.items() if (name, aux) in members]

    def LookupItemsByItemTag(self, tag):
        return [{"itemName": name, "auxValue": aux} for name, aux in self.tags.get(tag, ())]


class SagRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads((BEHAVIOR / CONFIG_PATH).read_bytes())["recipes"]

    def test_release_catalog_and_bedrock_input_variants(self):
        self.assertEqual(len(self.records), 86)
        # Keep this fixture self-contained for testing the extracted MC Studio ZIP.
        items = Items({"c:gems/lapis": [("minecraft:lapis_lazuli", 0)],
                       "c:stones": [("minecraft:granite", 0), ("minecraft:deepslate", 0)],
                       "c:cobblestones/deepslate": [("minecraft:cobbled_deepslate", 0)],
                       "c:ores/copper": [("minecraft:deepslate_copper_ore", 0)],
                       "c:ores/gold": [("minecraft:nether_gold_ore", 0)],
                       "c:raw_materials/gold": [("minecraft:raw_gold", 0)]})
        book = SagRecipes(self.records, items)
        for name, aux, result in (
            ("web", 0, "cobweb"), ("deadbush", 0, "shrub"), ("waterlily", 0, "lily_pad"),
            ("skull", 1, "wither_skull"), ("skull", 0, None), ("stone_block_slab", 7, "quartz_slabs"),
            ("stone_block_slab", 3, None), ("wool", 13, "wool"), ("dye", 4, "lapis"), ("dye", 1, None),
            ("stone", 1, "stone"), ("stone", 2, None), ("coal", 1, "coal"), ("cobbled_deepslate", 0, "cobbled_deepslate"),
            ("deepslate", 0, "deepslate"), ("deepslate_copper_ore", 0, "copper_ore"),
            ("nether_gold_ore", 0, "gold_ore"), ("raw_gold", 0, "raw_gold"), ("cherry_leaves", 0, "leaves"),
        ):
            with self.subTest(name=name, aux=aux):
                sample = stack("minecraft:" + name, aux)
                recipe = book.find(sample)
                self.assertEqual(recipe["id"].split("/")[-1] if recipe else None, result)
                self.assertEqual(accepts_input(sample, book.input_rules(), items), bool(result))

    def test_foreign_metals_require_both_tags_and_preserve_output_variant(self):
        sample = stack("example:ingot", 2)
        members = {"c:ingots/osmium": [("example:ingot", 2)]}
        inactive = SagRecipes(self.records, Items(members))
        self.assertIsNone(inactive.find(sample))
        self.assertNotIn("c:ingots/osmium", inactive.input_rules()["tags"])
        members["c:dusts/osmium"] = [("example:dust", 7)]
        items = Items(members)
        book = SagRecipes(self.records, items)
        self.assertTrue(accepts_input(sample, book.input_rules(), items))
        self.assertIsNone(book.find(stack("example:ingot", 3)))
        task = roll_task(book.find(sample), {}, draw=lambda: 0)
        self.assertEqual(task["outputs"], [stack("example:dust", 7)])

    def test_bundled_products_and_optional_secondary_outputs(self):
        gold = json.loads((BEHAVIOR / "netease_tags/dusts_gold.json").read_bytes())
        items = Items({"c:raw_materials/copper": [("minecraft:raw_copper", 0)],
                       gold["identifier"]: [("example:gold_dust", 0)] + [(n, 0) for n in gold["items"]]})
        book = SagRecipes(self.records, items)
        self.assertNotIn("example:gold_dust", [n for n, _, _ in book.find(stack("minecraft:raw_copper"))["outputs"]])
        self.assertIn(("enderio:powdered_gold", 1, 0.12), book.find(stack("minecraft:raw_copper"))["outputs"])
        coal = book.find(stack("minecraft:coal"))
        self.assertEqual(len(coal["outputs"]), 2)
        items.tags["c:dusts/sulfur"] = [("example:sulfur", 0)]
        coal = SagRecipes(self.records, items).find(stack("minecraft:coal"))
        self.assertIn(("example:sulfur", 1, 0.1), coal["outputs"])

    def test_snapshot_energy_fractional_pass_and_empty_roll(self):
        book = SagRecipes(self.records, Items({"c:obsidians": [("minecraft:obsidian", 0)],
                                             "c:ender_pearls": [("minecraft:ender_pearl", 0)],
                                             "c:sands": [("minecraft:sand", 0)],
                                             "c:silicon": [("enderio:silicon", 0)]}))
        active = {"GrindingBal": {"OutputMultiplier": 1.75, "BonusMultiplier": 1.35, "PowerUse": 1.13}}
        # Obsidian is one guaranteed group of four per successful pass.
        recipe = book.find(stack("minecraft:obsidian"))
        task = roll_task(recipe, active, draw=iter([0.9, 0.99, 0.70, 0.99]).__next__)
        self.assertEqual(task["energy"], 2712)
        self.assertEqual(task["outputs"], [dict(stack("enderio:powdered_obsidian"), count=8)])
        pearl = roll_task(book.find(stack("minecraft:ender_pearl")), active, draw=lambda: 0)
        self.assertEqual(pearl["outputs"], [dict(stack("enderio:powdered_ender_pearl"), count=9)])
        self.assertEqual(pearl["energy"], task["energy"])
        self.assertEqual(roll_task(book.find(stack("minecraft:sand")), {}, draw=lambda: 0.99)["outputs"], [])
