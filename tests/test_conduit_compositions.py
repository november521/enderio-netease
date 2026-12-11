import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR, RESOURCES, ROOT

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.bundle import (COMPOSITIONS, PART_ITEMS, REDSTONE_PART, ITEM_TIERS,
                                                FLUID_PARTS, content_state, install_part, new_bundle)
    from EnderIOScripts.conduits.layout import (FAMILY_ORDER, family_port_offset, pick_family, render_values)
    from EnderIOScripts.conduits.port_views import PORT_RENDER_FIELDS


def load(path):
    return json.loads(path.read_bytes())


class ConduitCompositionTests(unittest.TestCase):
    def test_all_127_nonempty_compositions_survive_structure_placement_and_drop_once(self):
        self.assertEqual(len(COMPOSITIONS), 128)
        self.assertEqual(len(set(COMPOSITIONS)), 128)
        for host in PART_ITEMS.values():
            short = host.split(":")[1]
            definition = load(BEHAVIOR / "netease_blocks" / (short + ".json"))["minecraft:block"]
            drops = {}
            for perm in definition["permutations"]:
                loot = perm["components"].get("minecraft:loot")
                if loot:
                    drops[perm["condition"]] = loot
            for parts in COMPOSITIONS[1:]:
                if host == PART_ITEMS[REDSTONE_PART] and REDSTONE_PART not in parts:
                    continue
                bundle = {"parts": {part: {"sides": {}} for part in parts}}
                code = content_state(bundle, host)
                self.assertEqual(new_bundle(host, code)["parts"], bundle["parts"])
                loot = definition["components"]["minecraft:loot"]
                if code:
                    low = "query.block_state('enderio:content') == " + str(code % 16)
                    full = low + " && query.block_state('enderio:content_page') == " + str(code // 16)
                    loot = drops.get(full, drops.get(low, loot))
                pools = load(BEHAVIOR / loot)["pools"]
                self.assertCountEqual([p["entries"][0]["name"] for p in pools], [PART_ITEMS[p] for p in parts])

    def test_upgrades_preserve_ports_and_do_not_downgrade_or_duplicate(self):
        bundle = new_bundle(PART_ITEMS[FLUID_PARTS[0]])
        bundle["parts"][FLUID_PARTS[0]]["sides"]["east"] = {"insert_channel": "blue"}
        bundle, old = install_part(bundle, FLUID_PARTS[2])
        self.assertEqual(old, FLUID_PARTS[0])
        self.assertEqual(bundle["parts"][FLUID_PARTS[2]]["sides"]["east"]["insert_channel"], "blue")
        self.assertEqual(install_part(bundle, FLUID_PARTS[1]), (None, None))
        bundle, _ = install_part(bundle, ITEM_TIERS[1])
        self.assertEqual(install_part(bundle, ITEM_TIERS[2])[1], ITEM_TIERS[1])
        self.assertEqual(install_part(bundle, ITEM_TIERS[1]), (None, None))

    def test_world_and_break_ray_use_the_same_four_lane_offsets(self):
        row = (0, 0, 0, 12, 0, 12, 3, 1, 0, 12, 2, 0, 12, 1, 1)
        offsets = [family_port_offset(row, family, 2) for family in FAMILY_ORDER]
        self.assertEqual(len(set(offsets)), 4)
        for family, (dx, dy, _) in zip(FAMILY_ORDER, offsets):
            self.assertEqual(pick_family((0.5 + dx, 0.5 + dy, -1), (0, 0, 1), (0, 0, 0), row), family)
        fields = dict(zip(PORT_RENDER_FIELDS, render_values(row)))
        self.assertEqual([fields[k] for k in ("multi", "multi_energy_tier", "fluid_tier", "power_active")], [1, 3, 2, 1])
        for family in FAMILY_ORDER:
            self.assertGreater(fields[family + "_grid"], 0)

    def test_registered_graphics_names_and_crafting_entries(self):
        blocks = load(RESOURCES / "blocks.json")
        atlas = load(RESOURCES / "textures/terrain_texture.json")["texture_data"]
        creative = load(ROOT / "docs/java-creative-order.json")
        recipes = {}
        for path in (BEHAVIOR / "netease_recipes").glob("*.json"):
            d = load(path).get("minecraft:recipe_shaped", {})
            item = d.get("result", {}).get("item")
            if item in PART_ITEMS.values():
                self.assertEqual(d["result"]["count"], 8)
                recipes.setdefault(item, []).append(d)
        self.assertEqual(sum(map(len, recipes.values())), 16)
        for host in PART_ITEMS.values():
            self.assertIn(host, recipes)
            self.assertEqual(creative.count(host), 1)
            tile = blocks[host]["textures"]
            self.assertTrue((RESOURCES / (atlas[tile]["textures"] + ".png")).exists())
            for lang in ("zh_CN", "en_US"):
                self.assertIn("tile." + host + ".name=", (RESOURCES / "texts" / (lang + ".lang")).read_text(encoding="utf8"))
        rod = load(BEHAVIOR / "netease_recipes/infinity_rod.json")["minecraft:recipe_shaped"]
        self.assertEqual(rod["pattern"], [" NG", "NSN", "GN "])
        self.assertEqual(rod["key"], {"N": {"tag": "c:nuggets/dark_steel"},
                                     "G": {"tag": "c:dusts/grains_of_infinity"}, "S": {"item": "minecraft:stick"}})
        self.assertEqual(rod["result"], {"item": "enderio:infinity_rod", "count": 1})

