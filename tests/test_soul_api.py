from copy import deepcopy
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.api.soul import CONFIG, Soul, SoulBindings
    from EnderIOScripts.item_stack import _encode_nbt_strings
    from EnderIOScripts.api.soul.soul_bound_utils import LEGACY_KEY, NBT_KEY, SOUL_KEY
    from EnderIOScripts.foundation.entity_capture_utils import can_capture, mob_category
    from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes
    from EnderIOScripts.tools.soul_vial import CAPTURED, VIAL


DATA = json.loads((BEHAVIOR / CONFIG).read_bytes())
SPAWNER = "enderio:powered_spawner"


def item(name, aux=0, **fields):
    return dict(newItemName=name, newAuxValue=aux, count=1, **fields)


def old_tag(text):
    return {"__type__": 8, "__value__": text}


class SoulApiTests(unittest.TestCase):
    def setUp(self):
        self.api = SoulBindings(DATA["vials"])
        self.book = SoulBindingRecipes(DATA, SimpleNamespace(GetItemTags=lambda *_: []), self.api)
        self.record = {"identifier": old_tag("minecraft:villager_v2"), "Offers": {"Recipes": ["A" * 40000]},
                       "CustomName": "小明", "OwnerNew": 876, "Health": 13}
        # Independent fixtures for the two pre-0.4.128 storage formats.
        raw = json.dumps(self.record)
        parts = {str(i // 16000): old_tag(raw[i:i+16000]) for i in range(0, len(raw), 16000)}
        nbt = {"__type__": 10, "__value__": parts}
        header = old_tag(json.dumps(dict(entity="minecraft:villager", category="misc", name="村民"), sort_keys=True))
        self.vial = item(VIAL, CAPTURED, userData={"enderio:soul": header, "enderio:entity_nbt": nbt})
        self.old = item(SPAWNER, userData={"enderio:bound_soul": old_tag("minecraft:villager"),
                                          "enderio:entity_nbt": deepcopy(nbt), "upgrades": old_tag("speed")},
                        customTips="%name%\n§7绑定灵魂：村民§r")

    def test_legacy_tags_read_without_migrating_in_place(self):
        before = deepcopy(self.old)
        captured = self.api.get_bound_soul(self.vial)
        bound = self.api.get_bound_soul(self.old)
        template = self.api.get_bound_soul(item(VIAL, 68))
        self.assertTrue(captured.same_entity_and_tag(bound))
        self.assertTrue(bound.same_entity(template))
        self.assertFalse(bound.same_entity_and_tag(template))
        self.assertEqual(bound.native_type, "minecraft:villager_v2")
        self.assertEqual(bound.entity_tag, self.record)
        self.assertEqual(self.old, before)
        del self.old["userData"][NBT_KEY]
        self.assertEqual(self.api.get_bound_soul(self.old), template)

    def test_rebind_removes_stale_nbt_and_unbind_preserves_other_components(self):
        original = deepcopy(self.old)
        soul = self.api.get_bound_soul(item(VIAL, 22))
        result = self.api.bind_soul(self.old, soul)
        self.assertEqual(self.old, original)
        self.assertEqual(set(result["userData"]), {SOUL_KEY, "upgrades"})
        self.assertEqual(self.api.get_bound_soul(result), soul)
        self.assertEqual(result["customTips"].count("绑定灵魂"), 1)
        self.assertNotIn("村民", result["customTips"])
        self.assertEqual(self.api.remove_soul(result), item(SPAWNER, userData={"upgrades": old_tag("speed")}))
        self.assertTrue(self.api.has_soul(result))

    def test_bound_item_round_trip_is_independent_of_source_and_preserves_tips(self):
        target = item(SPAWNER, customTips="%name%\n原有提示", extraId="42")
        result = self.api.bind_soul(target, self.api.get_bound_soul(self.vial))
        self.assertNotIn(LEGACY_KEY, result["userData"])
        self.assertNotIn(NBT_KEY, result["userData"])
        self.assertTrue(all(tag["__type__"] == 8 for tag in result["userData"].values()))
        self.assertEqual(self.api.get_bound_soul(result), self.api.get_bound_soul(self.vial))
        self.vial["userData"][NBT_KEY]["__value__"].clear()
        restored = SoulBindings(DATA["vials"]).get_bound_soul(json.loads(json.dumps(result)))
        self.assertEqual(restored.entity_tag, self.record)
        self.assertEqual(self.api.remove_soul(result), target)

    def test_flat_parts_require_complete_numbering_and_matching_header(self):
        result = self.api.bind_soul(item(SPAWNER), self.api.get_bound_soul(self.vial))
        data = result["userData"]
        self.assertEqual(set(data), {SOUL_KEY, NBT_KEY + ".0", NBT_KEY + ".1", NBT_KEY + ".2"})
        self.assertEqual(json.loads(data[SOUL_KEY]["__value__"])["parts"], 3)
        for key in data:
            partial = dict(data)
            del partial[key]
            self.assertIsNone(self.api.get_bound_soul(item(SPAWNER, userData=partial)))
        mixed = dict(data)
        mixed[NBT_KEY] = self.vial["userData"][NBT_KEY]
        self.assertIsNone(self.api.get_bound_soul(item(SPAWNER, userData=mixed)))
        data[NBT_KEY + ".3"] = data.pop(NBT_KEY + ".1")
        self.assertIsNone(self.api.get_bound_soul(result))
        single = {NBT_KEY + ".1": old_tag("leftover")}
        self.assertFalse(self.api.is_empty_vial(item(VIAL, userData=single)))
        self.assertIsNone(self.api.get_vial_soul(item(VIAL, 43, userData=single)))

    def test_non_bindable_items_and_read_only_vials(self):
        soul = self.api.get_bound_soul(self.vial)
        for value in (self.vial, item(VIAL), item(VIAL, 43), item("minecraft:stone")):
            self.assertFalse(self.api.can_bind_soul(value))
            self.assertIsNone(self.api.bind_soul(value, soul))
            self.assertIsNone(self.api.remove_soul(value))
        self.assertIsNone(self.book.find(self.old, item(SPAWNER)))
        self.assertFalse(self.api.has_soul(item("minecraft:stone", userData=self.old["userData"])))

    def test_recipe_binds_based_on_output_capability(self):
        for name in ("enderio:broken_spawner", SPAWNER, "enderio:farming_station", "enderio:soul_engine",
                     "enderio:energetic_photovoltaic_module", "enderio:pulsating_photovoltaic_module",
                     "enderio:vibrant_photovoltaic_module"):
            product = self.book.product({"output": {"id": name}}, self.vial, item("test:input"))
            self.assertEqual(self.api.get_bound_soul(product).entity_tag, self.record)
        plain = item("test:plain")
        self.assertEqual(self.book.product({"output": {"id": "test:plain"}}, self.vial, plain), plain)

    def test_known_species_category_comes_from_the_registry_not_a_stale_bottle(self):
        soul = Soul.of({"identifier": "minecraft:pig"}, "monster", "猪")
        from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        vial = filled_stack(soul, 10, 10, None)
        self.assertEqual(self.book.find(vial, item("enderio:soularium_grinding_ball")),
                         "enderio:soulbinding/animal_token")

    def test_invalid_data_does_not_start_a_recipe_or_fall_back_to_a_default_mob(self):
        self.assertTrue(self.api.has_soul(self.vial))
        for bad in (None, {}, {"__value__": {"1": old_tag("{}")}}, {"__value__": {"0": old_tag("bad")}},
                    {"__value__": {"0": old_tag('{"identifier":"minecraft:pig"}')}}):
            self.vial["userData"][NBT_KEY] = bad
            self.assertFalse(self.api.is_filled_vial(self.vial))
            self.assertFalse(self.book.accepts(0, self.vial))
            self.assertIsNone(self.book.find(self.vial, item(SPAWNER)))
        del self.vial["userData"][NBT_KEY]
        self.assertFalse(self.api.has_soul(self.vial))
        self.old["userData"][SOUL_KEY] = old_tag("[]")
        self.assertFalse(self.api.has_soul(self.old))

    def test_binder_only_accepts_registered_templates_and_intact_capture_data(self):
        for stack in (self.vial, item(VIAL, 43), item("enderio:soul_vial_pig")):
            self.assertTrue(self.book.accepts(0, stack))
            self.assertEqual(self.api.get_vial_soul(stack), self.api.get_bound_soul(stack))
        for stack in (item(VIAL, CAPTURED), item(VIAL), item(VIAL, 999), item("enderio:soul_vial_unknown"), self.old):
            self.assertFalse(self.book.accepts(0, stack))
            self.assertIsNone(self.api.get_vial_soul(stack))
        self.assertEqual(Soul.of_type("minecraft:pig", name="猪".encode()).name, "猪")

    def test_vial_headers_cannot_be_mixed_with_empty_or_template_data_values(self):
        for stack in (None, dict(self.vial,newAuxValue=0), dict(self.vial,newAuxValue=43),
                      item(VIAL, 68, userData=42), item(VIAL, []), item("enderio:soul_vial_pig", 1),
                      dict(self.vial, newItemName="enderio:soul_vial_pig", newAuxValue=0)):
            self.assertIsNone(self.api.get_bound_soul(stack))
            self.assertFalse(self.api.is_empty_vial(stack))
            self.assertFalse(self.book.accepts(0, stack))
        self.assertEqual(self.api.get_vial_soul({"itemName":VIAL, "auxValue":43}).entity_type, "minecraft:pig")

    def test_python2_nbt_reader_receives_bytes_even_inside_nested_entity_lists(self):
        record = {"identifier": old_tag("minecraft:pig"), "CustomName": old_tag("小猪"),
                  "Attributes": {"__type__": 9, "__value__": [{"生命": {"__type__": 5, "__value__": 12.5}}]},
                  "OwnerNew": {"__type__": 4, "__value__": 876543210123456789}}
        decoded = json.loads(json.dumps(record))
        native = _encode_nbt_strings(decoded)
        self.assertEqual(native[b"identifier"], {b"__type__": 8, b"__value__": b"minecraft:pig"})
        self.assertEqual(native[b"CustomName"][b"__value__"], "小猪".encode("utf8"))
        self.assertEqual(native[b"Attributes"][b"__value__"][0]["生命".encode("utf8")],
                         {b"__type__": 5, b"__value__": 12.5})
        self.assertEqual(native[b"OwnerNew"][b"__value__"], 876543210123456789)
        self.assertEqual(decoded, record)

    def test_snapshot_cleanup_and_comparison_leave_original_untouched(self):
        data = {"__type__": 10, "__value__": dict(self.record, UniqueID=43, Pos=[1, 2, 3])}
        soul = Soul.of(data)
        self.assertIn("UniqueID", data["__value__"])
        self.assertEqual(data["__value__"]["Pos"], [1, 2, 3])
        self.assertEqual(soul.entity_tag["__value__"], dict(self.record, Pos=[0., 0., 0.]))
        self.assertTrue(soul.same_entity_and_tag(Soul.of(self.record)))
        self.assertTrue(soul.same_entity_and_tag(Soul.of(dict(self.record, Passengers=[1], HivePos=[1]))))
        self.assertFalse(soul.same_entity_and_tag(Soul.of(dict(self.record, Health=1))))
        self.assertFalse(soul.same_entity(Soul.of_type("minecraft:zombie")))

    def test_every_vial_species_retains_native_payload_and_uses_current_pose(self):
        for template in self.api.templates.values():
            with self.subTest(species=template.native_type):
                record = {"identifier":old_tag(template.native_type), "UniqueID":999, "LeasherID":-1,
                          "Air":{"__type__":2, "__value__":300}, "Variant":2,
                          "Pos":[3., 16., 11.], "Rotation":[88., 60.], "Motion":[1., 1., 1.],
                          "OnGround": True, "FallDistance":21., "Persistent":1,
                          "OwnerNew":{"__type__":4, "__value__":-12345678901234}}
                source = deepcopy(record)
                soul = Soul.of(record)
                saved = soul.entity_tag
                first = soul.spawn_tag((-3.5, 77., 8.5), (35., -124.))
                second = soul.spawn_tag((13.5, 4., -20.5), (0., 56.))
                self.assertEqual(record, source)
                self.assertEqual(soul.entity_tag, saved)
                self.assertEqual(first["Pos"], [-3.5, 77., 8.5])
                self.assertEqual(first["Rotation"], [-124., 35.])
                self.assertEqual(second["Pos"], [13.5, 4., -20.5])
                self.assertEqual(second["Rotation"], [56., 0.])
                self.assertEqual(second["Motion"], [0., 0., 0.])
                self.assertFalse(second["OnGround"])
                self.assertEqual(second["FallDistance"], 0.)
                self.assertNotIn("UniqueID", second)
                self.assertNotIn("LeasherID", second)
                for key in ("identifier", "OwnerNew", "Air", "Variant", "Persistent"):
                    self.assertEqual(second[key], record[key])

    def test_legacy_pose_repair_matches_existing_list_and_element_wrappers(self):
        for definitions, pos in (
                ([old_tag("+test")], [{"__type__":5, "__value__":n} for n in (1., 2., 3.)]),
                (["+test"], [1., 2., 3.]),
                ({"type":9, "value":[{"type":8,"value":"+test"}]},
                 {"type":9, "value":[{"type":5,"value":n} for n in (1., 2., 3.)]})):
            record = {"identifier":"minecraft:pig", "definitions": definitions}
            soul = Soul("minecraft:pig", "creature", "猪", (json.dumps(record),))
            self.assertEqual(soul.spawn_tag((1., 2., 3.), (90., 30.))["Pos"], pos)
            self.assertEqual(soul.entity_tag, record)

    def test_invalid_identifier_and_non_finite_or_mixed_vectors_are_rejected(self):
        for data in ({"identifier":{"__type__":1, "__value__":"minecraft:pig"}},
                     {"Pos":[0., float("inf"), 3.]},
                     {"Motion":[0., {"__type__":5, "__value__":0.}, 0.]},
                     {"Rotation": {"__type__":8,"__value__":[1., 2.]}}):
            with self.assertRaises(ValueError):
                Soul.of(dict(self.record, **data))

    def test_addon_mobs_and_capture_rules(self):
        rules = {"blacklist": ["other:beast"], "whitelist": []}
        self.assertFalse(can_capture("other:beast", (), rules))
        rules["whitelist"] = ["other:beast", "minecraft:player", "minecraft:ender_dragon"]
        self.assertTrue(can_capture("other:beast", ("boss",), rules))
        self.assertFalse(can_capture("minecraft:player", (), rules))
        self.assertFalse(can_capture("minecraft:ender_dragon", (), rules))
        soul = Soul.of({"identifier": "other:beast", "Variant": 4}, mob_category(["animal"]))
        result = self.api.bind_soul(item(SPAWNER), soul)
        saved = self.api.get_bound_soul(result)
        self.assertEqual((saved.native_type, saved.category), ("other:beast", "creature"))
        self.assertEqual(saved.entity_tag["Variant"], 4)
