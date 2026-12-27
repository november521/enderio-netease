import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR, BLOCK_FILES, ITEM_FILES, RESOURCES, creative_items

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.tools.soul_vial import TEMPLATE_AUX, VIAL


class CreativeLayoutTests(unittest.TestCase):
    def test_both_inventory_screens_keep_the_engine_recipe_grid(self):
        ui = RESOURCES / "ui"
        for name in ("inventory_screen.json", "inventory_screen_pocket.json", "enderio_slots.json"):
            self.assertFalse((ui / name).exists())
        for path in json.loads((ui / "_ui_defs.json").read_bytes())["ui_defs"]:
            data = json.loads((RESOURCES / path).read_bytes())
            self.assertNotIn(data["namespace"], ("crafting", "crafting_pocket", "enderio_creative", "enderio_slots"))
        client = (BEHAVIOR / "EnderIOScripts/client.py").read_text(encoding="utf8")
        self.assertFalse((BEHAVIOR / "EnderIOScripts/creative.py").exists())
        for token in ("creative_layout", "EnderIOScripts.creative", "CreativeTab", "GridComponentSizeChangedClientEvent"):
            self.assertNotIn(token, client)

    def test_native_tab_lists_registered_items_once(self):
        tab, = json.loads((BEHAVIOR / "netease_tab/enderio.json").read_bytes())["category"]
        self.assertEqual(tab["name"], "enderio")
        self.assertFalse(tab["sort_by_identifier"])
        self.assertTrue((RESOURCES / (tab["icon"] + ".png")).is_file())
        ids = creative_items()
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 219)

    def test_numbered_registration_files_keep_the_java_reference_order(self):
        ranks = {}
        for full in set(creative_items()) - set(TEMPLATE_AUX):
            name = full.split(":")[1]
            path = ITEM_FILES.get(name) or BLOCK_FILES[name]
            self.assertRegex(path.name, r"^\d{4}_" + name + r"\.json$")
            number = int(path.name[:4])
            rank = 10000 - number if name in BLOCK_FILES else number
            self.assertNotIn(rank, ranks)
            ranks[rank] = name
        order = [ranks[i] for i in sorted(ranks)]
        alloys = "conductive_alloy energetic_alloy vibrant_alloy redstone_alloy pulsating_alloy dark_steel soularium end_steel".split()
        self.assertEqual(order[:16], [metal + suffix for suffix in ("_ingot", "_nugget") for metal in alloys])
        balls, = json.loads((BEHAVIOR / "netease_group/enderio.json").read_bytes())["groups"]
        self.assertEqual(["enderio:" + n for n in order[16:24]], balls["list"])
        self.assertEqual(order[24:27], ["silicon", "grains_of_infinity", "infinity_rod"])
        self.assertEqual(order[79:90], ["energy_conduit", "enhanced_energy_conduit", "ender_energy_conduit",
                                       "fluid_conduit", "pressurized_fluid_conduit", "ender_fluid_conduit",
                                       "conduit_bundle", "enhanced_item_conduit", "ender_item_conduit",
                                       "redstone_conduit", "basic_item_filter"])
        self.assertEqual(order[90:101], [f + "_bucket" for f in (
            "nutrient_distillation", "dew_of_the_void", "vapor_of_levity", "hootch", "rocket_fuel",
            "fire_water", "xp_juice", "liquid_sunshine", "liquid_darkness", "cloud_seed", "cloud_seed_concentrated")])
        self.assertEqual(order[101:109], [metal + "_block" for metal in alloys])
        self.assertEqual(order[125:129], ["fluid_tank", "pressurized_fluid_tank", "powered_spawner", "soul_engine"])
        self.assertEqual(order[131:136], ["vibrant_photovoltaic_module", "basic_capacitor_bank",
                                          "advanced_capacitor_bank", "vibrant_capacitor_bank", "clear_glass"])
        self.assertEqual(order[-2:], ["clear_glass_e", "fused_quartz_e"])
        item_names = [path.stem for path in sorted(ITEM_FILES.values())]
        self.assertTrue(all(name.startswith("soul_vial_") for name in item_names[-78:]))

    def test_native_groups_use_distinct_visible_members(self):
        groups = [g for p in (BEHAVIOR / "netease_group").glob("*.json")
                  for g in json.loads(p.read_bytes())["groups"]]
        members = [name for g in groups for name in g["list"]]
        self.assertEqual(len(members), len(set(members)))
        self.assertLessEqual(set(members), set(creative_items()))
        self.assertTrue(all(len(g["list"]) >= 2 for g in groups))

    def test_only_grinding_balls_and_prefilled_soul_vials_are_grouped(self):
        groups = [group for path in (BEHAVIOR / "netease_group").rglob("*.json")
                  for group in json.loads(path.read_bytes())["groups"]]
        ids = set(creative_items())
        balls = {name for name in ids if name.endswith("_grinding_ball")}
        self.assertEqual(len(balls), 8)
        expected = {"itemGroup.name.enderio_grinding_balls": balls,
                    "itemGroup.name.enderio_soul_vial": set(TEMPLATE_AUX)}
        self.assertCountEqual([group["group_name"] for group in groups], expected.keys())
        for group in groups:
            self.assertCountEqual(group["list"], expected[group["group_name"]])
            self.assertIn(group["icon"], group["list"])
        for locale in ("zh_CN", "en_US"):
            lines = (RESOURCES / "texts" / (locale + ".lang")).read_text(encoding="utf8").splitlines()
            keys = [line.split("=", 1)[0] for line in lines if line.startswith("itemGroup.name.enderio_")]
            self.assertCountEqual(keys, expected.keys())
        flat = ids - balls - set(TEMPLATE_AUX)
        self.assertEqual(len(flat), 133)
        self.assertIn("enderio:basic_capacitor_bank", flat)
        self.assertEqual(sum(name.endswith("_bucket") for name in flat), 11)
        self.assertTrue({VIAL, "enderio:fluid_tank", "enderio:pressurized_fluid_tank"} <= flat)

    def test_netease_group_references_registered_items_instead_of_catalog_data_values(self):
        self.assertFalse((BEHAVIOR / "item_catalog/crafting_item_catalog.json").exists())
        data = json.loads((BEHAVIOR / "netease_group/soul_vials.json").read_bytes())
        group, = data["groups"]
        variants = json.loads((BEHAVIOR / "modconfigs/enderio_soul_binding.json").read_bytes())["vials"]
        expected = {VIAL + "_" + v["entity"].split(":")[1]:int(k) for k,v in variants.items()}
        self.assertEqual(expected, TEMPLATE_AUX)
        self.assertEqual(len(expected), 78)
        self.assertEqual(group["list"], sorted(expected))
        self.assertIn(group["icon"], group["list"])
        self.assertNotIn(VIAL, group["list"])
        for name in group["list"]:
            path = name.split(":")[1] + ".json"
            beh = json.loads((BEHAVIOR / "netease_items_beh" / path).read_bytes())["minecraft:item"]
            res = json.loads((RESOURCES / "netease_items_res" / path).read_bytes())["minecraft:item"]
            self.assertEqual(beh["description"], {"identifier":name, "category":"enderio"})
            self.assertTrue(beh["components"]["minecraft:foil"])
            self.assertTrue(beh["components"]["netease:liquid_clipped"])
            self.assertEqual(res["description"]["identifier"], name)
            self.assertEqual(res["components"]["minecraft:icon"], "enderio_soul_vial_filled")
        for locale in ("zh_CN", "en_US"):
            lang = (RESOURCES / "texts" / (locale + ".lang")).read_text(encoding="utf8")
            self.assertIn(group["group_name"] + "=", lang)
