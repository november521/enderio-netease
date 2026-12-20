import json
import sys
import unittest
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR, RESOURCES, ROOT, creative_panel

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.creative_layout import CreativeLayout, GROUP_SIZE, ORDER, SORTED_HEAD, slot_order
    from EnderIOScripts.tools.soul_vial import TEMPLATE_AUX, VIAL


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
                panel = creative_panel(ui, mode)
                # A plain panel silently falls back to item zero after reporting unknown properties.
                self.assertEqual(panel["type"], "collection_panel")
                self.assertEqual(panel["collection_name"], "recipe_book")
                indices = [next(iter(row.values()))["collection_index"] for row in panel["controls"]]
                self.assertTrue(indices)
                self.assertEqual(sorted(indices), list(range(len(indices))))

    def test_creative_tab_uses_only_native_recipe_book_slots(self):
        ui = json.loads((RESOURCES / "ui/enderio_creative.json").read_bytes())
        self.assertEqual(set(ui), {"namespace", "classic", "pocket", "expanded_slot@crafting.grid_item_for_recipe_book"})
        order = json.loads((ROOT / "docs/java-creative-order.json").read_bytes())
        self.assertEqual(order.count(VIAL), 1)
        self.assertEqual(order[order.index(VIAL)+1], "enderio:void_vial")
        for mode, size, columns in (("classic", 18, 13), ("pocket", 28, 7)):
            layout, node = CreativeLayout(), Mock()
            names = ["cell_" + str(i) for i in range(len(order) + 1 + len(TEMPLATE_AUX))]
            path = "/root/enderio_ordered_slots"
            controls = {p: Mock() for p in ["/root", path] + [path + "/" + n for n in names]}
            node.GetChildrenName.side_effect = {"/root":["enderio_ordered_slots"], path:names}.get
            node.GetBaseUIControl.side_effect = controls.get
            controls[path+"/cell_0"].GetSize.return_value = (size, size)
            layout.screen_changed({"screenName":"inventory_screen" + ("_pocket" if mode == "pocket" else "")}, True)
            for width, expanded in ((columns, False), (columns, True), (columns - 2, True), (columns - 2, False)):
                controls[path].GetSize.return_value = (width*size+2, 180)
                controls[path+"/"+names[len(order)+1]].GetVisible.return_value = expanded
                layout.update(node, "/root")
                count = len(order) + 1 + (len(TEMPLATE_AUX) if expanded else 0)
                for index, native in enumerate(list(ORDER) + list(range(len(order), count))):
                    slot = controls[path+"/"+names[native]]
                    slot.SetPosition.assert_called_with(((index%width)*size, (index//width)*size))
                    slot.asButton.assert_not_called()
                controls[path].SetFullSize.assert_called_with("y", {"absoluteValue": ((count+width-1)//width)*size})
            node.CreateChildControl.assert_not_called()
            layout.screen_changed({"screenName":"inventory_screen"}, False)
            self.assertIsNone(layout.path)

    def test_group_positions_preserve_every_native_slot_and_java_order(self):
        order = json.loads((ROOT / "docs/java-creative-order.json").read_bytes())
        self.assertEqual(GROUP_SIZE, len(TEMPLATE_AUX))
        for head in range(len(order) + 1):
            for expanded in (False, True):
                group = ["group"] + (sorted(TEMPLATE_AUX) if expanded else [])
                native = sorted(order)
                native[head:head] = group
                indices = slot_order(len(native), head)
                self.assertEqual([native[i] for i in indices], order + group)
        ui = json.loads((RESOURCES / "ui/enderio_creative.json").read_bytes())
        for mode in ("classic", "pocket"):
            slots = creative_panel(ui, mode)["controls"]
            for i in range(len(order)+1, len(slots)):
                self.assertIn("cell_%d@enderio_creative.expanded_slot" % i, slots[i])
            bindings = ui["expanded_slot@crafting.grid_item_for_recipe_book"]["bindings"]
            self.assertEqual(bindings[0]["binding_collection_name"], "recipe_book")
            self.assertEqual(bindings[1]["source_property_name"], "(#recipe_book_total_items > %d)" % (len(order)+1))
            self.assertEqual(bindings[1]["target_property_name"], "#visible")

    def test_native_group_header_is_read_without_replacing_its_button(self):
        layout, node = CreativeLayout(), Mock()
        layout.path = "/root/enderio_ordered_slots"
        for index in (0, SORTED_HEAD, len(ORDER)):
            renderer = Mock()
            renderer.asItemRenderer.return_value.GetUiItem.return_value = {"itemName":"enderio:soul_vial_allay"}
            controls = {layout.path + "/cell_%d/item_cell/item/common.item_renderer" % index:renderer}
            node.GetBaseUIControl.side_effect = controls.get
            self.assertEqual(layout.group_start(node), index)
            renderer.asButton.assert_not_called()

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
