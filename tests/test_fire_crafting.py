from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "behavior_pack_enderio"))
from EnderIOScripts import fire_crafting as fire


class FireCraftingTests(unittest.TestCase):
    def setUp(self):
        self.base = (0, -60, 0)
        self.pos = (0, -59, 0)
        self.world = {self.base: "minecraft:deepslate", self.pos: fire.FIRE}
        self.server = Mock()
        self.server.block_at.side_effect = lambda dim, pos: self.world.get(pos)
        self.server.blocks.SetBlockNew.side_effect = (
            lambda pos, data, handling, dim: self.world.update({pos: data["name"]}))
        self.server.game.GetGameRulesInfoServer.return_value = {}
        self.tracker = fire.FireCrafting(self.server)
        self.event = dict(x=0, y=-60, z=0, face=1, dimensionId=0,
                          itemDict={"newItemName": "minecraft:flint_and_steel"})

    def finish(self, age, roll):
        self.tracker.on_item_used(self.event)
        self.tracker.frame = age - 1
        self.world[self.pos] = fire.AIR
        with patch.object(fire.random, "random", return_value=roll):
            self.tracker.update()
            self.tracker.update()

    def test_deepslate_success_only_once(self):
        self.finish(fire.MIN_AGE_FRAMES + 1, 0.399)
        stack, dim, pos = self.server.CreateEngineItemEntity.call_args.args
        self.assertEqual((stack["newItemName"], stack["count"], dim),
                         ("enderio:grains_of_infinity", 1, 0))
        self.server.CreateEngineItemEntity.assert_called_once()
        self.server.blocks.SetBlockNew.assert_called_once_with(self.base, {"name": "minecraft:cobblestone", "aux": 0}, 0, 0)
        self.assertEqual(self.world[self.base], "minecraft:cobblestone")

    def test_deepslate_failed_roll_preserves_base(self):
        self.finish(500, 0.4)
        self.server.CreateEngineItemEntity.assert_not_called()
        self.assertEqual(self.world[self.base], "minecraft:deepslate")

    def test_age_boundary(self):
        self.finish(fire.MIN_AGE_FRAMES, 0)
        self.server.CreateEngineItemEntity.assert_not_called()

    def test_failed_spawn_keeps_deepslate(self):
        self.server.CreateEngineItemEntity.return_value = "-1"
        self.finish(500, 0)
        self.server.blocks.SetBlockNew.assert_not_called()
        self.assertEqual(self.world[self.base], "minecraft:deepslate")

    def test_water_replacing_fire_skips_drop(self):
        self.tracker.on_item_used(self.event)
        self.tracker.frame = 500
        self.world[self.pos] = "minecraft:water"
        self.tracker.update()
        self.assertFalse(self.tracker.fires)
        self.server.CreateEngineItemEntity.assert_not_called()

    def test_bedrock_quantity(self):
        self.world[self.base] = "minecraft:bedrock"
        with patch.object(fire.random, "randint", return_value=3) as quantity:
            self.finish(500, 0.799)
        quantity.assert_called_once_with(1, 3)
        self.assertEqual(self.server.CreateEngineItemEntity.call_args.args[0]["count"], 3)
        self.assertEqual(self.world[self.base], "minecraft:bedrock")

    def test_dimension_and_chunk_discard(self):
        self.tracker.on_item_used(dict(self.event, dimensionId=1))
        self.assertFalse(self.tracker.fires)
        self.tracker.on_item_used(self.event)
        self.assertIn(self.pos, self.tracker.fires)
        self.tracker.on_chunk_unloaded(dict(dimension=0, chunkPosX=0, chunkPosZ=0))
        self.assertFalse(self.tracker.fires)

    def test_disabled_fire_tick_extinguishes_before_drop(self):
        self.server.game.GetGameRulesInfoServer.return_value = {"option_info": {"fire_spreads": False}}
        self.tracker.on_item_used(self.event)
        self.tracker.frame = 419
        self.tracker.update()
        self.assertEqual(self.world[self.pos], fire.AIR)
        self.server.CreateEngineItemEntity.assert_not_called()
        with patch.object(fire.random, "random", return_value=0):
            self.tracker.update()
        self.server.CreateEngineItemEntity.assert_called_once()
