import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR
from server_fixture import BlockEntityData, Engine

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.block_faces import FACES, adjacent
    from EnderIOScripts.conduits.bundle import (
        BUNDLE_BLOCK_ID, BUNDLE_DATA_KEY, COMPOSITIONS, CONTENT_PAGE, CONTENT_STATE, ITEM_PART, PART_ITEMS,
        REDSTONE_COMPOSITIONS, REDSTONE_PART, content_state, new_bundle,
    )
    from EnderIOScripts.conduits.redstone import RedstoneNetwork, redstone_config, redstone_config_change
    from EnderIOScripts.conduits.redstone_output import OUTPUT_HOST, PROFILES, output_profile, output_state


class RedstoneRoutingTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.network = SimpleNamespace(pending_ports=set(), server=SimpleNamespace(
            redstone=self.engine, machines={}, factory=SimpleNamespace(CreateBlockState=lambda _: self.engine),
            level_id="test", block_at=lambda d, p: OUTPUT_HOST))
        self.wire = RedstoneNetwork(self.network)
        self.wire.write_output = Mock(return_value=True)

    def node(self, x, ports=None, sides=None, dim=0):
        location = (dim, (x, 70, 0))
        bundle = { "parts": {REDSTONE_PART: {"sides": sides or {}}}}
        self.wire.refresh(location, bundle, [(ports or {}).get(face, "minecraft:air") for face in FACES])
        return location

    def test_maximum_analog_channel_splits_and_unloads(self):
        a = self.node(0, {"north": "minecraft:lever", "south": "minecraft:redstone_wire"})
        bridge = self.node(1, {"up": "minecraft:lever"}, {"up": {"extract_channel": "blue"}})
        b = self.node(2, {"east": "minecraft:lit_redstone_lamp", "up": "minecraft:piston"},
                      {"east": {"insert": True, "insert_channel": "red", "strong_output": True},
                       "up": {"insert": True, "insert_channel": "blue"}})
        other = self.node(1, dim=1)
        self.engine.redstone_strength[0, adjacent(a[1], 2)] = 5
        self.engine.redstone_strength[0, adjacent(a[1], 3)] = 12
        self.engine.redstone_strength[0, adjacent(bridge[1], 1)] = 9
        # Powered consumers don't re-inject their state as sources.
        self.engine.redstone_strength[0, adjacent(b[1], 5)] = 15
        self.wire.tick()
        self.assertEqual((12, 9), tuple(self.wire.signal(*b, color=c) for c in ("red", "blue")))
        self.assertEqual(9, self.wire.output_to(0, adjacent(b[1], 1)))
        self.assertFalse(self.wire.active(*other))
        self.assertFalse(self.wire.has_external_signal(*b))
        self.wire.forget(bridge)
        self.wire.tick()
        self.assertFalse(self.wire.active(*b))
        self.assertEqual(0, self.wire.output_to(0, adjacent(b[1], 5)))

    def test_source_faces_defaults_and_feedback(self):
        a = self.node(0, {"east": "minecraft:redstone_wire", "south": "minecraft:stone",
                          "north": "minecraft:powered_repeater", "up": "minecraft:lever"},
                      {"east": {"insert": True, "insert_channel": "red"}})
        self.assertEqual((1 << 5) | (1 << 2) | (1 << 1), self.wire.endpoints[a])
        self.engine.GetBlockStates = lambda p, d: {"minecraft:cardinal_direction": "east"}
        self.engine.redstone_strength[0, adjacent(a[1], 2)] = 15
        self.engine.redstone_strength[0, adjacent(a[1], 1)] = 8
        self.wire.tick()
        self.assertEqual(8, self.wire.signal(*a, color="red"))
        self.engine.redstone_strength[0, adjacent(a[1], 1)] = 0
        self.engine.redstone_strength[0, adjacent(a[1], 5)] = 8
        self.wire.tick()
        self.assertEqual(0, self.wire.signal(*a, color="red"))
        self.assertEqual("red", redstone_config({})["extract_channel"])
        self.assertEqual("green", redstone_config({})["insert_channel"])
        self.assertIsNone(redstone_config_change({}, "strong_output", 1))
        self.assertIsNone(redstone_config_change({}, "extract_channel", "invalid"))

    def test_native_output_profiles_and_budget(self):
        for mask in range(1, 64):
            ports = {face: (15, False) for face in range(6) if mask & (1 << face)}
            self.assertEqual((15, mask, None), PROFILES[output_profile(ports)])
        for level in range(1, 16):
            self.assertEqual((level, 34, None), PROFILES[output_profile({1: (level, False), 5: (level, False)})])
            self.assertEqual((level, 32, 5), PROFILES[output_profile({5: (level, True)})])
        self.assertEqual((15, 33, 0), PROFILES[output_profile({0: (15, True), 5: (15, False)})])
        level, mask, _ = PROFILES[output_profile({1: (5, False), 5: (10, False)})]
        self.assertIn((level, mask), ((5, 2), (10, 32)))
        block = json.loads((BEHAVIOR / "netease_blocks/redstone_conduit.json").read_bytes())["minecraft:block"]
        native_states = block["description"]["states"]
        count = 1
        for values in native_states.values():
            count *= len(values)
        self.assertEqual(30720, count)
        producer = [p for p in block["permutations"] if "minecraft:redstone_producer" in p["components"]]
        self.assertEqual(len(PROFILES) - 1, len(producer))
        for code, perm in enumerate(producer, 1):
            for field, value in output_state(code).items():
                self.assertIn("query.block_state('{}') == {}".format(field, value), perm["condition"])

    def test_vanilla_state_sources_work_without_sdk_strength(self):
        # State names verified against NetEase 3.10's lever_power, dust_propagation and observer_clock palettes.
        a = self.node(0, {"west": "minecraft:redstone_block", "east": "minecraft:lit_redstone_lamp",
                          "up": "minecraft:lever", "north": "minecraft:redstone_wire", "south": "minecraft:observer"},
                      {"up": {"extract_channel": "green"}, "north": {"extract_channel": "blue"},
                       "south": {"extract_channel": "white"}, "east": {"extract_channel": "black"}})
        states = {adjacent(a[1], 1): {"open_bit": 1}, adjacent(a[1], 2): {"redstone_signal": 6},
                  adjacent(a[1], 3): {"facing_direction": 3, "powered_bit": 1}}
        self.engine.GetBlockStates = lambda p, d: states.get(p, {})
        self.engine.GetStrength = lambda p, d: 0
        self.wire.tick()
        self.assertEqual([15, 15, 6, 15, 0], [self.wire.signal(*a, color=c)
                                               for c in ("red", "green", "blue", "white", "black")])
        states[adjacent(a[1], 1)]["open_bit"] = 0
        states[adjacent(a[1], 3)]["facing_direction"] = 2
        self.wire.tick()
        self.assertEqual([0, 0], [self.wire.signal(*a, color=c) for c in ("green", "white")])


class RedstoneHostTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.conduits = self.server.conduits
        self.pos = (0, 75, 0)
        self.host = BUNDLE_BLOCK_ID
        self.states = {CONTENT_STATE: 0, CONTENT_PAGE: 0}
        self.data = BlockEntityData()
        self.fail_next = False
        self.server.block_at = lambda d, p: self.host if p == self.pos else "minecraft:air"
        self.engine.GetBlockEntityData = lambda d, p: self.data
        self.engine.GetBlockStates = lambda p, d: dict(self.states)
        self.engine.SetBlockStates = self.set_states
        self.engine.SetBlockNew = self.set_host

    def set_host(self, pos, block, flags, dim):
        self.host = block["name"]
        self.states = {CONTENT_STATE: 0, CONTENT_PAGE: 0}
        self.data = BlockEntityData()
        return True

    def set_states(self, pos, states, dim):
        self.states.update(states)
        self.data = BlockEntityData()
        if self.fail_next:
            self.fail_next = False
            return False
        return True

    def test_switch_host_restore_structure_and_remove_redstone(self):
        bundle = self.data[BUNDLE_DATA_KEY] = {"version": 2, "parts": {
            REDSTONE_PART: {"sides": {"west": {"strong_output": True}}},
            ITEM_PART: {"sides": {"east": {"priority": 2}}}}}
        self.fail_next = True
        self.assertFalse(self.conduits.redstone.write_output((0, self.pos), 2))
        self.assertEqual(BUNDLE_BLOCK_ID, self.host)
        self.assertEqual(bundle, self.data[BUNDLE_DATA_KEY])
        self.assertTrue(self.conduits.redstone.write_output((0, self.pos), 2))
        self.assertEqual(OUTPUT_HOST, self.host)
        self.assertEqual(bundle, self.data[BUNDLE_DATA_KEY])
        self.data.clear()
        self.assertEqual(set(bundle["parts"]), set(self.conduits.get_or_create_bundle(0, self.pos)["parts"]))
        remaining = new_bundle()
        self.assertTrue(self.conduits.parts.commit(0, self.pos, OUTPUT_HOST, remaining))
        self.assertEqual(BUNDLE_BLOCK_ID, self.host)
        self.assertEqual(remaining, self.data[BUNDLE_DATA_KEY])
        self.assertEqual(set(self.states), {CONTENT_STATE, CONTENT_PAGE})

    def test_host_composition_codes_and_loot(self):
        self.assertEqual(len(REDSTONE_COMPOSITIONS), 64)
        data = json.loads((BEHAVIOR / "netease_blocks/redstone_conduit.json").read_bytes())["minecraft:block"]
        loot = [p for p in data["permutations"] if "minecraft:loot" in p["components"]]
        for code, parts in enumerate(REDSTONE_COMPOSITIONS):
            bundle = new_bundle(OUTPUT_HOST, code)
            self.assertEqual(set(parts), set(bundle["parts"]))
            self.assertEqual(code, content_state(bundle, OUTPUT_HOST))
            if code:
                table = BEHAVIOR / loot[code - 1]["components"]["minecraft:loot"]
                pools = json.loads(table.read_bytes())["pools"]
                self.assertEqual({PART_ITEMS[p] for p in parts}, {p["entries"][0]["name"] for p in pools})
        for code in range(1, 8):
            self.assertEqual(set(COMPOSITIONS[code]), set(new_bundle(BUNDLE_BLOCK_ID, code)["parts"]))
