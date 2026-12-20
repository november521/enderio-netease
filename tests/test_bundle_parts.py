import json
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from pack_paths import BEHAVIOR
from server_fixture import BlockEntityData, Container, Engine


POS = (8, 64, 8)
ITEM = "enderio:conduit_bundle"
BASIC = "enderio:energy_conduit"
ENHANCED = "enderio:enhanced_energy_conduit"
ENDER = "enderio:ender_energy_conduit"
STATE = "enderio:content"


class BundleInteractionTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.network = self.server.conduits
        self.data = BlockEntityData()
        self.engine.block_entities[0, POS] = self.data
        self.states = {STATE: 0}
        self.engine.GetBlockStates = lambda pos, dim: dict(self.states)
        self.engine.SetBlockStates = Mock(side_effect=self.write_state)
        self.engine.GetPlayerAbilities = lambda: {"build": True, "mine": True}
        self.engine.GetPlayerGameType = Mock(return_value=0)
        self.items = Mock()
        self.server.factory.CreateItem = lambda _: self.items
        self.items.GetSelectSlotId.return_value = 2
        self.items.SetInvItemNum.return_value = True
        self.items.SpawnItemToPlayerInv.return_value = True
        api = self.server.factory
        self.enterContext(patch.object(api, "GetMinecraftEnum", return_value=SimpleNamespace(
            ItemPosType=SimpleNamespace(INVENTORY=0)), create=True))
        self.enterContext(patch.object(api, "GetDirFromRot", return_value=(0, 0, 1), create=True))
        self.server.factory.CreateRot = lambda _: SimpleNamespace(GetRot=lambda: (0, 0))
        self.server.CreateEngineItemEntity = Mock(return_value="drop")

    def write_state(self, pos, states, dim):
        self.states.update(states)
        return True

    def place(self, host):
        self.host = host
        self.engine.containers[0, POS] = Container(POS, 0, host)
        self.network.on_bundle_placed(dict(blockName=host, dimension=0, posX=8, posY=64, posZ=8))

    def use(self, item):
        offered = {"newItemName": item, "count": 7}
        self.items.GetPlayerItem.return_value = offered
        event = dict(dimensionId=0, entityId="p", x=8, y=64, z=8, blockName=self.host, itemDict=offered)
        self.server.events["ServerItemUseOnEvent"](event)
        return event.get("ret", False)

    def test_block_use_before_initialization_and_subsequent_placement_event(self):
        self.place(ITEM)
        self.data.clear()
        held = {"newItemName": BASIC, "count": 2}
        self.items.GetPlayerItem.return_value = held
        event = dict(playerId="p", dimensionId=0, blockName=ITEM, itemDict=held, x=8, y=64, z=8)
        self.server.events["ServerBlockUseEvent"](event)
        self.assertTrue(event["cancel"])
        placing = dict(entityId="p", dimensionId=0, fullName=BASIC, x=9, y=64, z=8, face=5)
        self.server.events["ServerEntityTryPlaceBlockEvent"](placing)
        self.assertTrue(placing["cancel"])
        self.assertEqual(self.network.energy_tier(0, POS), 1)
        self.items.SetInvItemNum.assert_called_once_with(2, 1)

    def test_use_adjacent_support_face_finds_existing_bundle_in_destination(self):
        self.place(BASIC)
        held = {"newItemName": ITEM, "count": 2}
        self.items.GetPlayerItem.return_value = held
        event = dict(entityId="p", dimensionId=0, itemDict=held, blockName="minecraft:stone",
                     x=8, y=63, z=8, face=1)
        self.server.events["ServerItemUseOnEvent"](event)
        self.assertTrue(event["ret"])
        self.assertEqual(self.states[STATE], 5)
        self.items.SetInvItemNum.assert_called_once_with(2, 1)

    def test_native_place_only_merges_item_into_energy_but_allows_next_segment(self):
        self.place(ENHANCED)
        self.items.GetPlayerItem.return_value = {"newItemName": ITEM, "count": 1}
        event = dict(entityId="p", dimensionId=0, fullName=ITEM, x=8, y=65, z=8, face=1)
        self.server.events["ServerEntityTryPlaceBlockEvent"](event)
        self.assertTrue(event.pop("cancel"))
        self.assertEqual(self.states[STATE], 6)
        self.server.Update()
        self.server.events["ServerEntityTryPlaceBlockEvent"](event)
        self.assertFalse(event.get("cancel"))
        self.items.SetInvItemNum.assert_called_once()

    def mine(self, height):
        self.engine.GetPos = lambda: (8.5, 64 + height, 6.0)
        event = dict(playerId="p", dimensionId=0, fullName=self.host, x=8, y=64, z=8)
        self.server.events["ServerPlayerTryDestroyBlockEvent"](event)
        return event.get("cancel", False)

    def assert_natural_drop(self, expected):
        block = self.host.split(":")[1]
        definition = json.loads((BEHAVIOR / "netease_blocks" / (block + ".json")).read_text())["minecraft:block"]
        loot = definition["components"]["minecraft:loot"]
        state = "query.block_state('enderio:content') == %d" % self.states[STATE]
        for variant in definition["permutations"]:
            if variant["condition"] == state:
                loot = variant["components"]["minecraft:loot"]
        drops = json.loads((BEHAVIOR / loot).read_text())["pools"]
        self.assertEqual([pool["entries"][0]["name"] for pool in drops], expected)

    def test_upgrade_mixed_energy_keeps_direction_filters_and_refunds_old_tier_once(self):
        self.place(ITEM)
        legacy = {"version": 1, "parts": {"enderio:item": {"sides": {"west": {"insert_channel": "red"}}}}}
        self.data[ITEM] = legacy
        self.assertTrue(self.use(BASIC))
        self.network.set_energy_port_field(0, POS, 3, "priority", 10)
        self.assertTrue(self.use(ENDER))
        self.assertEqual(self.network.read_energy_sides(0, POS), {"south": {"priority": 10}})
        self.assertEqual(self.network.read_item_sides(0, POS)["west"],
                         {"insert_channel": "red", "extract_redstone_control": "always_active"})
        self.assertEqual(self.network.energy_tier(0, POS), 3)
        self.assertEqual(self.items.SetInvItemNum.call_count, 2)
        self.items.SpawnItemToPlayerInv.assert_called_once_with({"newItemName": BASIC, "newAuxValue": 0, "count": 1}, "p")
        self.assertFalse(self.use(ENHANCED))
        self.assertFalse(self.use(ENDER))
        self.assertEqual(self.items.SetInvItemNum.call_count, 2)
        self.assert_natural_drop([ITEM, ENDER])
        self.assertTrue(self.mine(0.3125))
        self.assertEqual(self.server.CreateEngineItemEntity.call_args.args[0]["newItemName"], ENDER)
        self.assertEqual(self.network.energy_tier(0, POS), 0)
        self.assert_natural_drop([ITEM])
        self.assertFalse(self.mine(0.5))

    def test_energy_first_break_original_energy_retains_item_and_correct_last_drop(self):
        self.place(ENHANCED)
        self.assertIsNone(self.network.read_item_sides(0, POS))
        self.assertTrue(self.use(ITEM))
        self.assertTrue(self.mine(0.3125))
        self.assertEqual(self.network.read_item_sides(0, POS), {})
        self.assert_natural_drop([ITEM])
        self.assertFalse(self.mine(0.5))
        self.server.CreateEngineItemEntity.assert_called_once()

    def test_structure_state_restores_both_parts_without_copied_entity_data(self):
        self.states[STATE] = 7
        self.place(BASIC)
        self.assertIsNotNone(self.network.read_item_sides(0, POS))
        self.assertEqual(self.network.energy_tier(0, POS), 3)
        self.assert_natural_drop([ITEM, ENDER])

    def test_break_item_drops_its_filter_and_preserves_energy(self):
        self.place(ITEM)
        self.assertTrue(self.use(BASIC))
        installed = {"newItemName": "enderio:basic_item_filter", "count": 1}
        self.network.set_item_port_field(0, POS, 2, "insert_filter", installed)
        self.assertTrue(self.mine(0.6875))
        self.assertIsNone(self.network.read_item_sides(0, POS))
        self.assertCountEqual([c.args[0]["newItemName"] for c in self.server.CreateEngineItemEntity.call_args_list],
                              [ITEM, installed["newItemName"]])
        self.assert_natural_drop([BASIC])

    def test_rejected_writes_do_not_install_or_charge_for_a_component(self):
        self.place(ITEM)
        self.items.SetInvItemNum.return_value = False
        self.assertTrue(self.use(BASIC))
        self.assertEqual(self.network.energy_tier(0, POS), 0)
        self.engine.SetBlockStates.assert_not_called()
        self.items.SetInvItemNum.return_value = True
        self.engine.SetBlockStates.side_effect = lambda *_: False
        self.assertTrue(self.use(BASIC))
        self.items.SpawnItemToPlayerInv.assert_called_once()
        self.assertEqual(self.network.energy_tier(0, POS), 0)

    def test_creative_edits_never_consume_or_duplicate_conduits(self):
        self.place(ITEM)
        self.engine.GetPlayerGameType.return_value = 1
        self.assertTrue(self.use(BASIC))
        self.assertTrue(self.mine(0.3125))
        self.items.SetInvItemNum.assert_not_called()
        self.server.CreateEngineItemEntity.assert_not_called()
