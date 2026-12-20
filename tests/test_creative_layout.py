import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR, RESOURCES, ROOT

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.tools.soul_vial import TEMPLATE_AUX, VIAL


class CreativeLayoutTests(unittest.TestCase):
    def test_both_inventory_screens_keep_the_engine_recipe_grid(self):
        ui = RESOURCES / "ui"
        for name in ("inventory_screen.json", "inventory_screen_pocket.json"):
            self.assertFalse((ui / name).exists())
        for path in json.loads((ui / "_ui_defs.json").read_bytes())["ui_defs"]:
            data = json.loads((RESOURCES / path).read_bytes())
            self.assertNotIn(data["namespace"], ("crafting", "crafting_pocket", "enderio_creative"))
        client = (BEHAVIOR / "EnderIOScripts/client.py").read_text(encoding="utf8")
        self.assertNotIn("creative_layout", client)

    def test_native_tab_contains_all_regular_items_and_one_vial_group(self):
        tab, = json.loads((BEHAVIOR / "netease_tab/enderio.json").read_bytes())["category"]
        self.assertEqual(tab["name"], "enderio")
        self.assertTrue(tab["sort_by_identifier"])
        self.assertTrue((RESOURCES / (tab["icon"] + ".png")).is_file())
        group, = json.loads((BEHAVIOR / "netease_group/soul_vials.json").read_bytes())["groups"]
        ids = []
        for folder, kind in (("netease_items_beh", "item"), ("netease_blocks", "block")):
            for path in (BEHAVIOR / folder).glob("*.json"):
                desc = json.loads(path.read_bytes())["minecraft:" + kind]["description"]
                if desc.get("category") == tab["name"]:
                    ids.append(desc["identifier"])
        ordinary = json.loads((ROOT / "docs/java-creative-order.json").read_bytes())
        self.assertEqual(len(ids), len(set(ids)))
        self.assertCountEqual(ids, ordinary + group["list"])
        native = sorted(ordinary + [group["list"][0]])
        self.assertEqual(native[native.index(VIAL) + 1], group["list"][0])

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
