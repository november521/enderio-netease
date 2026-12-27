import json
import unittest

from pack_paths import BEHAVIOR, ITEM_FILES


def read(folder, name):
    return json.loads((BEHAVIOR / folder / (name + ".json")).read_bytes())


class CrystalAndPowderTests(unittest.TestCase):
    def test_workbench_crystals_use_the_upstream_patterns_and_tags(self):
        recipes = {
            "pulsating_crystal": (["PPP", "PDP", "PPP"], {"P": "c:nuggets/pulsating_alloy", "D": "c:gems/diamond"}),
            "vibrant_crystal": (["PPP", "PDP", "PPP"], {"P": "c:nuggets/vibrant_alloy", "D": "c:gems/emerald"}),
            "weather_crystal": ([" P ", "VEV", " P "], {
                "P": "c:gems/pulsating_crystal", "V": "c:gems/vibrant_crystal", "E": "c:gems/ender_crystal"}),
        }
        for name, (pattern, tags) in recipes.items():
            with self.subTest(name=name):
                recipe = read("netease_recipes", name)["minecraft:recipe_shaped"]
                self.assertEqual(recipe["tags"], ["crafting_table"])
                self.assertEqual(recipe["pattern"], pattern)
                self.assertEqual(recipe["key"], {symbol: {"tag": tag} for symbol, tag in tags.items()})
                self.assertEqual(recipe["result"], {"item": "enderio:" + name, "count": 1})
        for name in ("pulsating_crystal", "vibrant_crystal", "ender_crystal"):
            tag = read("netease_tags", "gems_" + name)
            self.assertEqual(tag["identifier"], "c:gems/" + name)
            self.assertIn("enderio:" + name, tag["items"])

    def test_metal_powders_are_the_input_at_both_furnaces(self):
        for metal in ("iron", "gold", "copper"):
            with self.subTest(metal=metal):
                recipe = read("netease_recipes", metal + "_ingot_from_powder")["minecraft:recipe_furnace"]
                self.assertCountEqual(recipe["tags"], ["furnace", "blast_furnace"])
                self.assertEqual(recipe["input"], "enderio:powdered_" + metal)
                self.assertEqual(recipe["output"], {"item": "minecraft:" + metal + "_ingot", "count": 1})

    def test_tooltips_distinguish_machine_products_from_recipe_less_powder(self):
        # Tin can be a tagged secondary output. Checking only literal result IDs would miss it.
        mills = read("modconfigs", "enderio_sag_milling")["recipes"].values()
        tags = {}
        for path in (BEHAVIOR / "netease_tags").glob("*.json"):
            tag = json.loads(path.read_bytes())
            if tag["type"] == "item":
                tags[tag["identifier"]] = tag["items"]
        powders = set()
        for recipe in mills:
            for output in recipe["outputs"]:
                item = output["item"]
                ids = tags.get(item["tag"], ()) if "tag" in item else [item["id"]]
                powders.update(name for name in ids if name.startswith("enderio:") and "powder" in name)
        self.assertIn("enderio:powdered_tin", powders)
        self.assertEqual(len(powders), 15)
        binders = read("modconfigs", "enderio_soul_binding")["recipes"].values()
        bound = {recipe["output"]["id"] for recipe in binders}
        bound = bound & {"enderio:ender_crystal", "enderio:enticing_crystal", "enderio:prescient_crystal"}
        self.assertEqual(len(bound), 3)
        for ids, label in ((powders, "半自磨机"), (bound, "灵魂绑定器"), ({"enderio:confusing_powder"}, "无制作配方")):
            for identifier in ids:
                with self.subTest(identifier=identifier):
                    item = json.loads(ITEM_FILES[identifier.split(":")[1]].read_bytes())["minecraft:item"]
                    self.assertIn(label, item["components"]["netease:customtips"]["value"])
