import json
import unittest

from pack_paths import RESOURCES


class CreativeLayoutTests(unittest.TestCase):
    def test_scroll_overrides_merge_at_the_native_screen_paths_only(self):
        ui = RESOURCES / "ui"
        defs = json.loads((ui / "_ui_defs.json").read_bytes())["ui_defs"]
        self.assertIn("ui/enderio_creative.json", defs)
        for mode, suffix, namespace in (("classic", "", "crafting"), ("pocket", "_pocket", "crafting_pocket")):
            name = "inventory_screen" + suffix + ".json"
            key = "recipe_book_scroll_panel{0}@{1}.scroll_panel{0}".format(suffix, namespace)
            data = json.loads((ui / name).read_bytes())
            self.assertEqual(data["namespace"], namespace)
            self.assertEqual(data[key]["$scrolling_content"], "enderio_creative." + mode)
            self.assertNotIn("ui/" + name, defs)
            for path in defs:
                definition = json.loads((RESOURCES / path).read_bytes())
                if definition["namespace"] == namespace:
                    self.assertNotIn(key, definition)

    def test_manual_recipe_slots_have_a_native_collection_parent(self):
        ui = json.loads((RESOURCES / "ui/enderio_creative.json").read_bytes())
        for mode in ("classic", "pocket"):
            with self.subTest(mode=mode):
                panel = next(row["enderio_ordered_slots"] for row in ui[mode]["controls"]
                             if "enderio_ordered_slots" in row)
                # A plain panel silently falls back to item zero after reporting unknown properties.
                self.assertEqual(panel["type"], "collection_panel")
                self.assertEqual(panel["collection_name"], "recipe_book")
                indices = [row["cell_{}@crafting.grid_item_for_recipe_book".format(i)]["collection_index"]
                           for i, row in enumerate(panel["controls"])]
                self.assertTrue(indices)
                self.assertEqual(sorted(indices), list(range(len(indices))))
