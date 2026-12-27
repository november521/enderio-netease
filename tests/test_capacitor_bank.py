import importlib
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, RESOURCES
from test_modern_power import MachineWorld, POS, PANEL, SOUL, Refuse, stack


BANK = "enderio:basic_capacitor_bank"
WRENCH = "enderio:yeta_wrench"
CAP = "enderio:basic_capacitor"
AT = dict(fullName=BANK, blockName=BANK, playerId="p", entityId="p", dimensionId=0, x=8, y=64, z=8, face=5)
EAST, WEST, TOP, BOTTOM = (9, 64, 8), (7, 64, 8), (8, 65, 8), (8, 63, 8)


class CapacitorBankTests(MachineWorld, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.bank = self.server.machines[BANK]

    def port(self, face="up"):
        return self.iml.get_block_energy(0, POS, face)

    def sink(self, pos=EAST):
        self.place("enderio:alloy_smelter", pos)
        self.slots[pos, 4] = stack(CAP)
        return self.iml.get_block_energy(0, pos, "up")

    def test_shared_balance_and_simulation_never_exceed_capacity(self):
        data = self.place(BANK)
        top, bottom = self.port(), self.port("down")
        self.assertEqual(top.get_max_energy_stored(), 500000)
        self.assertEqual(top.receive_energy(900000, True), 500000)
        self.assertEqual(data[BANK], {})
        self.assertEqual(top.receive_energy(250000), 250000)
        self.tick(20)
        self.assertEqual(bottom.receive_energy(500000), 250000)
        self.assertEqual(top.receive_energy(1), 0)
        self.assertEqual(bottom.extract_energy(600000, True), 500000)
        self.assertEqual(top.get_energy_stored(), 500000)
        self.assertEqual(bottom.extract_energy(600000), 500000)
        self.assertEqual(top.extract_energy(1), 0)

    def test_wrench_cycles_only_the_clicked_face_with_actual_iml_limits(self):
        data = self.place(BANK, energy=110)
        for mode, receive, extract in (("push", False, True), ("pull", True, False),
                                       ("both", True, True), ("disable", False, False), ("none", True, True)):
            action = dict(AT, itemDict=stack(WRENCH))
            self.events["ServerBlockUseEvent"](action)
            self.assertTrue(action["cancel"])
            self.assertEqual(data[BANK]["faces"], {"east": mode})
            port = self.port("east")
            if mode == "disable":
                self.assertIsNone(port)
            else:
                self.assertEqual((port.can_receive(), port.can_extract()), (receive, extract))
                self.assertEqual(port.receive_energy(5, True), 5 if receive else 0)
                self.assertEqual(port.extract_energy(5, True), 5 if extract else 0)
            self.assertEqual(self.port().get_energy_stored(), 110)
        self.assertFalse(self.server.machine_menus.sessions)

    def test_day_charges_night_runs_through_conduits_until_empty(self):
        self.place(PANEL, TOP)
        data = self.place(BANK)
        self.place("enderio:energy_conduit", EAST)
        sink = self.sink((10, 64, 8))
        self.tick(10, (TOP, POS))
        self.assertEqual((data[BANK]["energy"], sink.get_energy_stored()), (40, 0))
        self.time = 18000
        self.events["ServerBlockUseEvent"](dict(AT, itemDict=stack(WRENCH)))
        self.tick(10, (TOP, POS))
        self.assertEqual((data[BANK]["energy"], sink.get_energy_stored()), (0, 40))
        self.port().receive_energy(20000)
        self.tick()
        self.assertEqual((data[BANK]["energy"], sink.get_energy_stored()), (12000, 8040))
        self.blocks.pop(EAST)
        self.events["BlockRemoveServerEvent"](dict(fullName="enderio:energy_conduit", dimension=0, x=9, y=64, z=8))
        self.tick()
        self.assertEqual((data[BANK]["energy"], sink.get_energy_stored()), (12000, 8040))

    def test_stored_daylight_finishes_one_real_alloy_recipe_at_night(self):
        far = (10, 64, 8)
        self.place(PANEL, TOP)
        self.place(BANK)
        self.place("enderio:energy_conduit", EAST)
        sink = self.sink(far)
        self.slots[far, 0] = stack("minecraft:iron_ingot", 2)
        self.slots[far, 2] = stack("minecraft:copper_ingot", 2)
        self.tick(800, (TOP, POS))
        self.assertEqual(self.port().get_energy_stored(), 3200)
        self.time = 18000
        self.events["ServerBlockUseEvent"](dict(AT, itemDict=stack(WRENCH)))
        self.tick(320, (TOP, POS, far))
        self.assertEqual(self.slots[far, 3], stack("enderio:conductive_alloy_ingot", 2))
        self.assertEqual([self.slots[far, i]["count"] for i in (0, 2)], [1, 1])
        self.assertEqual((self.port().get_energy_stored(), sink.get_energy_stored()), (0, 0))

    def test_stirling_and_soul_engine_feed_one_bank(self):
        self.place(BANK)
        self.place(SOUL, WEST, energy=123)
        self.slots[WEST, 0] = stack(CAP)
        self.place("enderio:stirling_generator", EAST, burn_time=2, burn_duration=2)
        self.server.stirling.items = self.engine.items
        self.slots[EAST, 1] = stack(CAP)
        self.tick(2, (WEST, POS, EAST))
        self.assertEqual(self.port().get_energy_stored(), 123 + 2 * 40)
        for pos in (EAST, WEST):
            self.assertEqual(self.iml.get_block_energy(0, pos, "down").get_energy_stored(), 0)

    def test_active_output_skips_top_and_other_banks_and_shares_remaining_energy(self):
        self.place(BANK, energy=100, faces=dict(up="push", down="push", west="both", east="both"))
        self.place(BANK, WEST)
        top, bottom, east = self.sink(TOP), self.sink(BOTTOM), self.sink()
        limit = east.get_max_energy_stored()
        east.receive_energy(limit - 9)
        self.tick()
        self.assertEqual([p.get_energy_stored() for p in (top, bottom, east)], [0, 91, limit])
        self.assertEqual(self.iml.get_block_energy(0, WEST, "east").get_energy_stored(), 0)
        self.assertEqual(self.port().get_energy_stored(), 0)

    def test_last_two_fe_go_to_first_receiver_with_less_free_space(self):
        self.place(BANK, energy=2, faces={"down": "push", "east": "push"})
        bottom, east = self.sink(BOTTOM), self.sink()
        east.receive_energy(10)
        self.tick()
        self.assertEqual((bottom.get_energy_stored(), east.get_energy_stored()), (0, 12))
        self.assertEqual(self.port().get_energy_stored(), 0)

    def test_redstone_gates_only_active_push(self):
        data = self.place(BANK, faces={"east": "push"})
        sink = self.sink()
        for signal in (0, 15):
            self.world.redstone_strength[0, POS] = signal
            for mode, allowed in (("always_active", True), ("never_active", False),
                                  ("active_with_signal", bool(signal)), ("active_without_signal", not signal)):
                self.bank.on_menu_action(data, "redstone", mode)
                self.assertEqual(self.port().receive_energy(10), 10)
                self.assertEqual(self.port().extract_energy(1), 1)
                before = sink.get_energy_stored()
                self.tick()
                self.assertEqual(sink.get_energy_stored() - before, 9 if allowed else 0)
                self.assertEqual(self.port().extract_energy(10), 0 if allowed else 9)

    def test_failed_native_writes_cannot_credit_or_spend_fe(self):
        self.place(BANK)
        self.world.block_entities[0, POS] = Refuse({BANK: dict(energy=75, faces={"east": "push"})})
        sink = self.sink()
        self.assertEqual(self.port().receive_energy(20), 0)
        self.assertEqual(self.port().extract_energy(35), 0)
        self.tick()
        self.assertEqual((self.port().get_energy_stored(), sink.get_energy_stored()), (75, 0))
        self.world.block_entities[0, POS].rejecting = False
        self.world.block_entities[0, EAST] = Refuse()
        self.tick()
        self.assertEqual(self.port().get_energy_stored(), 75)
        self.place("enderio:energy_conduit", EAST)
        far = (10, 64, 8)
        self.sink(far)
        self.world.block_entities[0, far] = Refuse()
        self.tick()
        self.assertEqual(self.port().get_energy_stored(), 75)
        self.world.block_entities[0, far].rejecting = False
        self.tick()
        self.assertEqual(self.iml.get_block_energy(0, far, "west").get_energy_stored(), 75)
        self.assertEqual(self.port().get_energy_stored(), 0)

    def test_native_container_reservation_cannot_hold_items(self):
        self.place(BANK)
        self.assertIsNone(self.iml.get_block_capability(0, POS, "north", "item"))
        self.assertFalse(self.bank.quick_slots)
        self.assertIsNone(self.bank.inventory_type)
        self.events["ServerBlockUseEvent"](dict(AT))
        session = self.server.machine_menus.sessions["p"].serial
        self.events["MachineMenuAction"](dict(__id__="p", session=session, option="ready"))
        self.events["MachineMenuAction"](dict(__id__="p", session=session, option="quick_move", slot=0))
        for event in ("PlayerTryPutCustomContainerItemServerEvent", "PlayerTryAddCustomContainerItemServerEvent",
                      "PlayerTryRemoveCustomContainerItemServerEvent"):
            args = dict(AT, collectionType="netease_container", collectionIndex=0, itemDict=stack(CAP))
            self.events[event](args)
            self.assertTrue(args["cancel"])
        self.assertFalse(self.slots)

    def restore_item(self, hand):
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *_: hand)
        args = dict(AT)
        self.events["ServerEntityTryPlaceBlockEvent"](args)
        if not args.get("cancel"):
            return self.place(BANK)

    def test_break_cancel_drop_replacement_and_custom_item_data(self):
        hand = dict(stack(BANK), customName="Backup", customTips="%name%\nKeep",
                    userData={"test:key": {"__type__": 3, "__value__": 12}})
        data = self.restore_item(hand)
        self.port().receive_energy(302001)
        self.events["ServerBlockUseEvent"](dict(AT, itemDict=stack(WRENCH)))
        self.events["ServerPlayerTryDestroyBlockEvent"](dict(AT, cancel=True))
        self.assertFalse(self.server.power_placement.mining)
        self.events["ServerPlayerTryDestroyBlockEvent"](dict(AT))
        self.tick()  # No DestroyBlockEvent. A later cancellation must leave the block untouched.
        self.server.CreateEngineItemEntity.assert_not_called()
        self.assertEqual(data[BANK]["energy"], 302001)
        for _ in range(2):
            event = dict(AT)
            self.events["ServerPlayerTryDestroyBlockEvent"](event)
            self.assertFalse(event["spawnResources"])
            self.events["DestroyBlockEvent"](event)
            self.events["DestroyBlockEvent"](event)
            self.server.CreateEngineItemEntity.assert_called_once()
            drop = self.server.CreateEngineItemEntity.call_args.args[0]
            self.server.CreateEngineItemEntity.reset_mock()
            self.assertEqual(drop["customName"], "Backup")
            self.assertEqual(drop["customTips"], "%name%\nKeep\n§7302,001 / 500,000 FE")
            self.assertEqual(drop["userData"]["test:key"], hand["userData"]["test:key"])
            self.assertEqual(self.restore_item(drop)[BANK], {"energy": 302001, "faces": {"east": "push"}})

    def test_invalid_portable_state_is_rejected_before_placement(self):
        for bad in ({"energy": -1}, {"energy": 500001}, {"energy": True}, {"energy": 3.5},
                    {"bank": "enderio:fluid_tank"}, {"input_mb": 1}, {"faces": {"east": "unknown"}},
                    {"faces": {"here": "push"}}, {"faces": []}):
            tags = {"enderio:power_contents": {"__type__": 8, "__value__": json.dumps(dict({"bank": BANK}, **bad))}}
            self.assertIsNone(self.restore_item(dict(stack(BANK), userData=tags)), bad)
        self.assertFalse(self.blocks)

    def test_malformed_tips_are_refused_before_charging_or_placement(self):
        for tips in (True, 7, {"bad": 1}, ["text"]):
            saved = json.dumps(dict(bank=BANK, energy=1, tips=tips))
            tags = {"enderio:power_contents": {"__type__": 8, "__value__": saved}}
            for item in (dict(stack(BANK), userData=tags), dict(stack(BANK), customTips=tips)):
                self.assertIsNone(self.server.get_item_energy(item))
                self.assertIsNone(self.restore_item(item))
        self.assertFalse(self.blocks)

    def test_existing_bank_with_bad_tooltip_keeps_its_charge_and_name_on_recovery(self):
        data = self.place(BANK, energy=371)
        data["enderio:power_item"] = json.dumps(dict(customName="Stored", customTips=True))
        self.events["ServerPlayerTryDestroyBlockEvent"](dict(AT))
        self.events["DestroyBlockEvent"](dict(AT))
        drop = self.server.CreateEngineItemEntity.call_args.args[0]
        self.assertEqual(drop["customName"], "Stored")
        self.assertEqual(drop["customTips"], "%name%\n§7371 / 500,000 FE")
        self.assertEqual(self.server.get_item_energy(drop).get_energy_stored(), 371)

    def test_delayed_block_entity_restores_before_any_power_is_available(self):
        self.place(BANK, energy=85433, faces={"east": "push"})
        self.events["ServerPlayerTryDestroyBlockEvent"](dict(AT))
        self.events["DestroyBlockEvent"](dict(AT))
        item = self.server.CreateEngineItemEntity.call_args.args[0]
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *_: item)
        self.events["ServerEntityTryPlaceBlockEvent"](dict(AT))
        delayed = Refuse()
        self.world.block_entities[0, POS] = delayed
        self.events["ServerPlaceBlockEntityEvent"](dict(blockName=BANK, dimension=0, posX=8, posY=64, posZ=8))
        self.tick()
        self.assertIsNone(self.port())
        event = dict(AT)
        self.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertTrue(event["cancel"])
        delayed.rejecting = False
        self.tick(2)
        self.assertEqual(self.port().get_energy_stored(), 85433)
        self.assertFalse(self.port("east").can_receive())
        self.assertFalse(self.server.power_placement.retry)

    def test_successful_pickup_goes_to_inventory_once_even_with_two_callbacks(self):
        self.place(BANK, energy=24680, faces={"up": "pull", "east": "both"}, redstone="never_active")
        self.world.player_sneaking = True
        self.world.GetPlayerAbilities = lambda: {"opencontainers": True, "mine": True}
        self.world.SetBlockNew = Mock(side_effect=lambda *args: bool(self.blocks.pop(POS)))
        self.bank.items.SpawnItemToPlayerInv = Mock(return_value=True)
        for event in ("ServerBlockUseEvent", "ServerItemUseOnEvent"):
            self.events[event](dict(AT, itemDict=stack(WRENCH)))
        self.world.SetBlockNew.assert_called_once()
        self.server.CreateEngineItemEntity.assert_not_called()
        self.bank.items.SpawnItemToPlayerInv.assert_called_once()
        item, player = self.bank.items.SpawnItemToPlayerInv.call_args.args
        self.assertEqual((item["count"], player), (1, "p"))
        self.assertEqual(self.restore_item(item)[BANK], dict(energy=24680, faces={"up": "pull", "east": "both"}))

    def test_wrench_pickup_checks_permission_removal_and_full_inventory(self):
        self.place(BANK, energy=500000)
        self.world.player_sneaking = True
        self.world.SetBlockNew = Mock(return_value=False)
        self.bank.items.SpawnItemToPlayerInv = Mock(return_value=False)
        action = dict(AT, itemDict=stack(WRENCH))
        self.events["ServerBlockUseEvent"](dict(action))
        self.world.SetBlockNew.assert_not_called()
        self.world.GetPlayerAbilities = lambda: {"opencontainers": True, "mine": True}
        self.events["ServerItemUseOnEvent"](dict(action))
        self.world.SetBlockNew.assert_called_once_with(POS, {"name": "minecraft:air", "aux": 0}, 0, 0)
        self.bank.items.SpawnItemToPlayerInv.assert_not_called()
        self.server.CreateEngineItemEntity.assert_not_called()
        self.assertEqual(self.port().get_energy_stored(), 500000)
        self.world.SetBlockNew.side_effect = lambda *args: bool(self.blocks.pop(POS))
        self.events["ServerItemUseOnEvent"](dict(action))
        self.events["ServerBlockUseEvent"](dict(action))
        self.bank.items.SpawnItemToPlayerInv.assert_called_once()
        self.server.CreateEngineItemEntity.assert_called_once()
        drop = self.server.CreateEngineItemEntity.call_args.args[0]
        self.assertEqual(self.restore_item(drop)[BANK], {"energy": 500000})

    def test_server_session_zero_storage_settings_and_meter_on_chunk_reload(self):
        data = self.place(BANK, energy=250000)
        self.world.GetBlockStates = lambda *_: {"minecraft:cardinal_direction": "east"}
        self.server.machine_models.players = lambda: ["p"]
        self.events["ServerBlockUseEvent"](dict(AT))
        session = self.server.machine_menus.sessions["p"].serial
        def action(option, **fields):
            self.events["MachineMenuAction"](dict(fields, __id__="p", session=session, option=option))
        action("ready")
        action("redstone", value="never_active")
        action("cycle_io", position=EAST, face="north")
        self.assertFalse(data[BANK]["faces"])
        action("cycle_io", position=POS, face="north")
        self.tick(5)
        self.port().receive_energy(1000)
        self.tick(5)
        states = [payload for _, event, payload in self.server.messages if event == "MachineMenuState"]
        self.assertEqual(states[-1]["energy"], 251000)
        self.assertEqual(states[-1]["faces"], {"north": "push"})
        self.assertEqual(states[-1]["redstone"], "never_active")
        def gauges():
            return [msg["bank"] for _, event, msg in self.server.messages
                    if event == "MachineIOModelState" and "bank" in msg]
        self.assertEqual(gauges(), [{"west": ["bar", 3, 3, 5]}])
        self.events["ChunkAcquireDiscardedServerEvent"](dict(dimension=0, chunkPosX=0, chunkPosZ=0))
        self.assertFalse(self.server.banks.visuals)
        self.world.unloaded.add((0, 0, 0))
        self.assertIsNone(self.port())
        self.world.unloaded.clear()
        self.world.block_entities[0, POS] = deepcopy(data)
        self.events["MachineIOModelRequest"](dict(__id__="p", position=POS, dimension=0))
        self.assertEqual(self.server.messages[-1][2]["bank"], {"west": ["bar", 3, 3, 5]})
        self.assertEqual(self.port().get_energy_stored(), 251000)
        self.port().receive_energy(249000)
        self.tick()
        self.assertEqual(gauges()[-1], {"west": ["bar", 3, 3, 10]})
        self.events["BlockRemoveServerEvent"](dict(AT, dimension=0))
        self.assertFalse(self.server.banks.visuals)
        self.assertFalse(self.server.machine_menus.sessions)


class BankResourceTests(unittest.TestCase):
    def test_crafting_erase_and_normal_empty_loot_use_one_native_block(self):
        block = json.loads(BLOCK_FILES["basic_capacitor_bank"].read_bytes())["minecraft:block"]
        loot = json.loads((BEHAVIOR / block["components"]["minecraft:loot"]).read_bytes())
        self.assertEqual(loot["pools"], [{"rolls": 1, "entries": [{"type": "item", "name": BANK}]}])
        recipes = BEHAVIOR / "netease_recipes"
        shaped = json.loads((recipes / "basic_capacitor_bank.json").read_bytes())["minecraft:recipe_shaped"]
        erase = json.loads((recipes / "erase_basic_capacitor_bank.json").read_bytes())["minecraft:recipe_shapeless"]
        self.assertEqual(shaped["pattern"], ["ICI", "CRC", "ICI"])
        self.assertEqual(shaped["key"], {"I": {"tag": "c:ingots/iron"}, "C": {"item": CAP},
                                         "R": {"tag": "c:storage_blocks/redstone"}})
        self.assertEqual(erase["ingredients"], [{"item": BANK}])
        for recipe in (shaped, erase):
            self.assertEqual(recipe["result"], {"item": BANK, "count": 1})

    def test_world_and_preview_share_one_meter_between_matching_end_caps(self):
        def read(path):
            return json.loads((RESOURCES / path).read_bytes())
        block = read("models/blocks/capacitor_bank.geo.json")["minecraft:geometry"][0]
        cubes = block["bones"][0]["cubes"]
        models = {g["description"]["identifier"]: g for g in
                  read("models/entity/capacitor_bank.geo.json")["minecraft:geometry"]}
        preview = read("entity/basic_capacitor_bank_io_preview.entity.json")["minecraft:client_entity"]["description"]
        world = read("entity/capacitor_bank_model.entity.json")["minecraft:client_entity"]["description"]
        self.assertEqual(preview["geometry"]["fill"], world["geometry"]["fill"])
        self.assertEqual(preview["textures"]["fill"], world["textures"]["fill"])
        frames = models[preview["geometry"]["frame"]]["bones"][1:]
        frame = [b["cubes"][0] for b in frames if b["name"].startswith("south_")]
        self.assertEqual([[x + 8, y, z - 8] for x, y, z in (c["origin"] for c in frame)],
                         [c["origin"] for c in cubes[1:]])
        self.assertEqual([c["uv"]["south"]["uv"] for c in frame], [[6, 0], [6, 8]])
        fills = models[world["geometry"]["fill"]]["bones"][1:]
        self.assertEqual((len(frames), len(fills)), (8, 4))
        for fill in fills:
            self.assertEqual(fill["pivot"], [-8, 0, 8])
            cube = fill["cubes"][0]
            face = fill["name"].split("_")[0]
            self.assertEqual(cube["size"], [2, 16, 0] if face in ("north", "south") else [0, 16, 2])
            self.assertEqual(cube["uv"][face], {"uv": [7, 0], "uv_size": [2, 16]})
            key = face + "_screen"
            self.assertEqual(preview["geometry"][key], world["geometry"][key])
        self.assertEqual(len([key for key in world["textures"] if key.startswith("tile_")]), 16)
        for key, texture in world["textures"].items():
            if key != "default":
                self.assertEqual(texture, preview["textures"][key])
            self.assertTrue((RESOURCES / (texture + ".png")).is_file())
        for name in ("frame", "fill"):
            with Image.open(RESOURCES / (preview["textures"][name] + ".png")) as image:
                self.assertEqual(image.size, (16, 16))
                alpha = image.convert("RGBA").getchannel("A")
                for y in range(16):
                    self.assertEqual(bool(alpha.getpixel((7, y))), name == "fill" or not 6 <= y < 10)


class BankDisplayTests(unittest.TestCase):
    def test_menu_energy_tooltip_and_preview_on_desktop_and_touch(self):
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            api.GetTopUINode = lambda: node
            with self.subTest(platform=platform), client_modules(api):
                view = importlib.import_module("EnderIOScripts.power.client").CapacitorBankView(client, "")
                view.on_state(dict(session=1, open=True))
                view.on_push({"screenDef": view.screen})
                panel = view.update()
                self.assertEqual(client.sent[-1][1]["option"], "ready")
                state = dict(session=1, energy=250000, capacity=500000, facing="west",
                             block=BANK, members=1, total=1, index=1, selected=POS,
                             rates=[0, 0], bank={"east": ["bar", 3, 3, 5]},
                             position=POS, faces={"east": "push"}, redstone="always_active")
                view.on_state(state)
                view.update()
                clip = panel.get("/energy").asImage().SetSpriteClipRatio
                clip.assert_called_with(0.5)
                preview = panel.preview_appearance(state)["molang_dict"]
                self.assertEqual(preview["variable.eio_east_fill"], 5 / 16)
                self.assertEqual(preview["variable.eio_east_style"], 1.0)
                self.assertEqual(preview["variable.eio_tier"], 0.0)
                self.assertEqual(preview["variable.eio_body_yaw"], -90.0)
                self.assertEqual(preview["variable.eio_east"], 1.0)
                hit = panel.get("/energy_hit")
                hit.GetGlobalPosition.return_value = (40, 50)
                hit.GetSize.return_value = (18, 72)
                if platform:
                    hit.asButton().SetButtonTouchUpCallback.call_args.args[0]({})
                else:
                    hit.asButton().SetButtonHoverInCallback.call_args.args[0]({})
                for amount in (0, 1, 500000):
                    view.on_state(dict(state, energy=amount))
                    clip.assert_called_with(1 - amount / 500000)
                    self.assertEqual(panel.tip_lines, (f"{amount:,} / 500,000 FE", "输入 0  输出 0 FE/t"))
                for handler in (view.on_add, view.on_put):
                    event = dict(collectionType=view.collection, collectionName=view.title,
                                 collectionIndex=0, itemDict=stack(CAP))
                    handler(event)
                    self.assertTrue(event["cancel"])
                self.assertNotIn("/panel/status", node.controls)
                self.assertNotIn("/panel/energy_error", node.controls)
                view.on_pop({"screenDef": view.screen})
                self.assertEqual(client.sent[-1][1]["option"], "close")

    def test_world_meter_rounding_and_face_variables(self):
        _, client, api = make_client_screen()
        blocks = Mock()
        blocks.GetBlock.return_value = (BANK, 0)
        factory = api.GetEngineCompFactory()
        factory.CreateGame = lambda _: SimpleNamespace(GetCurrentDimension=lambda: 0)
        factory.CreateBlockInfo = lambda _: blocks
        with client_modules(api):
            display = importlib.import_module("EnderIOScripts.machines.client.model_display")
            model = display.MachineModelDisplay(client, api, {BANK})
            level = importlib.import_module("EnderIOScripts.power").meter_level
            for energy, pixels in ((0, 0), (24999, 0), (25000, 1), (250000, 5), (475000, 10), (500000, 10)):
                self.assertEqual(level(energy, 500000), pixels)
                model.on_state(dict(dimension=0, position=POS, faces={"down": "disable"},
                                    bank={"west": ["bar", 3, 3, pixels]}))
                write = blocks.SetBlockEntityMolangValue
                write.assert_any_call(POS, "variable.eio_west_style", 1.0)
                write.assert_any_call(POS, "variable.eio_east_style", 0.0)
                write.assert_any_call(POS, "variable.eio_down", 4.0)
                write.assert_any_call(POS, "variable.eio_west_fill", pixels / 16)
                write.reset_mock()
            self.assertFalse(model.pending)
