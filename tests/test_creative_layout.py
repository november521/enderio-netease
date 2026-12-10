import json
import unittest

from pack_paths import RESOURCES


class CreativeLayoutTests(unittest.TestCase):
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
