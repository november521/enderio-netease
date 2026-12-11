import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.item_filter import configure_filter, filter_settings


class ItemTooltipTests(unittest.TestCase):
    def test_static_descriptions_do_not_repeat_the_native_title(self):
        for path in (BEHAVIOR / "netease_items_beh").glob("*.json"):
            components = json.loads(path.read_bytes())["minecraft:item"].get("components", {})
            if "netease:customtips" in components:
                with self.subTest(item=path.stem):
                    self.assertNotIn("%name%", components["netease:customtips"]["value"])

    def test_filter_switches_modes_from_component_and_saved_instance_text(self):
        path = BEHAVIOR / "netease_items_beh/basic_item_filter.json"
        item = json.loads(path.read_bytes())["minecraft:item"]
        body = item["components"]["netease:customtips"]["value"]
        self.assertEqual(body.splitlines(), ["§7装入导管后，点击齿轮配置§r", "白名单"])
        allow_tip = ("%name%\n" + body).encode()
        deny_tip = allow_tip.replace("白名单".encode(), "黑名单".encode())
        stack = {"newItemName": item["description"]["identifier"], "count": 1, "customTips": body}
        settings = filter_settings(stack)
        settings["deny"] = True
        denied = configure_filter(stack, settings)
        self.assertEqual(denied["customTips"], deny_tip)
        settings["deny"] = False
        self.assertEqual(configure_filter(denied, settings)["customTips"], allow_tip)
