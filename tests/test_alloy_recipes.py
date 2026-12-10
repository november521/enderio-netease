import itertools
import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR, RESOURCES

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.alloy import recipes


def stack(name, count=1, aux=0):
    return {"newItemName": name, "count": count, "newAuxValue": aux}


def example_stack(ingredient):
    item, count = ingredient
    if isinstance(item, tuple):
        item = item[0]
    if item.startswith("#"):
        item = recipes.TAG_MEMBERS[item[1:]][0]
    return stack(item, count)


class AlloyRecipeTests(unittest.TestCase):
    def test_catalog_recipes_match_in_any_order_and_outputs_exist(self):
        for ingredients, product, count, energy in recipes.ALLOYS:
            with self.subTest(ingredients=ingredients):
                inputs = [example_stack(ingredient) for ingredient in ingredients]
                inputs += [None] * (3 - len(inputs))
                for slots in itertools.permutations(inputs):
                    match = recipes.find_recipe(slots, "alloys")
                    self.assertEqual(match["output"], stack(product, count))
                    self.assertEqual(match["energy"], energy)
                    self.assertEqual(match["consume"], [s["count"] if s else 0 for s in slots])
                if product.startswith("enderio:"):
                    file_name = product.split(":")[1] + ".json"
                    self.assertTrue(any((BEHAVIOR / folder / file_name).exists()
                                        for folder in ("netease_items_beh", "netease_blocks")))

    def test_partial_alloy_accepts_incremental_counts_and_requires_distinct_slots(self):
        quartz = stack("minecraft:quartz", 3)
        self.assertTrue(recipes.can_accept([None] * 3, 1, quartz, "alloys"))
        self.assertIsNone(recipes.find_recipe([None, quartz, None], "alloys"))
        self.assertIsNone(recipes.find_recipe([quartz, quartz, None], "alloys"))
        self.assertIsNone(recipes.find_recipe([stack("minecraft:diamond"), quartz, None], "alloys"))

    def test_native_tagged_cross_mod_item_and_compound_ingredient(self):
        inputs = [None, stack("sample:gold"), stack("minecraft:soul_soil")]
        tags = lambda item: ["c:ingots/gold"] if item == "sample:gold" else []
        self.assertEqual(recipes.find_recipe(inputs, "all", tags)["output"],
                         stack("enderio:soularium_ingot"))
        self.assertIsNone(recipes.find_recipe(inputs, "furnace", tags))

    def test_furnace_batches_from_last_slot_and_preserves_returned_output(self):
        output = stack("sample:result", 2, 5)
        furnace = lambda name, aux: output if name == "sample:ore" else None
        inputs = [stack("sample:ore", 2), None, stack("sample:ore", 2)]
        match = recipes.find_recipe(inputs, "furnace", furnace_recipe=furnace)
        self.assertEqual((match["consume"], match["energy"]), ([1, 0, 2], 1500))
        self.assertEqual(match["output"], stack("sample:result", 6, 5))
        self.assertEqual(output["count"], 2)
        self.assertFalse(recipes.can_accept(inputs, 1, stack("sample:other"), "furnace",
                                            furnace_recipe=furnace))
        self.assertIsNone(recipes.find_recipe(inputs, "alloys", furnace_recipe=furnace))

    def test_furnace_rejects_incompatible_auxiliary_variants(self):
        furnace = lambda name, aux: stack("sample:red" if aux == 2 else "sample:blue")
        inputs = [stack("sample:ore", aux=2), None, stack("sample:ore")]
        self.assertIsNone(recipes.find_recipe(inputs, "furnace", furnace_recipe=furnace))

    def test_sized_native_furnace_recipes_count_complete_operations(self):
        furnace = lambda name, aux: dict(stack("sample:result"), input_count=2)
        first = stack("sample:blend")
        self.assertTrue(recipes.can_accept([None] * 3, 0, first, "furnace", furnace_recipe=furnace))
        self.assertIsNone(recipes.find_recipe([first, None, None], "furnace", furnace_recipe=furnace))
        inputs = [stack("sample:blend", 2), None, stack("sample:blend", 3)]
        match = recipes.find_recipe(inputs, "furnace", furnace_recipe=furnace)
        self.assertEqual(match["consume"], [1, 0, 3])
        self.assertEqual(match["output"], stack("sample:result", 2))

    def test_all_materials_referenced_by_local_tags_have_textures(self):
        atlas = json.loads((RESOURCES / "textures/item_texture.json").read_text())["texture_data"]
        for tag in recipes.TAG_MEMBERS.values():
            for name in tag:
                if name.startswith("enderio:") and (BEHAVIOR / "netease_items_beh" /
                                                      (name[8:] + ".json")).exists():
                    with self.subTest(item=name):
                        definition = RESOURCES / "netease_items_res" / (name[8:] + ".json")
                        item = json.loads(definition.read_text())["minecraft:item"]
                        icon = item["components"]["minecraft:icon"]
                        self.assertTrue((RESOURCES / (atlas[icon]["textures"] + ".png")).exists())
