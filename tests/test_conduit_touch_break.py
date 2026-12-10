import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from client_fixture import load_client_module, make_client_screen
from pack_paths import BEHAVIOR
from server_fixture import BlockEntityData, Container, Engine

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.bundle import BUNDLE_BLOCK_ID, BUNDLE_DATA_KEY, ENERGY_PARTS, ITEM_PART
    from EnderIOScripts.conduits.mining import HINT_TICKS, MINING_EVENT


POS = (8, 64, 8)


class TouchMiningTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.engine.containers[0, POS] = Container(POS, 0, BUNDLE_BLOCK_ID)
        self.engine.block_entities[0, POS] = BlockEntityData({BUNDLE_DATA_KEY: {
            "version": 2, "parts": {ITEM_PART: {"sides": {}}, ENERGY_PARTS[0]: {"sides": {}}}}})
        self.engine.GetBlockStates = lambda pos, dim: {"enderio:content": 5}
        self.engine.SetBlockStates = lambda *args: True
        self.engine.GetPlayerAbilities = lambda: {"mine": True}
        self.engine.GetPlayerGameType = lambda player: 0
        self.server.CreateEngineItemEntity = Mock()
        self.server.conduits.initialize_bundle(0, POS)
        self.network = self.server.conduits
        self.touch = dict(__id__="test_player", dimension=0, position=list(POS), block=BUNDLE_BLOCK_ID, tier=1,
                          entry=[0.5, 0.6875, 0.0], direction=[0, 0, 1])

    def test_actual_touch_ray_selects_upper_item_instead_of_lower_reticle_on_native_break(self):
        _, client, api = make_client_screen(platform=1)
        api.GetTouchPos = Mock(return_value=(212, 96))
        display_module = load_client_module("EnderIOScripts.conduits.client.display", api)
        self.enterContext(patch.object(display_module, "clientApi", api))
        client.ready, client.panel = True, None
        display = display_module.PortDisplay.__new__(display_module.PortDisplay)
        display.client = client
        display.chunks = {(0, 0, 0): {POS: (0, 0, 0, 0, 0, 0, 1, True)}}
        display.game = SimpleNamespace(GetCurrentDimension=lambda: 0)
        display.camera = SimpleNamespace(GetWorldRayFromScreenPoint=Mock(return_value={
            "origin": (8.5, 64.6875, 6), "direction": (0, 0, 1)}))
        start = dict(blockName=BUNDLE_BLOCK_ID, playerId="test_player", pos=POS)
        finish = dict(blockName=BUNDLE_BLOCK_ID, playerId="test_player", x=8, y=64, z=8)
        for event in (start, finish):
            display.on_touch_mine(event)
            name, hint = client.sent[-1]
            self.assertEqual(name, MINING_EVENT)
            self.server.events[name](dict(hint, __id__="test_player"))
        self.assertEqual(len(client.sent), 2)
        self.assertIn(ITEM_PART, self.network.read_bundle(0, POS)["parts"])
        self.server.CreateEngineItemEntity.assert_not_called()
        # The touch ray is valid even though the camera points elsewhere.
        self.server.factory.CreateRot = Mock(side_effect=AssertionError("reticle used"))
        event = dict(fullName=BUNDLE_BLOCK_ID, dimensionId=0, x=8, y=64, z=8, playerId="test_player")
        self.server.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertTrue(event["cancel"])
        self.assertEqual(set(self.network.read_bundle(0, POS)["parts"]), {ENERGY_PARTS[0]})
        self.assertNotIn("test_player", self.network.parts.mining.entries)

    def test_malformed_foreign_stale_and_consumed_hints_are_not_reused(self):
        hints = self.network.parts.mining
        for invalid in (dict(tier=2), dict(dimension=1), dict(position=(10000, 64, 8)), dict(direction=[0, 0, 0]),
                        dict(entry=[float("nan"), 1, 0]), dict(block=[])):
            hints.on_hint(dict(self.touch, **invalid))
            self.assertFalse(hints.entries)
        hints.on_hint(self.touch)
        bundle = self.network.read_bundle(0, POS)
        self.assertIsNone(hints.take("other", 0, POS, BUNDLE_BLOCK_ID, bundle))
        self.assertIsNone(hints.take("test_player", 1, POS, BUNDLE_BLOCK_ID, bundle))
        self.assertFalse(hints.entries)
        hints.on_hint(self.touch)
        for _ in range(HINT_TICKS + 1):
            hints.update()
        self.assertIsNone(hints.take("test_player", 0, POS, BUNDLE_BLOCK_ID, bundle))
        hints.on_hint(self.touch)
        self.server.events["DelServerPlayerEvent"]({"id": "test_player"})
        self.assertFalse(hints.entries)

    def test_hint_cannot_authorize_break_or_survive_a_changed_bundle_tier(self):
        hints = self.network.parts.mining
        hints.on_hint(self.touch)
        event = dict(fullName=BUNDLE_BLOCK_ID, dimensionId=0, x=8, y=64, z=8, playerId="test_player")
        self.server.events["ServerPlayerTryDestroyBlockEvent"](dict(event, cancel=True))
        self.engine.GetPlayerAbilities = lambda: {"mine": False}
        self.server.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.server.CreateEngineItemEntity.assert_not_called()
        bundle = self.network.read_bundle(0, POS)
        self.assertEqual(set(bundle["parts"]), {ITEM_PART, ENERGY_PARTS[0]})
        upgraded = {"parts": {ITEM_PART: {"sides": {}}, ENERGY_PARTS[1]: {"sides": {}}}}
        self.assertIsNone(hints.take("test_player", 0, POS, BUNDLE_BLOCK_ID, upgraded))
