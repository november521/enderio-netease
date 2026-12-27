"""Exercise the actual server event handlers and IML 0.3.0 storage/transport."""
import importlib
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, RESOURCES
from server_fixture import BlockEntityData
from test_capacitor_bank import BANK, WRENCH, EAST, WEST, TOP, BOTTOM, AT, CAP
from test_modern_power import MachineWorld, POS, PANEL, stack


ADV = "enderio:advanced_capacitor_bank"
VIB = "enderio:vibrant_capacitor_bank"
CAPACITY = {BANK: 500000, ADV: 2000000, VIB: 4000000}


def at(pos, name, **fields):
    event = dict(AT, fullName=name, blockName=name, x=pos[0], y=pos[1], z=pos[2])
    event.update(fields)
    return event


def row(pos, name, dim=0):
    return dict(dimension=dim, blockName=name, posX=pos[0], posY=pos[1], posZ=pos[2])


class BankNetworkTests(MachineWorld, unittest.TestCase):
    def port(self, pos=POS, face="up", dim=0):
        return self.iml.get_block_energy(dim, pos, face)

    def group(self, pos=POS):
        return self.server.banks.at[0, pos]

    def balance(self, pos=POS):
        port = self.port(pos)
        return port.get_energy_stored(), port.get_max_energy_stored()

    def place_stack(self, pos, item):
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *_: item)
        event = at(pos, item["newItemName"])
        self.events["ServerEntityTryPlaceBlockEvent"](event)
        self.assertFalse(event.get("cancel"))
        return self.place(event["fullName"], pos)

    def remove(self, pos, mine=True, reverse=False):
        name = self.blocks[pos]
        event = at(pos, name, dimension=0)
        self.server.CreateEngineItemEntity.reset_mock()
        if mine:
            self.events["ServerPlayerTryDestroyBlockEvent"](event)
            self.assertFalse(event.get("cancel"))
        self.blocks.pop(pos)
        self.world.block_entities.pop((0, pos))
        if mine and reverse:
            self.events["DestroyBlockEvent"](event)
        self.events["BlockRemoveServerEvent"](event)
        if mine:
            self.events["DestroyBlockEvent"](event)
            self.events["DestroyBlockEvent"](event)
        if self.server.CreateEngineItemEntity.called:
            self.server.CreateEngineItemEntity.assert_called_once()
            return self.server.CreateEngineItemEntity.call_args.args[0]

    def restart(self):
        # Round-trip through JSON so the registry cannot keep Python object identities.
        self.world.world_data = json.loads(json.dumps(self.world.world_data))
        self.world.block_entities = deepcopy(self.world.block_entities)
        self.server.banks = type(self.server.banks)(self.server)
        for block in CAPACITY:
            self.server.machines[block].networks = self.server.banks

    def open(self, player, pos=POS):
        self.events["ServerBlockUseEvent"](at(pos, self.blocks[pos], playerId=player))
        self.action(player, "ready")

    def action(self, player, option, **fields):
        session = self.server.machine_menus.sessions[player]
        self.events["MachineMenuAction"](dict(fields, __id__=player, session=session.serial, option=option))

    def snapshot(self, player):
        return next(m for p, event, m in reversed(self.server.messages) if p == player and event == "MachineMenuState")

    def test_mixed_network_full_bridge_mining_and_rejoin_in_both_event_orders(self):
        self.place(BANK, WEST, faces={"east": "disable"})
        self.place(VIB, EAST)
        old = self.port(WEST)
        self.place(ADV, POS, faces={"down": "pull"})
        self.assertEqual(old.receive_energy(1), 0)
        self.assertIsNone(self.port(WEST, "east"))
        self.assertEqual(self.port(EAST).receive_energy(7000000), 6500000)
        for reverse in (True, False):
            for pos in (POS, WEST, EAST):
                self.assertEqual(self.balance(pos), (6500000, 6500000))
            stale = self.port()
            drop = self.remove(POS, reverse=reverse)
            self.assertEqual(drop["customTips"], "%name%\n§72,000,000 / 2,000,000 FE")
            self.assertEqual(stale.extract_energy(30), 0)
            self.assertEqual(self.balance(WEST), (500000, 500000))
            self.assertEqual(self.balance(EAST), (4000000, 4000000))
            data = self.place_stack(POS, drop)
            self.assertEqual(data[ADV]["faces"], {"down": "pull"})
            self.assertNotIn("energy", data[ADV])
        self.assertEqual(self.balance(), (6500000, 6500000))

    def test_loaded_legacy_cells_migrate_once_and_preserve_remainder_across_restart(self):
        for p in (EAST, WEST):
            self.place(BANK, p, energy=500000)
        self.place_stack(POS, stack(BANK))
        self.assertEqual(self.balance(), (1000000, 1500000))
        self.assertEqual(self.world.block_entities[0, POS][BANK]["display"], {})
        for p in (POS, WEST, EAST):
            self.assertNotIn("energy", self.world.block_entities[0, p][BANK])
        self.world.block_entities[0, WEST][BANK] = dict(energy=500000)  # stale pre-migration BE
        for _ in range(2):
            self.restart()
            for p in (EAST, WEST, POS):
                self.assertEqual(self.balance(p), (1000000, 1500000))
        hand = self.remove(POS)
        self.assertIn("333,333 / 500,000 FE", hand["customTips"])
        self.assertEqual([self.balance(p)[0] for p in (WEST, EAST)], [333333, 333334])
        self.restart()
        self.place_stack(POS, hand)
        self.assertEqual(self.balance(), (1000000, 1500000))
        self.assertFalse(self.remove(POS, mine=False))
        self.assertEqual([self.balance(p)[0] for p in (WEST, EAST)], [500000, 500000])

    def test_partial_split_is_capacity_weighted_without_filling_unrelated_diagonal(self):
        for p, b in ((WEST, BANK), (POS, ADV), (EAST, VIB), ((8, 65, 9), ADV)):
            self.place(b, p)
        self.assertEqual(self.port().receive_energy(900001), 900001)
        self.assertEqual(self.balance((8, 65, 9)), (0, 2000000))
        self.assertIn("300,000 / 2,000,000", self.remove(POS)["customTips"])
        self.assertEqual(self.balance(WEST), (66666, 500000))
        self.assertEqual(self.balance(EAST), (533335, 4000000))

    def test_unrelated_destroy_callbacks_do_not_consume_the_reserved_drop(self):
        self.place(BANK, POS, energy=99998)
        self.place(BANK, EAST)
        event = at(POS, BANK, dimension=0)
        self.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertFalse(event["spawnResources"])
        self.blocks.pop(POS)
        self.world.block_entities.pop((0, POS))
        self.events["BlockRemoveServerEvent"](event)
        self.events["DestroyBlockEvent"](dict(event, playerId="other"))
        self.events["DestroyBlockEvent"](dict(event, fullName=ADV))
        self.server.CreateEngineItemEntity.assert_not_called()
        self.events["DestroyBlockEvent"](event)
        self.events["DestroyBlockEvent"](event)
        self.server.CreateEngineItemEntity.assert_called_once()
        hand = self.server.CreateEngineItemEntity.call_args.args[0]
        self.assertEqual(self.server.get_item_energy(hand).get_energy_stored(), 49999)
        self.assertEqual(self.balance(EAST), (49999, 500000))

    def test_reservation_blocks_stale_transfers_until_late_cancel_and_closes_on_wrench(self):
        self.place(ADV, POS, energy=1234567)
        self.place(BANK, EAST)
        port = self.port(EAST)
        self.events["ServerPlayerTryDestroyBlockEvent"](at(POS, ADV))
        self.assertEqual(port.extract_energy(1234567), 0)
        self.assertEqual(port.receive_energy(50000), 0)
        other = at(EAST, BANK)
        self.events["ServerPlayerTryDestroyBlockEvent"](other)
        self.assertTrue(other["cancel"])
        self.tick()
        self.assertEqual(self.balance(), (1234567, 2500000))
        self.server.CreateEngineItemEntity.assert_not_called()
        self.world.player_sneaking = True
        self.world.GetPlayerAbilities = lambda: {"opencontainers": True, "mine": True}
        def break_block(*args):
            del self.blocks[POS]
            self.events["BlockRemoveServerEvent"](at(POS, ADV, dimension=0))
            return True
        self.world.SetBlockNew = break_block
        items = self.server.machines[ADV].items
        items.SpawnItemToPlayerInv = Mock(return_value=True)
        self.events["ServerItemUseOnEvent"](at(POS, ADV, itemDict=stack(WRENCH)))
        hand = items.SpawnItemToPlayerInv.call_args.args[0]
        self.assertIn("734,567 / 2,000,000", hand["customTips"])
        self.assertEqual(self.balance(EAST), (500000, 500000))
        self.assertEqual(port.extract_energy(1), 0)
        self.place_stack(POS, hand)
        self.assertEqual(self.balance(), (1234567, 2500000))

    def test_saved_merge_and_split_do_not_revive_unloaded_or_missing_members(self):
        a, b, c = (15, 64, 3), (16, 64, 3), (17, 64, 3)
        self.place(BANK, a)
        self.place(ADV, b)
        self.place(VIB, c, faces={"south": "push"})
        self.port(b).receive_energy(3000000)
        chunk = dict(dimension=0, chunkPosX=1, chunkPosZ=0)
        old = self.port(c)
        self.events["ChunkAcquireDiscardedServerEvent"](chunk)
        self.world.unloaded.add((0, 1, 0))
        self.assertIsNone(self.port(c))
        self.assertEqual(old.extract_energy(5), 0)
        self.assertEqual(set(self.group(a).loaded), {a})
        self.assertFalse(self.group(a).outputs)
        self.assertEqual(self.port(a).extract_energy(300), 300)
        self.restart()
        self.assertEqual(self.balance(a), (2999700, 6500000))
        self.assertFalse(self.group(a).outputs)
        self.world.unloaded.clear()
        for _ in range(2):
            self.events["ChunkLoadedServerEvent"](dict(chunk, blockEntities=[row(b, ADV), row(c, VIB)]))
            self.tick(1, (a, b, c))
        self.assertEqual(self.balance(c), (2999700, 6500000))
        self.assertEqual(self.group(a).outputs, {c: [3]})
        self.events["ChunkAcquireDiscardedServerEvent"](chunk)
        del self.blocks[b]
        del self.world.block_entities[0, b]
        self.events["ChunkLoadedServerEvent"](dict(chunk, blockEntities=[row(c, VIB)]))
        self.tick(1, (a, c))
        self.assertNotIn((0, b), self.server.banks.at)
        self.assertEqual([self.balance(p) for p in (a, c)], [(333300, 500000), (2666400, 4000000)])

    def test_same_positions_in_two_dimensions_never_share_storage(self):
        for pos in (WEST, POS):
            self.place(ADV, pos, energy=100)
            self.world.block_entities[1, pos] = BlockEntityData({ADV: dict(energy=21)})
            self.events["ServerPlaceBlockEntityEvent"](row(pos, ADV, 1))
        self.assertEqual(self.port(POS, dim=1).extract_energy(7), 7)
        self.restart()
        self.assertEqual(self.port(WEST, dim=1).get_energy_stored(), 35)
        self.assertEqual(self.balance(), (200, 4000000))

    def test_refused_world_writes_block_transactions_then_recover_once(self):
        one = self.place(BANK, WEST, energy=50)
        with patch.object(self.world, "SetExtraData", return_value=False):
            two = self.place(ADV, POS, energy=100)
            self.assertIsNone(self.port())
            self.assertEqual((one[BANK]["energy"], two[ADV]["energy"]), (50, 100))
        self.tick()
        self.assertEqual(self.balance(), (150, 2500000))
        with patch.object(self.world, "SetExtraData", return_value=False):
            self.assertEqual(self.port().extract_energy(30, True), 30)
            self.assertEqual(self.port().extract_energy(30), 0)
            self.assertEqual(self.port().receive_energy(500), 0)
            self.assertEqual(self.balance(WEST), (150, 2500000))
            self.remove(POS)
            self.events["BlockRemoveServerEvent"](at(POS, ADV, dimension=0))
            self.assertIsNone(self.port(WEST))
            self.server.CreateEngineItemEntity.assert_not_called()
        self.tick(1, (WEST,))
        self.server.CreateEngineItemEntity.assert_called_once()
        self.assertIn("75 / 2,000,000", self.server.CreateEngineItemEntity.call_args.args[0]["customTips"])
        self.assertEqual(self.balance(WEST), (75, 500000))
        self.restart()
        self.assertEqual(self.balance(WEST), (75, 500000))

    def test_group_pushes_once_per_tick_and_cannot_feed_itself_through_conduits(self):
        self.place(ADV, WEST, energy=500000)
        self.place(BANK, POS, faces={"south": "both"})
        self.place(VIB, EAST)
        positions = (WEST, POS, EAST)
        for x in (8, 9):
            self.place("enderio:energy_conduit", (x, 64, 9))
        self.tick(10, positions)
        self.assertEqual(self.balance(), (500000, 6500000))
        self.assertEqual(self.group().rates, (0, 0))
        far = (8, 64, 10)
        self.place("enderio:alloy_smelter", far)
        self.slots[far, 4] = stack(CAP)
        # The MC engine notifies the pipe when a furnace is added to an existing route.
        self.events["BlockNeighborChangedServerEvent"](dict(
            row((8, 64, 9), "enderio:energy_conduit"), dimensionId=0,
            fromBlockName="minecraft:air", toBlockName="enderio:alloy_smelter"))
        sink = self.port(far)
        self.tick(1, (EAST, WEST, POS, EAST))
        self.assertEqual(sink.get_energy_stored(), 8000)
        self.assertEqual(self.balance()[0], 492000)
        self.tick(9, positions)
        self.assertEqual(self.group().rates, (0, sink.get_energy_stored() // 10))
        self.assertEqual(self.balance()[0] + sink.get_energy_stored(), 500000)

    def test_any_loaded_signal_controls_active_output_only_and_each_face_counts_net_flow(self):
        self.place(ADV, POS, redstone="active_with_signal")
        self.place(BANK, WEST, faces={"down": "push"})
        target = (7, 63, 8)
        self.place("enderio:alloy_smelter", target)
        self.slots[target, 4] = stack(CAP)
        for _ in range(10):
            self.port().receive_energy(110, True)
            self.port().receive_energy(110)
            self.port().extract_energy(10)
            self.tick(1, (WEST, POS))
        self.assertEqual(self.port(target).get_energy_stored(), 0)
        self.assertEqual(self.group().rates, (100, 0))
        self.world.powered_blocks[0, POS] = 15
        self.tick(10, (WEST, POS))
        self.assertEqual(self.port(target).get_energy_stored(), 1000)
        self.assertEqual(self.group().rates, (0, 100))
        self.tick(10, (WEST, POS))
        self.assertEqual(self.group().rates, (0, 0))

    def test_member_picker_validates_each_session_and_resets_after_split(self):
        left = self.place(BANK, WEST)
        self.place(ADV, POS)
        right = self.place(VIB, EAST)
        for player in ("p", "q"):
            self.open(player, WEST)
        self.action("p", "bank_step", value=-1)
        self.action("q", "bank_step", value=0)
        self.action("q", "bank_step", value=True)
        self.action("q", "cycle_io", position=EAST, face="up")
        self.assertFalse(right[VIB].get("faces"))
        self.action("p", "cycle_io", position=EAST, face="up")
        self.action("q", "cycle_io", position=WEST, face="north")
        self.action("p", "redstone", value="never_active")
        self.tick(5, (WEST, POS, EAST))
        self.assertEqual(right[VIB]["faces"], {"up": "push"})
        self.assertEqual(left[BANK]["faces"], {"north": "push"})
        for player, selected, tier in (("p", EAST, VIB), ("q", WEST, BANK)):
            state = self.snapshot(player)
            self.assertEqual((state["selected"], state["block"]), (selected, tier))
            self.assertEqual((state["members"], state["capacity"], state["redstone"]), (3, 6500000, "never_active"))
        self.remove(POS, mine=False)
        self.action("p", "cycle_io", position=EAST, face="up")
        self.tick(6, (WEST, EAST))
        self.assertEqual(self.snapshot("p")["selected"], WEST)
        self.assertEqual(self.snapshot("p")["total"], 1)
        self.assertEqual(right[VIB]["faces"], {"up": "push"})
        self.world.player_feet = (100, 64, 8)
        self.action("q", "cycle_io", position=WEST, face="east")
        self.assertNotIn("q", self.server.machine_menus.sessions)
        self.assertEqual(left[BANK]["faces"], {"north": "push"})

    def test_horizontal_display_toggles_once_with_native_block_and_item_callbacks(self):
        data = self.place(BANK, faces={"east": "pull"})
        self.world.player_sneaking = True
        items = self.server.machines[BANK].items
        items.GetItemBasicInfo = lambda name, _: {"itemType": "block" if name == "minecraft:stone" else "item"}
        self.api.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0, OFFHAND=1))
        hand = {1: None}
        self.api.CreateItem = lambda _: SimpleNamespace(GetPlayerItem=lambda area, *_: hand[area])
        for expected in ("bar", "io", "none"):
            action = dict(AT, itemDict=stack("minecraft:stick"))
            self.events["ServerItemUseOnEvent"](action)
            self.assertTrue(action["ret"])
            self.events["ServerBlockUseEvent"](action)
            self.assertTrue(action["cancel"])
            self.tick()
            self.assertEqual(data[BANK]["display"], {"south": "bar", "east": expected})
            self.assertEqual(data[BANK]["faces"], {"east": "pull"})
        for face, item, off in ((2, "minecraft:stone", None), (5, VIB, None),
                                (2, "minecraft:stick", stack("minecraft:stone")), (1, "minecraft:stick", None)):
            hand[1] = off
            action = dict(AT, face=face, itemDict=stack(item))
            self.events["ServerItemUseOnEvent"](action)
            self.assertFalse(action.get("ret"))
        self.assertEqual(data[BANK]["display"], {"south": "bar", "east": "none"})
        hand[1] = None
        self.events["ServerBlockUseEvent"](dict(AT, face=3))
        self.assertEqual(data[BANK]["display"]["south"], "io")
        self.assertFalse(self.server.machine_menus.sessions)

    def test_multiple_vertical_bars_share_one_fill_and_use_caps_at_the_ends_only(self):
        for p in (POS, TOP, BOTTOM):
            self.place(ADV, p, display={"south": "bar", "east": "bar"})
        self.place(ADV, EAST, display={"west": "bar"})
        self.port().receive_energy(4000000)
        self.tick(1, (TOP, POS, BOTTOM, EAST))
        panels = self.server.banks.visuals
        self.assertEqual([panels[0, p]["south"] for p in (BOTTOM, POS, TOP)],
                         [["bar", 3, 0, 13], ["bar", 0, 0, 8], ["bar", 0, 3, 0]])
        self.assertNotIn("east", panels[0, POS])
        self.assertEqual(panels[0, EAST], {})
        self.assertEqual(panels[0, TOP]["east"], ["bar", 3, 3, 5])
        self.remove(EAST, mine=False)
        self.tick(1, (TOP, POS, BOTTOM))
        self.assertEqual(panels[0, TOP]["east"], ["bar", 0, 3, 0])
        self.port(BOTTOM).receive_energy(2000000)
        self.tick(1, (TOP, POS, BOTTOM))
        self.assertEqual(panels[0, TOP]["east"], ["bar", 0, 3, 13])

    def test_four_screens_share_one_owner_and_irregular_shape_gets_independent_displays(self):
        points = [POS, TOP, EAST, (9, 65, 8)]
        for p in points:
            self.place(BANK, p, display={"south": "io", "north": "io"})
        self.port().receive_energy(405)
        self.port(EAST).extract_energy(55)
        self.tick(10, points)
        panels = self.server.banks.visuals
        self.assertEqual([panels[0, p]["south"] for p in points],
                         [["io", 9, 2, 2, 40, 5], ["io", 7], ["io", 10], ["io", 8]])
        self.assertEqual(panels[0, EAST]["north"], ["io", 9, 2, 2, 40, 5])
        self.remove(points.pop(), mine=False)
        self.tick(1, points)
        for p in points:
            self.assertEqual(panels[0, p]["south"], ["io", 0, 1, 1, 0, 0])

    def test_above_signed_int_capacity_uses_decimal_strings_with_full_precision(self):
        # 538 vibrant banks are just beyond the native signed 32-bit range.
        cells = [(x + POS[0], 64, 8) for x in range(538)]
        for p in cells:
            self.place(VIB, p, display={})
        total = 538 * 4000000
        self.assertEqual(self.port().receive_energy(2000000000), 2000000000)
        self.assertEqual(self.port().receive_energy(151999999), 151999999)
        self.restart()
        self.assertEqual(self.balance(), (total - 1, total))
        self.open("p")
        self.tick(5)
        snap = self.snapshot("p")
        self.assertEqual((snap["energy"], snap["capacity"]), (str(total - 1), str(total)))
        self.assertEqual((snap["members"], snap["total"]), (1, 538))
        self.assertIn("3,999,999 / 4,000,000", self.remove(cells[250])["customTips"])
        self.assertEqual(self.balance(cells[-1])[0] + self.balance()[0], total - 4000000)

    def test_mixed_photovoltaic_storage_can_run_after_dark(self):
        self.place(PANEL, TOP)
        self.place(VIB, POS)
        self.place(ADV, EAST, faces={"east": "both"})
        far = (10, 64, 8)
        self.tick(20, (TOP, POS, EAST))
        self.assertEqual(self.balance(EAST), (80, 6000000))
        self.time = 18000
        self.place("enderio:alloy_smelter", far)
        self.slots[far, 4] = stack(CAP)
        self.tick(10, (TOP, POS, EAST))
        self.assertEqual(self.port(far).get_energy_stored(), 80)
        self.assertEqual(self.balance()[0], 0)

    def test_item_storage_splits_evenly_keeps_metadata_and_uses_the_placement_record(self):
        for tier, limit in CAPACITY.items():
            hand = dict(stack(tier, 3), customTips="%name%\nKeep", customName="Test",
                        userData={"test:tag": {"__type__": 3, "__value__": 12}})
            original = deepcopy(hand)
            port = self.server.get_item_energy(hand)
            other = self.server.get_item_energy(hand)
            self.assertEqual(port.get_max_energy_stored(), limit)
            self.assertTrue(port.can_extract() and port.can_receive())
            self.assertEqual(port.receive_energy(100, True), 99)
            self.assertEqual(port.receive_energy(2), 0)
            self.assertEqual(hand, original)
            self.assertEqual(port.receive_energy(100), 99)
            self.assertEqual(other.get_energy_stored(), 33)
            self.assertEqual(other.extract_energy(100, True), 99)
            self.assertEqual(port.get_energy_stored(), 33)
            self.assertEqual(other.extract_energy(1000), 99)
            self.assertEqual(hand, original)
            self.assertEqual(port.receive_energy(4 * limit), 3 * limit)
            self.assertEqual(hand["count"], 3)
            self.assertEqual(hand["customTips"].count("FE"), 1)
            self.place_stack(POS, hand)
            self.assertEqual(self.balance(), (limit, limit))
            drop = self.remove(POS)
            self.assertEqual(drop["count"], 1)
            self.assertEqual(drop["customName"], "Test")
            self.assertEqual(self.server.get_item_energy(drop).extract_energy(limit + 1), limit)
            self.assertEqual(drop["userData"], original["userData"])
            self.assertEqual(drop["customTips"], original["customTips"])
        self.assertIsNone(self.server.get_item_energy(stack(PANEL)))
        self.assertIsNone(self.server.get_item_energy(stack(ADV, 0)))
        self.assertIsNone(self.server.get_item_energy(dict(stack(BANK), userData=hand["userData"])))


class BankClientAndResourceTests(unittest.TestCase):
    def test_picker_switches_target_and_texture_without_changing_the_menu_origin(self):
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            api.GetTopUINode = lambda: node
            factory = api.GetEngineCompFactory()
            factory.CreateBlockInfo = lambda _: SimpleNamespace(GetBlock=lambda p: ("minecraft:air", 0))
            factory.CreateBlockGeometry = Mock()
            factory.CreateRot = lambda _: SimpleNamespace(GetRot=lambda: (20, 70))
            with self.subTest(platform=platform), client_modules(api):
                view = importlib.import_module("EnderIOScripts.power.client").CapacitorBankView(client, "")
                view.on_state(dict(session=1, open=True))
                view.on_push({"screenDef": view.screen})
                panel = view.update()
                state = dict(session=1, energy="2151999999", capacity="2152000000", rates=[10, 25],
                             selected=POS, position=POS, members=2, total=538, index=1, block=VIB, bank={},
                             faces={"up": "pull"}, facing="north", redstone="always_active")
                view.on_state(state)
                panel.get("/bank_picker").SetVisible.assert_called_with(False)
                panel.toggle_io({})
                panel.get("/bank_picker").SetVisible.assert_called_with(True)
                self.assertEqual(panel.tip_content("energy"), ("2,151,999,999 / 2,152,000,000 FE",
                                                                "输入 10  输出 25 FE/t", "已加载 2 / 538 块"))
                for button, step in (("prev", -1), ("next", 1)):
                    panel.get("/bank_picker/" + button).asButton().SetButtonTouchUpCallback.call_args.args[0]({})
                    self.assertEqual(client.sent[-1][1], dict(session=1, option="bank_step", value=step))
                view.on_state(dict(state, selected=EAST, index=2, block=ADV, bank={"north": ["io", 0, 1, 1, 10, 25]}))
                self.assertEqual(panel.io.preview.position, EAST)
                model = panel.io.preview.appearance["molang_dict"]
                self.assertEqual((model["variable.eio_tier"], model["variable.eio_north_style"]), (1, 5))
                panel.get("/bank_picker/coords").asLabel().SetText.assert_called_with("9, 64, 8")
                panel.io.select_face("east")
                self.assertEqual(client.sent[-1][1], dict(session=1, option="cycle_io", position=EAST, face="east"))
                self.assertEqual(panel.state["position"], POS)
                view.on_state(dict(state, members=1, total=1))
                panel.get("/bank_picker").SetVisible.assert_called_with(False)
                panel.toggle_io({})
                self.assertFalse(panel.io.visible)
                view.on_pop({"screenDef": view.screen})

    def test_native_boards_reuse_ids_wait_for_model_and_clear_on_unload_and_break(self):
        _, client, api = make_client_screen()
        factory, blocks, board = api.GetEngineCompFactory(), Mock(), Mock()
        factory.CreateBlockInfo = lambda _: blocks
        factory.CreateGame = lambda _: SimpleNamespace(GetCurrentDimension=lambda: 0)
        factory.CreateTextBoard = lambda _: board
        blocks.GetBlock.return_value = (ADV, 0)
        blocks.SetBlockEntityMolangValue.return_value = False
        board.CreateTextBoardInWorld.side_effect = range(12)
        with client_modules(api):
            display = importlib.import_module("EnderIOScripts.machines.client.model_display")
            model = display.MachineModelDisplay(client, api, set(CAPACITY))
            state = dict(position=POS, dimension=0, faces={}, bank={"south": ["io", 9, 2, 2, 60, 10]})
            model.on_state(state)
            board.CreateTextBoardInWorld.assert_not_called()
            blocks.SetBlockEntityMolangValue.return_value = True
            model.tick()
            self.assertEqual(board.CreateTextBoardInWorld.call_count, 2)
            self.assertEqual(board.CreateTextBoardInWorld.call_args.args[0], "50")
            self.assertFalse(board.CreateTextBoardInWorld.call_args.args[-1])
            board.SetBoardPos.assert_any_call(0, (9.0, 65.33, 9.006))
            model.on_state(dict(state, bank={"south": ["io", 9, 2, 2, 10, 60]}))
            board.SetText.assert_called_once_with(1, "-50")
            board.SetBoardTextColor.assert_called_once_with(1, (1.0, 0, 0, 1))
            model.on_state(dict(state, bank={"south": ["io", 5, 1, 2, 10, 60]}))
            self.assertEqual(board.CreateTextBoardInWorld.call_count, 4)
            self.assertEqual(board.CreateTextBoardInWorld.call_args.args[0], "60")
            model.on_state(dict(state, faces={"down": "push"}, bank={"south": ["io", 4]}))
            self.assertEqual(board.RemoveTextBoard.call_count, 4)
            model.on_state(state)
            model.clear((0, 0, 1))
            self.assertTrue(model.boards.visible)
            model.clear((0, 0, 0))
            self.assertFalse(model.boards.visible)
            model.on_state(state)
            blocks.GetBlock.return_value = ("minecraft:air", 0)
            for _ in range(10):
                model.tick()
            self.assertEqual(board.RemoveTextBoard.call_count, 8)
            self.assertFalse(model.boards.visible)
            self.assertFalse(model.pending)

    def test_all_sixteen_panel_textures_leave_margins_only_on_outer_edges(self):
        with client_modules(make_client_screen()[2]):
            faces = importlib.import_module("EnderIOScripts.power.bank_faces")
            observed = set()
            for w in (1, 2, 3):
                for h in (1, 2, 3):
                    for x in range(w):
                        for y in range(h):
                            name = faces.TILES[faces.tile(x, y, w, h)]
                            observed.add(name)
                            with Image.open(RESOURCES / f"textures/blocks/capacitor_bank/{name}.png") as tex:
                                self.assertEqual(tex.convert("RGBA").getchannel("A").getbbox(),
                                                 (int(x == 0), int(y == h - 1), 16 - (x == w - 1), 16 - (y == 0)))
            self.assertEqual(len(observed), 16)

    def test_three_tiers_eight_native_recipes_and_independent_block_items(self):
        recipes = BEHAVIOR / "netease_recipes"
        self.assertEqual(len(list(recipes.glob("*capacitor_bank*.json"))), 8)
        for block, lower in ((BANK, None), (ADV, BANK), (VIB, ADV)):
            short = block.split(":")[1]
            data = json.loads(BLOCK_FILES[short].read_bytes())["minecraft:block"]
            components = data["components"]
            self.assertEqual(data["description"]["identifier"], block)
            self.assertEqual(components["minecraft:item_visual"]["material_instances"]["*"]["texture"], block)
            self.assertEqual(components["minecraft:material_instances"]["*"]["texture"], block)
            self.assertEqual(components["netease:block_container"]["hopper"], {"input": False, "output": False})
            loot = json.loads((BEHAVIOR / components["minecraft:loot"]).read_bytes())
            self.assertEqual(loot["pools"][0]["entries"], [dict(type="item", name=block)])
            for filename in [short, "erase_" + short] + ([short + "_upgrade"] if lower else []):
                recipe = json.loads((recipes / (filename + ".json")).read_bytes())
                craft = next(v for k, v in recipe.items() if k.startswith("minecraft:"))
                self.assertEqual(craft["result"], dict(item=block, count=1))
                # In the 8.2.14 data pack the two vibrant recipe names are reversed.
                if filename in ("advanced_capacitor_bank_upgrade", "vibrant_capacitor_bank"):
                    self.assertEqual(craft["key"]["B"], {"item": lower})
                    self.assertEqual("".join(craft["pattern"]).count("B"), 2)
                elif "key" in craft:
                    self.assertNotIn("B", craft["key"])
                if filename.startswith("erase"):
                    self.assertEqual(craft["ingredients"], [{"item": block}])
