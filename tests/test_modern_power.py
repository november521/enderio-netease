import importlib
import json
import os
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, ITEM_FILES, RESOURCES
from server_fixture import BlockEntityData, Engine, Storage


POS = (8, 64, 8)
SOUL = "enderio:soul_engine"
VAT = "enderio:vat"
PANEL = "enderio:energetic_photovoltaic_module"
FAST = "enderio:pulsating_photovoltaic_module"
WATER = "minecraft:water"
LAVA = "minecraft:lava"
FOOD = "enderio:fluid_nutrient_distillation_still"
IML = os.environ.get("IML_BEHAVIOR_PACK", BEHAVIOR.parents[1] / "Industrial Mod Lib"
                     / "behavior_packs" / "industrial_mod_lib")


def stack(name, count=1):
    return dict(newItemName=name, count=count, newAuxValue=0)


class Refuse(BlockEntityData):
    rejecting = True

    def __setitem__(self, key, value):
        if not self.rejecting:
            super().__setitem__(key, value)


class MachineWorld:
    def setUp(self):
        self.world = Engine()
        self.blocks = {}
        self.slots = {}
        self.world.GetBlockNew = lambda p, d: {"name": self.blocks.get(tuple(p), "minecraft:air")}
        self.world.GetTopBlockHeight = lambda xz, dim: max((p[1] for p in self.blocks if p[::2] == xz), default=-1)
        self.world.GetPlayerGameType = lambda player: 0
        self.server = self.world.load_server(IML)
        self.addCleanup(self.server.Destroy)
        self.api = self.server.factory
        self.api.CreateTime = lambda _: SimpleNamespace(GetTime=lambda: self.time)
        self.api.CreateWeather = lambda _: SimpleNamespace(IsRaining=lambda: False, IsThunder=lambda: False)
        self.api.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0))
        self.time = 6000
        self.events = self.server.events
        self.events["LoadServerAddonScriptsAfter"]({})
        self.iml = self.server.iml
        self.engine = self.server.machines[SOUL]
        self.vat = self.server.machines[VAT]
        for m in (self.engine, self.vat, self.server.alloy) + tuple(self.server.tanks.values()):
            m.items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(self.slots.get((pos, slot)))
            m.items.SpawnItemToContainer = self.write
            m.items.GetItemBasicInfo = lambda *_: {"maxStackSize": 64}
        self.server.CreateEngineItemEntity = Mock(return_value="drop")

    def write(self, item, slot, pos, dim):
        self.slots[pos, slot] = deepcopy(item) if item.get("count") else None
        return True

    def place(self, name, pos=POS, **state):
        self.blocks[pos] = name
        data = BlockEntityData({name: state})
        self.world.block_entities[0, pos] = data
        x, y, z = pos
        self.events["ServerPlaceBlockEntityEvent"](dict(blockName=name, dimension=0, posX=x, posY=y, posZ=z))
        return data

    def tick(self, times=1, positions=(POS,)):
        for _ in range(times):
            self.server.Update()
            for p in positions:
                self.events["ServerBlockEntityTickEvent"](dict(blockName=self.blocks[p], dimension=0,
                                                               posX=p[0], posY=p[1], posZ=p[2]))

    def use_bucket(self, machine, slots):
        def write(items):
            for (_, index), value in items.items():
                slots[index] = deepcopy(value)
            return True

        def set_count(i, count):
            slots[i] = dict(slots[i], count=count) if count else None
            return True

        self.api.CreateItem = lambda _: SimpleNamespace(
            GetSelectSlotId=lambda: 0, GetPlayerItem=lambda area, slot, full: deepcopy(slots.get(slot)),
            SetPlayerAllItems=write, SetInvItemNum=set_count)
        self.server.machine_menus.can_use = lambda *args: True
        args = dict(blockName=machine.block, itemDict=slots[0], playerId="p", dimensionId=0, x=8, y=64, z=8)
        self.events["ServerBlockUseEvent"](args)
        self.assertTrue(args["cancel"])


class PowerTests(MachineWorld, unittest.TestCase):
    def alloy_receiver(self, pos):
        self.place("enderio:alloy_smelter", pos)
        self.slots[pos, 4] = stack("enderio:basic_capacitor")
        return self.iml.get_block_energy(0, pos, "up")

    def test_panel_powers_alloy_smelter_through_all_three_conduit_tiers(self):
        self.place(PANEL)
        pipes = [(9, 64, 8), (10, 64, 8), (11, 64, 8)]
        sink = self.alloy_receiver((12, 64, 8))
        for p, kind in zip(pipes, ("energy", "enhanced_energy", "ender_energy")):
            self.place("enderio:" + kind + "_conduit", p)
        self.tick(10)
        self.assertEqual(sink.get_energy_stored(), 40)
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 0)
        self.blocks.pop(pipes[1])
        self.events["BlockRemoveServerEvent"](dict(fullName="enderio:enhanced_energy_conduit",
                                                    dimension=0, x=10, y=64, z=8))
        self.tick(2)
        self.assertEqual(sink.get_energy_stored(), 40)
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 8)

    def test_panel_powers_directly_below_and_beside_and_retains_unaccepted_charge(self):
        self.place(FAST)
        bottom = self.alloy_receiver((8, 63, 8))
        side = self.alloy_receiver((9, 64, 8))
        self.tick()
        self.assertEqual([bottom.get_energy_stored(), side.get_energy_stored()], [8, 8])
        self.slots.clear()
        self.tick()
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 16)
        self.time = 18000
        self.tick()
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 16)

    def test_panel_array_and_soul_engine_share_a_conduit_without_duplicating_fe(self):
        self.place(PANEL)
        self.place("enderio:vibrant_photovoltaic_module", (8, 64, 9))
        self.place("enderio:energy_conduit", (9, 64, 8))
        engine_pos = (9, 64, 7)
        self.place(SOUL, engine_pos, energy=100)
        self.slots[engine_pos, 0] = stack("enderio:basic_capacitor")
        sink = self.alloy_receiver((10, 64, 8))
        self.tick(2, (POS, (8, 64, 9), engine_pos))
        self.assertEqual(sink.get_energy_stored(), 100 + (4 + 64) * 2)
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 0)
        self.assertEqual(self.iml.get_block_energy(0, engine_pos, "south").get_energy_stored(), 0)

    def test_array_mixed_tiers_charge_once_and_extract_shared_balance(self):
        other = (9, 64, 8)
        self.place(PANEL)
        self.place(FAST, other)
        self.tick(1, (POS, other))
        self.assertIsNone(self.iml.get_block_energy(0, POS, "up"))
        port = self.iml.get_block_energy(0, other, "down")
        self.assertEqual(port.get_max_energy_stored(), 20000)
        self.assertEqual(port.get_energy_stored(), 20)
        self.assertEqual(port.extract_energy(17, True), 17)
        self.assertEqual(port.extract_energy(17), 17)
        self.assertEqual(self.iml.get_block_energy(0, POS, "west").get_energy_stored(), 3)

    def test_overflow_only_credits_four_even_with_two_empty_neighbors(self):
        self.place(PANEL, energy=4000)
        self.place(PANEL, (9, 64, 8), soul="minecraft:phantom")
        self.place(PANEL, (10, 64, 8), soul="minecraft:phantom")
        self.tick()
        self.assertEqual(self.iml.get_block_energy(0, POS, "north").get_energy_stored(), 4004)

    def test_removing_bridge_separates_panels(self):
        other, bridge = (10, 64, 8), (9, 64, 8)
        self.place(PANEL)
        self.place(PANEL, bridge)
        self.place(PANEL, other)
        self.tick()
        self.blocks.pop(bridge)
        self.events["BlockRemoveServerEvent"](dict(fullName=PANEL, dimension=0, x=9, y=64, z=8))
        for pos in (POS, other):
            self.assertEqual(self.iml.get_block_energy(0, pos, "south").get_energy_stored(), 4)

    def test_solar_weather_and_phantom_curve(self):
        generation = self.server.solar.tick.__func__.__globals__["generation"]
        for t, night, sky, rain, thunder, boost, expected in (
            (900, False, True, False, False, False, 32), (6000, False, True, True, False, False, 45),
            (6000, False, True, True, True, False, 20), (18000, False, True, False, False, False, 0),
            (6000, True, True, False, False, False, 0), (18000, True, True, False, False, False, 64),
            (23000, True, True, False, False, False, 5), (18000, True, False, False, False, False, 0),
            (6000, True, False, False, False, True, 64)):
            self.assertEqual(generation(64, t, night, sky, rain, thunder, boost), expected)

    def test_roof_blocks_output_and_sunshine_bypasses_roof(self):
        data = self.place(PANEL)
        self.blocks[(8, 66, 8)] = "minecraft:stone"
        self.tick()
        self.assertEqual(data[PANEL].get("energy", 0), 0)
        self.blocks[(9, 64, 8)] = "enderio:fluid_liquid_sunshine_still"
        self.tick(20)
        self.assertGreater(data[PANEL]["energy"], 0)

    def test_reframing_recreated_entity_recovers_charge_and_binding(self):
        data = self.place(PANEL, energy=287, soul="minecraft:phantom")
        data["enderio:power_item"] = "saved"
        self.place(PANEL, (9, 64, 8))
        self.world.GetBlockStates = lambda p, d: {"enderio:join_e": False}
        replacement = Refuse()

        def recreate(pos, states, dim):
            self.assertTrue(states["enderio:join_e"])
            self.world.block_entities[dim, pos] = replacement
            return True

        self.world.SetBlockStates = recreate
        self.tick()
        self.assertIn((0, POS), self.server.power_placement.retry)
        self.assertEqual(self.iml.get_block_energy(0, POS, "north").get_energy_stored(), 0)
        replacement.rejecting = False
        self.tick()
        self.assertEqual(replacement[PANEL], dict(energy=287, soul="minecraft:phantom"))
        self.assertEqual(replacement["enderio:power_item"], "saved")
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 291)

    def test_panel_frames_hide_only_matching_inner_edges_and_corners(self):
        borders = self.server.solar.find.__func__.__globals__["borders"]
        model = json.loads((RESOURCES / "models/blocks/photovoltaic_module.geo.json").read_bytes())
        offsets = {}
        for bone in model["minecraft:geometry"][0]["bones"]:
            if bone["name"] == "base":
                continue
            cube, = bone["cubes"]
            x, _, z = cube["origin"]
            w, h, d = cube["size"]
            # Bedrock geometry has local +X to the west. Check the visible
            # physical segment against world positions, not just bone names.
            offsets[bone["name"]] = ((-2*x-w)//15, (2*z+d)//15)
        self.assertEqual(len(set(offsets.values())), 8)
        for name in (PANEL, FAST, "enderio:vibrant_photovoltaic_module"):
            path = BLOCK_FILES[name.split(":")[1]]
            model = json.loads(path.read_bytes())["minecraft:block"]["components"]["minecraft:geometry"]
            self.assertEqual(model["bone_visibility"],
                             {k: "!query.block_state('enderio:join_%s')" % k for k in offsets})
        for mask in range(256):
            matching = {v for i, v in enumerate(offsets.values()) if mask & (1 << i)}
            blocks = {(x, 0, z): PANEL if (x, z) in matching else FAST for x, z in offsets.values()}
            state = borders((0, 0, 0), PANEL, blocks)
            for key, (x, z) in offsets.items():
                neighbors = {(x, z), (x, 0), (0, z)} - {(0, 0)}
                self.assertEqual(state["enderio:join_" + key], neighbors <= matching, (mask, key))

    def test_short_receiver_write_refunds_balance(self):
        self.place(FAST)
        target = Storage(100, 100, 0, BlockEntityData(), "fe")
        original = target.receive_energy
        target.receive_energy = lambda amount, simulate=False: original(amount if simulate else 3, simulate)
        self.blocks[8, 63, 8] = "test:receiver"
        self.iml.register_block("test:receiver", lambda dim, pos, side: target if side == "up" else None)
        self.tick()
        self.assertEqual(target.get_energy_stored(), 3)
        self.assertEqual(self.iml.get_block_energy(0, POS, "down").get_energy_stored(), 13)

    def test_each_fuel_wrong_fluid_simulation_and_first_cycle(self):
        self.assertEqual(len(self.engine.fuels), 6)
        for entity, row in self.engine.fuels.items():
            with self.subTest(entity=entity):
                data = self.place(SOUL, soul=entity)
                self.slots[POS, 0] = stack("enderio:basic_capacitor")
                port = self.iml.get_block_fluid_handler(0, POS, "up")
                self.assertEqual(port.fill(self.iml.create_fluid_stack(WATER, 1000)), 0)
                fuel = self.iml.create_fluid_stack(row["fluid"].lstrip("#"), 3000)
                self.assertEqual(port.fill(fuel, True), 2000)
                self.assertNotIn("input_mb", data[SOUL])
                self.assertEqual(port.fill(fuel), 2000)
                self.tick(row["tick/mb"])
                self.assertEqual(data[SOUL]["input_mb"], 2000)
                self.tick()
                self.assertEqual(data[SOUL]["input_mb"], 1999)
                self.assertEqual(data[SOUL]["energy"], row["power/mb"])

    def test_blaze_capacitor_first_payment_and_capacity(self):
        for name, ticks, capacity in (("basic", 19, 100000), ("double_layer", 10, 400000), ("octadic", 7, 900000)):
            with self.subTest(capacitor=name):
                data = self.place(SOUL, soul="minecraft:blaze", input=LAVA, input_mb=100)
                self.slots[POS, 0] = stack("enderio:" + name + "_capacitor")
                port = self.iml.get_block_energy(0, POS, "north")
                self.assertEqual(port.get_max_energy_stored(), capacity)
                self.tick(ticks - 1)
                self.assertEqual(port.get_energy_stored(), 0)
                self.tick()
                self.assertEqual((port.get_energy_stored(), data[SOUL]["input_mb"]), (800, 99))

    def test_engine_blocks_wrong_soul_full_and_disabled(self):
        data = self.place(SOUL)
        port = self.iml.get_block_fluid_handler(0, POS, "up")
        self.assertEqual(port.fill(self.iml.create_fluid_stack(LAVA, 1000)), 0)
        data[SOUL].update(soul="minecraft:blaze", input=LAVA, input_mb=100, burned=18)
        self.tick()
        self.slots[POS, 0] = stack("enderio:basic_capacitor")
        data[SOUL].update(energy=99201)
        self.tick()
        data[SOUL].update(energy=0, redstone="never_active")
        self.tick()
        self.assertEqual(data[SOUL]["input_mb"], 100)

    def test_engine_failed_commit_retains_fuel_then_retries(self):
        self.place(SOUL)
        data = Refuse({SOUL: dict(soul="minecraft:blaze", input=LAVA, input_mb=9, burned=18, energy=0)})
        self.world.block_entities[0, POS] = data
        self.slots[POS, 0] = stack("enderio:octadic_capacitor")
        self.tick()
        self.assertEqual((data[SOUL]["input_mb"], data[SOUL]["energy"]), (9, 0))
        data.rejecting = False
        self.tick()
        self.assertEqual((data[SOUL]["input_mb"], data[SOUL]["energy"]), (8, 800))

    def test_engine_bucket_rollback_and_round_trip(self):
        self.place(SOUL)
        data = Refuse({SOUL: dict(soul="minecraft:blaze")})
        self.world.block_entities[0, POS] = data
        slots = {0: stack("minecraft:lava_bucket")}
        self.use_bucket(self.engine, slots)
        self.assertEqual(slots[0], stack("minecraft:lava_bucket"))
        self.assertNotIn("input_mb", data[SOUL])
        data.rejecting = False
        self.use_bucket(self.engine, slots)
        self.assertEqual(slots[0], stack("minecraft:bucket"))
        self.assertEqual(data[SOUL]["input_mb"], 1000)
        self.use_bucket(self.engine, slots)
        self.assertEqual(slots[0], stack("minecraft:lava_bucket"))
        self.assertEqual(data[SOUL]["input_mb"], 0)

    def test_vat_output_buckets_do_not_merge_or_draw_partial_batches(self):
        data = self.place(VAT, input=WATER, input_mb=2000, output=FOOD, output_mb=1250)
        filled = stack("enderio:nutrient_distillation_bucket")
        slots = {0: stack("minecraft:bucket", 3), 1: filled}
        self.use_bucket(self.vat, slots)
        self.use_bucket(self.vat, slots)
        self.assertEqual(slots, {0: stack("minecraft:bucket", 2), 1: filled, 2: filled})
        self.assertEqual((data[VAT]["output_mb"], data[VAT]["input_mb"]), (250, 2000))

    def test_vat_stays_in_motion_with_uneven_menu_intervals(self):
        self.place(VAT, input=WATER, input_mb=1000)
        self.slots[POS, 0] = stack("minecraft:wheat")
        self.slots[POS, 1] = stack("minecraft:beef")
        menus = self.server.machine_menus
        menus.can_use = lambda *args: True
        menus.open(self.vat, "p", 0, POS)
        opening = self.server.messages[-1][2]
        menus.on_action(dict(__id__="p", option="ready", session=opening["session"]))
        node, client, api = make_client_screen()
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api), patch("time.time") as clock:
            view = importlib.import_module("EnderIOScripts.power.client").VatView(client, "")
            view.on_state(opening)
            view.panel = view.create_panel(node, "", view.request)
            clips = [view.panel.get(path).asImage().SetSpriteClipRatio for path in ("/progress", "/flame")]
            # 30 script updates, 20 block ticks and 60 render frames per second.
            # Full menu snapshots alone are 150 ms and 250 ms apart in alternation.
            for frame in range(540):
                clock.return_value = 10 + frame / 60
                if frame % 3 == 0:
                    self.server.machine_clock = frame // 2
                    self.server.messages.clear()
                    self.vat.on_tick(dict(blockName=VAT, dimension=0, posX=8, posY=64, posZ=8))
                    for _, event, state in self.server.messages:
                        if event == "MachineMenuState":
                            view.on_state(state)
                view.panel.render_progress()
                if frame >= 60:
                    expected = (frame / 3 + 1 - 4) / 200
                    for clip in clips:
                        self.assertAlmostEqual(1.0 - clip.call_args.args[0], expected)
            self.tick(20)
            complete = [s for _, event, s in self.server.messages if event == "MachineMenuState" and s.get("completed")]
            self.assertEqual([s["progress"] for s in complete], [1.0])
            self.assertEqual(complete[0]["input_mb"], 0)

    def test_vat_water_to_engine_through_iml(self):
        data = self.place(VAT)
        self.slots[POS, 0] = stack("minecraft:wheat", 2)
        self.slots[POS, 1] = stack("minecraft:beef", 2)
        vat = self.iml.get_block_fluid_handler(0, POS, "up")
        self.assertEqual(vat.fill(self.iml.create_fluid_stack(WATER, 1000)), 1000)
        self.tick(199)
        self.assertEqual(data[VAT]["input_mb"], 1000)
        self.tick()
        self.assertEqual(self.slots[POS, 0]["count"], 1)
        self.assertEqual(vat.get_fluid_in_tank(1).fluid_id, FOOD)
        self.assertEqual(vat.get_fluid_in_tank(1).amount, 250)
        other = (9, 64, 8)
        engine = self.place(SOUL, other, soul="minecraft:zombie")
        self.slots[other, 0] = stack("enderio:basic_capacitor")
        port = self.iml.get_block_fluid_handler(0, other, "east")
        result = self.iml.try_fluid_transfer(vat, port, self.iml.create_fluid_stack(FOOD, 250))
        self.assertEqual(result.moved.amount, 250)
        self.tick(19, (other,))
        self.assertEqual((engine[SOUL]["energy"], engine[SOUL]["input_mb"]), (1000, 249))

    def test_vat_push_to_neighbor_respects_disabled_face_and_available_space(self):
        data = self.place(VAT, faces={"east": "push"}, output=FOOD, output_mb=1500)
        other = (9, 64, 8)
        engine = self.place(SOUL, other, soul="minecraft:zombie", input=FOOD, input_mb=1800,
                            faces={"west": "disable"})
        self.server.conduits.fluid.tick()
        self.tick(20)
        self.assertEqual(data[VAT]["output_mb"], 1500)
        engine[SOUL]["faces"] = {}
        self.tick(20)
        self.assertEqual((data[VAT]["output_mb"], engine[SOUL]["input_mb"]), (1300, 2000))

    def test_vat_short_write_resumes_once_and_locks_fluids(self):
        data = self.place(VAT, input=WATER, input_mb=1000)
        self.slots[POS, 0] = stack("minecraft:wheat_seeds")
        self.slots[POS, 1] = stack("minecraft:sugar_cane")
        self.vat.items.SpawnItemToContainer = lambda s, i, p, d: i == 0 and self.write(s, i, p, d)
        self.tick(200)
        self.assertIn("delivery", data[VAT])
        self.assertEqual(data[VAT]["input_mb"], 1000)
        port = self.iml.get_block_fluid_handler(0, POS, "north")
        self.assertEqual(port.fill(self.iml.create_fluid_stack(WATER, 50)), 0)
        self.vat.items.SpawnItemToContainer = self.write
        self.tick()
        self.assertEqual(data[VAT]["output_mb"], 125)
        self.assertNotIn("delivery", data[VAT])
        self.assertIsNone(self.slots[POS, 1])

    def test_vat_recipe_quantity_and_order(self):
        for row in self.vat.ferment.rows:
            a, b = [stack(next(iter(self.vat.ferment.tags[row[k]]))) for k in ("left_reagent", "right_reagent")]
            fluid = row["input"].get("fluid") or row["input"]["tag"]
            for pair in ((a, b), (b, a)):
                result = self.vat.ferment.match(pair, fluid)
                self.assertEqual(result["product"], row["output"]["id"])
        result = self.vat.ferment.match([stack("minecraft:redstone"), stack("minecraft:gunpowder")],
                                        "enderio:fluid_hootch_still")
        self.assertEqual(result["amount"], 250)

    def test_harvest_replacement_keeps_binding_and_energy(self):
        soul = self.server.souls.by_entity["minecraft:phantom"]
        hand = self.server.souls.bind_soul(stack(PANEL), soul)
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *args: hand)
        event = dict(fullName=PANEL, dimensionId=0, x=8, y=64, z=8, playerId="p", entityId="p", face=1)
        self.events["ServerEntityTryPlaceBlockEvent"](event)
        data = self.place(PANEL)
        self.assertEqual(data[PANEL]["soul"], "minecraft:phantom")
        data[PANEL]["energy"] = 288
        self.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertFalse(event["spawnResources"])
        self.server.CreateEngineItemEntity.assert_not_called()
        self.events["DestroyBlockEvent"](event)
        self.events["DestroyBlockEvent"](event)
        self.server.CreateEngineItemEntity.assert_called_once()
        hand = self.server.CreateEngineItemEntity.call_args[0][0]
        self.assertEqual(self.server.souls.get_bound_soul(hand), soul)
        self.events["ServerEntityTryPlaceBlockEvent"](event)
        data = self.place(PANEL)
        self.assertEqual(data[PANEL]["energy"], 288)

    def test_menu_draws_both_screens_desktop_and_touch(self):
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            with client_modules(api):
                views = importlib.import_module("EnderIOScripts.power.client")
                for machine, view_type in ((self.engine, views.SoulEngineView), (self.vat, views.VatView)):
                    view = view_type(client, "")
                    panel = view.create_panel(node, "", view.request)
                    snap = machine.snapshot(dict(redstone="always_active", energy=0, faces={},
                                                 input=LAVA, input_mb=750, soul="minecraft:blaze"),
                                            1, "active", "north")
                    panel.draw(dict(snap, position=POS))
                    panel.animate(snap, 10)
                    self.assertIn("750", panel.tip_content("input")[0])
                    self.assertEqual(machine.screen, view.screen)
                    self.assertEqual(panel.tip_content("status"), ("工作中",))

    def test_vat_status_and_percentage_do_not_cover_the_heater(self):
        ui = json.loads((RESOURCES / "ui/enderio_vat.json").read_bytes())
        panel = next(row["panel"] for row in ui["layout"]["controls"] if "panel" in row)
        parts = {k.split("@")[0]: v for row in panel["controls"] for k, v in row.items()}
        self.assertNotIn("amount", parts)
        self.assertEqual(parts["cover"]["uv"], [0, 228])
        self.assertEqual(parts["cover"]["uv_size"], [26, 28])
        for prop in ("size", "offset"):
            self.assertEqual(parts["progress"][prop], parts["cover"][prop])
        self.assertEqual(parts["flame"]["uv"], [176, 0])
        self.assertEqual(parts["flame"]["offset"], [82, 64])
        self.assertEqual(parts["flame"]["size"], [14, 14])
        for name in ("progress", "flame"):
            self.assertFalse(parts[name]["clip_pixelperfect"])
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            with client_modules(api):
                views = importlib.import_module("EnderIOScripts.power.client")
                view = views.VatView(client, "")
                menu = view.create_panel(node, "", view.request)
                state = dict(redstone="always_active", energy=0, faces={}, input=WATER, input_mb=0)
                menu.draw(dict(self.vat.snapshot(state, 0, "fluid", "north"), position=POS))
                trigger = menu.get("/progress_hit")
                trigger.GetGlobalPosition.return_value = (76, 34)
                trigger.GetSize.return_value = (26, 44)
                button = trigger.asButton()
                event = button.SetButtonTouchUpCallback if platform else button.SetButtonHoverInCallback
                event.call_args.args[0]({})
                self.assertEqual(menu.tip_lines, ("缺少合适的液体",))
                state.update(input_mb=1000, task=dict(progress=25, recipe=dict(ticks=100)))
                menu.draw(dict(self.vat.snapshot(state, 0, "active", "north"), position=POS))
                self.assertEqual(menu.tip_lines, ("发酵进度 25％",))
                for image in ("/progress", "/flame"):
                    menu.get(image).asImage().SetSpriteClipRatio.assert_called_with(0.75)
                state["input_mb"] = 0
                menu.draw(dict(self.vat.snapshot(state, 0, "fluid", "north"), position=POS))
                for image in ("/progress", "/flame"):
                    menu.get(image).asImage().SetSpriteClipRatio.assert_called_with(1.0)
                self.assertNotIn("/panel/amount", node.controls)

    def test_soul_engine_capacitor_change_does_not_display_overfilled_energy(self):
        node, client, api = make_client_screen()
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api):
            views = importlib.import_module("EnderIOScripts.power.client")
            view = views.SoulEngineView(client, "")
            panel = view.create_panel(node, "", view.request)
            state = dict(redstone="always_active", energy=150000, faces={}, soul="minecraft:blaze")
            panel.draw(dict(self.engine.snapshot(state, 0, "capacitor", "north"), position=POS))
            energy = panel.get("/energy").asImage()
            energy.SetSpriteClipRatio.assert_called_with(1.0)
            self.assertEqual(panel.tip_content("energy")[0], "缺少电容")
            panel.draw(dict(self.engine.snapshot(state, 1, "full", "north"), position=POS))
            energy.SetSpriteClipRatio.assert_called_with(0.0)
            self.assertEqual(panel.tip_content("energy"), ("100,000/100,000 µI",))
            panel.draw(dict(self.engine.snapshot(state, 2, "fluid", "north"), position=POS))
            self.assertEqual(panel.tip_content("energy"), ("150,000/400,000 µI",))

    def test_native_ids_and_assets(self):
        for name in (PANEL, FAST, "enderio:vibrant_photovoltaic_module", VAT, SOUL):
            short = name.split(":")[1]
            self.assertNotIn(short, ITEM_FILES)
            self.assertFalse((RESOURCES / "netease_items_res" / (short + ".json")).exists())
            block = json.loads(BLOCK_FILES[short].read_bytes())["minecraft:block"]
            self.assertEqual(block["description"]["identifier"], name)
            self.assertTrue(block["components"]["netease:block_entity"]["tick"])
            if name in (VAT, SOUL):
                data = block["components"]["netease:block_container"]
                self.assertEqual(data["screen_name"], self.server.machines[name].screen)
                self.assertEqual(data["container_size"], 2 if name == VAT else 1)
