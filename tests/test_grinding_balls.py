import json
import sys
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR, RESOURCES, creative_panel

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.sag_mill import grinding_balls as balls


# EIOItems registration order and the 8.2.14-beta data-map values.
ALLOYS = (
    ("energetic_alloy", 1.6, 1.1, 1.1, 80000),
    ("vibrant_alloy", 1.75, 1.35, 1.13, 80000),
    ("redstone_alloy", 1.0, 1.0, 0.35, 30000),
    ("conductive_alloy", 1.35, 1.0, 1.0, 40000),
    ("pulsating_alloy", 1.0, 1.85, 1.0, 100000),
    ("dark_steel", 1.35, 2.0, 0.7, 125000),
    ("soularium", 1.2, 2.15, 0.9, 80000),
    ("end_steel", 1.4, 2.4, 0.7, 75000),
)


def read_json(path):
    return json.loads(path.read_bytes())


class GrindingBallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.definitions = read_json(BEHAVIOR / balls.CONFIG_PATH)["values"]

    def test_registered_balls_stack_and_craft_from_tagged_ingots(self):
        for alloy, output, bonus, power, durability in ALLOYS:
            with self.subTest(alloy=alloy):
                name = alloy + "_grinding_ball"
                identifier = "enderio:" + name
                self.assertEqual(self.definitions[identifier], {
                    "OutputMultiplier": output, "BonusMultiplier": bonus, "PowerUse": power, "Durability": durability})
                item = read_json(BEHAVIOR / "netease_items_beh" / (name + ".json"))["minecraft:item"]
                self.assertEqual(item["description"]["identifier"], identifier)
                components = item["components"]
                self.assertEqual(components["minecraft:max_stack_size"], 64)
                self.assertNotIn("minecraft:max_damage", components)
                self.assertNotIn("minecraft:durability", components)
                lines = components["netease:customtips"]["value"].splitlines()
                self.assertEqual(lines, ["§b{}{}％§r".format(label, round(value * 100))
                    for label, value in (("主产物产出", output), ("副产物产出", bonus), ("能量消耗", power))])
                recipe = read_json(BEHAVIOR / "netease_recipes" / (name + ".json"))["minecraft:recipe_shaped"]
                self.assertEqual(recipe["pattern"], [" I ", "III", " I "])
                self.assertEqual(recipe["key"], {"I": {"tag": "c:ingots/" + alloy}})
                self.assertEqual(recipe["result"], {"item": identifier, "count": 24})

    def test_inventory_icons_keep_only_the_opaque_java_ball_in_every_frame(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is required to inspect item textures")

        atlas = read_json(RESOURCES / "textures/item_texture.json")["texture_data"]
        for alloy, *_ in ALLOYS:
            name = alloy + "_grinding_ball"
            item = read_json(RESOURCES / "netease_items_res" / (name + ".json"))["minecraft:item"]
            icon = item["components"]["minecraft:icon"]
            with self.subTest(item=name), Image.open(RESOURCES / (atlas[icon]["textures"] + ".png")) as image:
                frames = 26 if alloy == "end_steel" else 1
                self.assertEqual(image.size, (16, 16 * frames))
                alpha = image.convert("RGBA").getchannel("A")
                for top in range(0, image.height, 16):
                    frame = alpha.crop((0, top, 16, top + 16))
                    self.assertEqual(sorted(frame.getcolors()), [(112, 255), (144, 0)])
                    self.assertEqual(frame.getbbox(), (2, 2, 14, 14))

    def test_native_creative_slots_follow_java_after_the_last_nugget(self):
        visible = []
        for folder, kind in (("netease_items_beh", "item"), ("netease_blocks", "block")):
            for path in (BEHAVIOR / folder).glob("*.json"):
                desc = read_json(path)["minecraft:" + kind]["description"]
                if desc.get("category") == "enderio":
                    visible.append(desc["identifier"])
        group, = read_json(BEHAVIOR / "netease_group/soul_vials.json")["groups"]
        visible = sorted(set(visible) - set(group["list"]))
        expected = ["enderio:" + row[0] + "_grinding_ball" for row in ALLOYS]
        layout = read_json(RESOURCES / "ui/enderio_creative.json")
        for mode in ("classic", "pocket"):
            panel = creative_panel(layout, mode)
            cells = [next(iter(row.values())) for row in panel["controls"][:len(visible)]]
            cells.sort(key=lambda row: tuple(reversed(row["offset"])))
            ids = [visible[row["collection_index"]] for row in cells]
            start = ids.index("enderio:end_steel_nugget") + 1
            self.assertEqual(ids[start:start + 9], expected + ["enderio:silicon"])

    def test_claim_only_on_eligible_output_and_apply_wear_only_to_the_active_ball(self):
        spare = {"newItemName": "enderio:vibrant_alloy_grinding_ball", "count": 2, "extraId": "reserve"}
        active = {}
        self.assertEqual(balls.recipe_modifiers(active, "multiply_output"), (1, 1, 1))
        self.assertEqual(balls.apply_wear(active, "multiply_output", 4000), {})
        self.assertEqual(balls.claim_after_output(active, "none", spare, self.definitions), ({}, spare))
        active, reserve = balls.claim_after_output(active, "chance_only", spare, self.definitions)
        self.assertEqual(reserve, dict(spare, count=1))
        self.assertEqual(spare["count"], 2)
        self.assertEqual(balls.remaining_fraction(active), 1.0)
        self.assertEqual(balls.claim_after_output(active, "multiply_output", reserve, self.definitions), (active, reserve))
        snapshot = balls.recipe_modifiers(active, "multiply_output")
        self.assertEqual(balls.recipe_modifiers(active, "chance_only"), (1, 1.35, 1.13))
        self.assertEqual(balls.recipe_modifiers(active, "none"), (1, 1, 1.13))
        self.assertEqual(balls.apply_wear(active, "none", 6000), active)
        self.assertEqual(balls.apply_wear(active, "chance_only", 0), active)

        worn = balls.apply_wear(active, "chance_only", 79999)
        self.assertAlmostEqual(balls.remaining_fraction(worn), 1 / 80000)
        for last_debit in (1, 200):
            broken = balls.apply_wear(worn, "multiply_output", last_debit)
            self.assertEqual(broken, {})
            self.assertEqual(balls.remaining_fraction(broken), 0.0)
            fresh, empty = balls.claim_after_output(broken, "multiply_output", reserve, self.definitions)
            self.assertIsNone(empty)
            self.assertEqual(balls.remaining_fraction(fresh), 1.0)
        self.assertEqual(snapshot, (1.75, 1.35, 1.13))

    def test_machine_save_restores_claimed_profile_and_damage_independently_of_the_reserve(self):
        spare = {"itemName": "enderio:dark_steel_grinding_ball", "count": 64}
        definitions = {spare["itemName"]: dict(self.definitions[spare["itemName"]])}
        active, reserve = balls.claim_after_output({}, "multiply_output", spare, definitions)
        worn = balls.apply_wear(active, "multiply_output", 12501)
        definitions[spare["itemName"]]["Durability"] = 1
        saved = json.loads(json.dumps({"active": worn, "reserve": reserve}))
        self.assertEqual(saved["reserve"]["count"], 63)
        self.assertEqual(saved["active"]["GrindingBal"]["Durability"], 125000)
        self.assertEqual(saved["active"]["GrindingBallDamage"], 12501)
        self.assertEqual(balls.apply_wear(saved["active"], "chance_only", 112499), {})

    def test_flint_comes_from_the_same_map_and_unknown_items_are_left_in_the_slot(self):
        for spare in (None, {"newItemName": "minecraft:stone", "count": 1},
                      {"newItemName": "minecraft:flint", "count": 0}):
            self.assertEqual(balls.claim_after_output({}, "multiply_output", spare, self.definitions), ({}, spare))
        active, reserve = balls.claim_after_output({}, "multiply_output", {"itemName": "minecraft:flint", "count": 1},
                                                  self.definitions)
        self.assertIsNone(reserve)
        self.assertEqual(balls.recipe_modifiers(active, "multiply_output"), (1.2, 1.25, 0.85))
        self.assertEqual(balls.apply_wear(active, "chance_only", 24000), {})
