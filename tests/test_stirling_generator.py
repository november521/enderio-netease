from copy import deepcopy
import importlib
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR, BLOCK_FILES, RESOURCES
from server_fixture import BLOCK_ID, BlockEntityData, Engine, Storage, chunk_entry


BLOCK = "enderio:stirling_generator"
CAPACITOR = {"newItemName": "enderio:basic_capacitor", "count": 1}
DOUBLE_LAYER = {"newItemName": "enderio:double_layer_capacitor", "count": 1}
OCTADIC = {"newItemName": "enderio:octadic_capacitor", "count": 1}
COAL = {"newItemName": "minecraft:coal", "count": 1}
POSITION = (8, 64, 8)


class StirlingGeneratorTest(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            self.machine = importlib.import_module("EnderIOScripts.stirling.machine")
            self.io_config = importlib.import_module("EnderIOScripts.machines.io_config")
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.engine.create_storage = Storage
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.generator = self.server.stirling
        self.engine.register_block.assert_any_call(BLOCK, self.generator.energy_port)
        self.engine.register_block_capability.assert_any_call(BLOCK, "item", self.generator.item_port)
        self.data = BlockEntityData()
        self.engine.block_entities[(0, POSITION)] = self.data
        original_get = self.engine.GetBlockNew
        self.engine.GetBlockNew = lambda pos, dim: {"name": BLOCK} if (dim, pos) == (0, POSITION) else original_get(pos, dim)
        self.states = {"enderio:active": False, "minecraft:cardinal_direction": "west"}
        self.engine.GetBlockStates = Mock(side_effect=lambda *_: dict(self.states))
        self.engine.SetBlockStates = Mock(side_effect=lambda pos, states, dim: self.states.update(states))
        self.slots = [None, None]
        self.generator.items.GetContainerItem = Mock(side_effect=lambda pos, slot, dim, full: deepcopy(self.slots[slot]))
        self.generator.items.SpawnItemToContainer = Mock(side_effect=self.write_slot)
        self.generator.items.GetItemBasicInfo = Mock(return_value={"maxStackSize": 64})
        self.engine.get_block_energy = Mock(return_value=None)

    def tearDown(self):
        self.server.Destroy()

    def write_slot(self, stack, slot, pos, dim):
        self.slots[slot] = deepcopy(stack) if stack.get("count") else None
        return True

    def tick(self):
        self.server.Update()
        x, y, z = POSITION
        self.server.events["ServerBlockEntityTickEvent"](dict(blockName=BLOCK, dimension=0, posX=x, posY=y, posZ=z))

    def test_dead_bush_from_alloy_smelter_and_rejected_fuel_debit(self):
        self.slots[:] = [dict(newItemName="minecraft:deadbush", count=1), CAPACITOR]
        with patch.object(self.generator.items, "SpawnItemToContainer", return_value=True):
            self.tick()
        self.assertFalse(self.states["enderio:active"])
        self.assertEqual(self.slots[0]["count"], 1)
        self.tick()
        self.assertEqual(self.data[BLOCK]["burn_time"], 37)
        self.assertFalse(self.slots[0])

    def test_one_coal_and_menu_stats_for_each_capacitor(self):
        self.server.events["ServerBlockUseEvent"](dict(
            blockName=BLOCK, playerId="player", dimensionId=0, x=8, y=64, z=8))
        session = self.server.messages[-1][2]["session"]
        self.server.events["MachineMenuAction"](dict(__id__="player", session=session, option="ready"))
        for capacitor, rate, capacity, efficiency, duration, total in (
                (CAPACITOR, 40, 64000, 100, 600, 24000),
                (DOUBLE_LAYER, 80, 256000, 120, 720, 57600),
                (OCTADIC, 120, 576000, 140, 840, 100800)):
            with self.subTest(capacitor=capacitor):
                self.data.clear()
                self.slots[:] = [COAL, capacitor]
                self.tick()
                self.assertTrue(self.states["enderio:active"])
                self.assertEqual(self.states["minecraft:cardinal_direction"], "west")
                self.assertIsNone(self.slots[0])
                self.assertEqual(self.data[self.machine.DATA_KEY]["burn_time"], duration)
                for _ in range(4):
                    self.tick()
                menu = next(msg for _, event, msg in reversed(self.server.messages) if event == "MachineMenuState")
                self.assertIs(menu["installed"], True)
                self.assertEqual((menu["generation"], menu["capacity"], menu["efficiency"]), (rate, capacity, efficiency))
                self.assertEqual(self.generator.stored(self.data), 4 * rate)
                port = self.generator.energy_port(0, POSITION, "north")
                self.assertEqual(port.get_max_energy_stored(), capacity)
                for _ in range(duration - 4):
                    self.tick()
                self.assertEqual(port.get_energy_stored(), total)
                self.assertEqual(self.data[self.machine.DATA_KEY]["burn_time"], 0)
                self.assertEqual(self.slots[1], capacitor)

    def test_upgrade_during_an_existing_burn_uses_new_rate_until_next_ignition(self):
        self.data[self.machine.DATA_KEY] = {"burn_time": 2, "burn_duration": 600}
        self.data[self.machine.ENERGY_KEY] = 64000
        self.slots[:] = [COAL, OCTADIC]
        self.tick()
        state = self.data[self.machine.DATA_KEY]
        self.assertEqual((state["burn_time"], state["burn_duration"]), (1, 600))
        self.assertEqual(self.generator.stored(self.data), 64120)
        self.assertEqual(self.slots[0], COAL)
        self.tick()
        self.assertEqual(self.data[self.machine.DATA_KEY]["burn_time"], 840)
        self.assertIsNone(self.slots[0])

    def test_downgrade_and_removal_preserve_charge_and_upgraded_output_can_export_it(self):
        self.data[self.machine.ENERGY_KEY] = 180000
        self.slots[1] = CAPACITOR
        port = self.generator.energy_port(0, POSITION, "east")
        self.assertEqual(port.get_energy_stored(), 64000)
        self.assertEqual(port.extract_energy(1000, simulate=True), 1000)
        self.assertEqual(self.generator.stored(self.data), 180000)
        self.assertEqual(port.extract_energy(1000), 1000)
        self.slots[1] = None
        self.tick()
        self.assertEqual(self.generator.energy_port(0, POSITION, "east").extract_energy(1000), 0)
        self.assertEqual(self.generator.stored(self.data), 179000)
        self.slots[1] = DOUBLE_LAYER
        east = Storage(256000, 256000, 0, BlockEntityData(), "energy")
        target = (9, 64, 8)
        original_get = self.engine.GetBlockNew
        self.engine.GetBlockNew = lambda pos, dim: {"name": "test:receiver"} if pos == target else original_get(pos, dim)
        self.engine.get_block_energy.side_effect = lambda dim, pos, face: east if pos == target else None
        self.tick()
        self.assertEqual(east.get_energy_stored(), 179000)
        self.assertEqual(self.generator.stored(self.data), 0)

    def test_full_buffer_and_redstone_gate_ignition_and_capacitor_removal_preserves_balance(self):
        self.slots[:] = [dict(COAL, count=3), None]
        self.tick()
        self.assertEqual(self.slots[0]["count"], 3)
        self.slots[1] = CAPACITOR
        self.data[self.machine.ENERGY_KEY] = 64000
        self.tick()
        self.assertEqual(self.slots[0]["count"], 3)
        self.data[self.machine.ENERGY_KEY] = 0
        self.tick()
        self.assertEqual(self.slots[0]["count"], 2)
        self.data[self.machine.DATA_KEY]["redstone"] = "never_active"
        self.tick()
        self.assertEqual(self.generator.stored(self.data), 40)
        self.slots[1] = None
        self.tick()
        self.assertEqual(self.generator.stored(self.data), 40)
        self.assertEqual(self.data[self.machine.DATA_KEY]["burn_time"], 598)
        self.assertEqual(self.generator.energy_port(0, POSITION, "north").extract_energy(40), 0)
        self.slots[1] = CAPACITOR
        for _ in range(598):
            self.tick()
        self.assertEqual(self.slots[0]["count"], 2)
        self.assertEqual(self.generator.stored(self.data), 23960)

    def test_neighbor_ports_receive_only_available_energy_and_respect_disabled_side(self):
        east = Storage(5, 5, 0, BlockEntityData(), "energy")
        west = Storage(200, 200, 0, BlockEntityData(), "energy")
        north = Storage(200, 200, 0, BlockEntityData(), "energy")
        targets = {(9, 64, 8): east, (7, 64, 8): west, (8, 64, 7): north}
        original_get = self.engine.GetBlockNew
        self.engine.GetBlockNew = lambda pos, dim: {"name": "test:receiver"} if pos in targets else original_get(pos, dim)
        self.engine.get_block_energy.side_effect = lambda dim, pos, face: targets.get(pos)
        self.data[self.machine.ENERGY_KEY] = 60
        self.data[self.machine.DATA_KEY] = {"faces": {"west": "disable", "north": "pull"}}
        self.slots[1] = CAPACITOR
        self.tick()
        self.assertEqual((east.get_energy_stored(), west.get_energy_stored(), north.get_energy_stored()), (5, 0, 30))
        self.assertEqual(self.generator.stored(self.data), 25)
        self.assertIsNone(self.generator.energy_port(0, POSITION, "west"))
        self.assertIsNone(self.generator.energy_port(1, POSITION, "north"))

    def test_native_put_checks_the_block_once_and_leaves_the_write_to_the_engine(self):
        args = dict(collectionType="netease_container", collectionIndex=0, playerId="player",
                    x=8, y=64, z=8, itemDict=COAL)
        with patch.object(self.engine, "GetBlockNew", wraps=self.engine.GetBlockNew) as lookup:
            self.server.events["PlayerTryPutCustomContainerItemServerEvent"](args)
            lookup.assert_called_once_with(POSITION, 0)
        self.assertFalse(args.get("cancel"))
        self.generator.items.SpawnItemToContainer.assert_not_called()

    def test_effects_share_a_lazy_player_sample_until_the_next_second(self):
        with patch.object(self.server.factory, "GetPlayerList", return_value=["player"]) as players:
            for _ in range(20):
                self.server.Update()
            players.assert_not_called()
            self.generator.emit(0, POSITION, {})
            self.server.alloy.emit(0, POSITION, {})
            players.assert_called_once()
            self.assertEqual([m[1] for m in self.server.messages], [self.generator.effect, self.server.alloy.effect])
            self.engine.player_feet = (256, 64, 256)
            for _ in range(20):
                self.server.Update()
            self.generator.emit(0, POSITION, {})
            self.assertEqual(players.call_count, 2)
            self.assertEqual(len(self.server.messages), 2)

    def test_native_slot_filter_and_automation_have_same_fuel_rule(self):
        self.slots[1] = CAPACITOR
        port = self.generator.item_port(0, POSITION, "north")
        self.assertEqual(port.get_slots(), (0,))
        self.assertEqual(port.insert(0, CAPACITOR), CAPACITOR)
        self.assertEqual(port.insert(1, COAL), COAL)
        self.assertIsNone(port.insert(0, COAL, simulate=True))
        self.assertIsNone(self.slots[0])
        self.assertIsNone(port.insert(0, COAL))
        self.assertEqual(self.slots[0], COAL)
        self.assertIsNone(port.extract(0, 1))
        args = dict(collectionType="netease_container", collectionIndex=1, playerId="player",
                    x=8, y=64, z=8, itemDict=dict(CAPACITOR, count=2))
        self.server.events["PlayerTryPutCustomContainerItemServerEvent"](args)
        self.assertTrue(args["cancel"])
        lava = dict(args, collectionIndex=0, itemDict={"newItemName": "minecraft:lava_bucket", "count": 1}, cancel=False)
        self.server.events["PlayerTryAddCustomContainerItemServerEvent"](lava)
        self.assertTrue(lava["cancel"])

    def test_capacitor_slot_accepts_one_native_item_before_the_move(self):
        stack = dict(CAPACITOR, extraId="capacitor-instance")
        args = dict(collectionType="netease_container", collectionIndex=1, playerId="player",
                    x=8, y=64, z=8)
        for event in ("PlayerTryPutCustomContainerItemServerEvent", "PlayerTryAddCustomContainerItemServerEvent"):
            for item, rejected in ((stack, False), (DOUBLE_LAYER, False), (OCTADIC, False),
                                   (dict(OCTADIC, count=64), True), (COAL, True)):
                with self.subTest(event=event, item=item):
                    offered = dict(args, itemDict=item)
                    self.server.events[event](offered)
                    self.assertEqual(offered.get("cancel", False), rejected)
                    self.assertEqual(offered["itemDict"], item)
        self.slots[1] = stack
        self.tick()
        self.assertEqual(self.generator.energy_port(0, POSITION, "north").get_max_energy_stored(), 64000)
        for event in ("PlayerTryPutCustomContainerItemServerEvent", "PlayerTryAddCustomContainerItemServerEvent"):
            occupied = dict(args, itemDict=CAPACITOR)
            self.server.events[event](occupied)
            self.assertTrue(occupied["cancel"])
        self.assertEqual(self.slots[1], stack)
        self.generator.items.SpawnItemToContainer.assert_not_called()

    def test_capacitor_uses_the_same_native_one_item_action_in_both_layouts(self):
        ui = json.loads((RESOURCES / "ui/enderio_stirling.json").read_text())
        machine_ui = json.loads((RESOURCES / "ui/enderio_machine.json").read_text())
        slot = machine_ui["slot"]
        for entry in slot["controls"]:
            control, = entry.values()
            self.assertEqual(control["$button_ref"], "$slot_button")
            self.assertEqual(control["collection_index"], "$slot")
        panel = next(entry["panel"]["controls"] for entry in ui["layout"]["controls"] if "panel" in entry)
        slots = {name: definition for child in panel for name, definition in child.items()
                 if name.endswith("@enderio_machine.slot")}
        button = "capacitor_slot_button"
        self.assertNotIn("$slot_button", slots["fuel@enderio_machine.slot"])
        self.assertEqual(slots["capacitor@enderio_machine.slot"]["$slot_button"],
                         "enderio_machine." + button)
        mappings = machine_ui[button + "@common.container_slot_button_prototype"]["button_mappings"]
        actions = {entry.get("from_button_id"): entry["to_button_id"] for entry in mappings}
        for button_id in ("button.menu_select", "button.menu_secondary_select", "button.controller_select"):
            self.assertEqual(actions[button_id], "button.container_take_half_place_one")
        self.assertNotIn("button.container_take_all_place_all", actions.values())

    def test_state_edit_is_bound_to_server_selected_machine_and_requires_ready(self):
        self.server.events["ServerBlockUseEvent"](dict(
            blockName=BLOCK, playerId="player", dimensionId=0, x=8, y=64, z=8))
        _, event, opened = self.server.messages[-1]
        self.assertEqual(event, "MachineMenuState")
        self.assertEqual(opened["position"], POSITION)
        self.assertEqual(opened["screen"], "enderio_stirling.stirling_generator_screen")
        session = opened["session"]
        action = self.server.events["MachineMenuAction"]
        edit = dict(__id__="player", session=session, option="cycle_io", position=list(POSITION), face="west")
        action(edit)
        self.assertIsNone(self.data[self.machine.DATA_KEY])
        action(dict(__id__="player", session=session, option="ready"))
        for invalid in ({"__id__": "other"}, {"session": session + 1}, {"position": [9, 64, 8]},
                        {"position": None}, {"face": "northwest"}):
            action(dict(edit, **invalid))
        self.assertIsNone(self.data[self.machine.DATA_KEY])

        existing = {"redstone": "never_active", "burn_time": 4, "faces": {"north": "pull"}}
        self.data[self.machine.DATA_KEY] = existing
        action(edit)
        expected = dict(existing, faces={"north": "pull", "west": "push"})
        self.assertEqual(self.data[self.machine.DATA_KEY], expected)
        self.assertEqual(existing["faces"], {"north": "pull"})
        for _ in range(4):
            self.tick()
        self.assertEqual(self.server.messages[-1][2]["faces"], expected["faces"])
        self.assertIsNone(self.generator.item_port(0, POSITION, "west"))
        self.assertIsNotNone(self.generator.item_port(0, POSITION, "north"))

        self.engine.player_dimension = 1
        action(edit)
        self.assertTrue(self.server.messages[-1][2]["closed"])
        self.assertEqual(self.data[self.machine.DATA_KEY]["faces"], expected["faces"])

    def test_machine_menu_routes_a_second_machine_with_its_own_io_modes(self):
        position = (9, 64, 8)
        data = BlockEntityData()
        machine = SimpleNamespace(
            screen="test.second_machine",
            data_at=lambda dim, pos: data if dim == 0 and pos == position else None,
            io_config=self.io_config.IOConfig(
                "test:state", supports_mode=lambda face, mode: face == "north" and mode in ("both", "disable")
            ),
        )
        menus = self.server.machine_menus
        menus.open(machine, "player", 0, position)
        session = self.server.messages[-1][2]["session"]
        action = self.server.events["MachineMenuAction"]
        action(dict(__id__="player", session=session, option="ready"))
        edit = dict(__id__="player", session=session, option="cycle_io", position=list(position))
        action(dict(edit, face="east"))
        self.assertIsNone(data["test:state"])
        for mode in ("both", "disable", "both"):
            action(dict(edit, face="north"))
            self.assertEqual(data["test:state"]["faces"], {"north": mode})
        self.assertIsNone(self.data[self.machine.DATA_KEY])
        menus.sync(machine, 0, position, lambda: data["test:state"])
        self.assertEqual(self.server.messages[-1], ("player", "MachineMenuState", {
            "screen": "test.second_machine", "session": session, "position": position, "faces": {"north": "both"},
        }))
        self.server.events["BlockRemoveServerEvent"](
            dict(fullName="test:second_machine", dimension=0, x=position[0], y=position[1], z=position[2]))
        self.assertTrue(self.server.messages[-1][2]["closed"])
        action(dict(edit, face="north"))
        self.assertEqual(data["test:state"]["faces"], {"north": "both"})

    def test_redstone_mode_selection_gates_new_fuel(self):
        self.server.events["ServerBlockUseEvent"](dict(
            blockName=BLOCK, playerId="player", dimensionId=0, x=8, y=64, z=8))
        session = self.server.messages[-1][2]["session"]
        action = self.server.events["MachineMenuAction"]
        action(dict(__id__="player", session=session, option="ready"))
        for mode, burns in (("active_with_signal", (False, True)), ("active_without_signal", (True, False)),
                            ("never_active", (False, False)), ("always_active", (True, True))):
            action(dict(__id__="player", session=session, option="redstone", value=mode))
            self.assertEqual(self.data[self.machine.DATA_KEY]["redstone"], mode)
            for signal, should_burn in zip((False, True), burns):
                with self.subTest(mode=mode, signal=signal):
                    state = self.data[self.machine.DATA_KEY]
                    self.data[self.machine.DATA_KEY] = dict(state, burn_time=0)
                    self.slots[:] = [COAL, CAPACITOR]
                    with patch.object(self.server, "has_redstone_signal", return_value=signal):
                        self.tick()
                    self.assertEqual(self.slots[0] is None, should_burn)

    def test_native_use_prefers_the_plate_on_the_generator_and_keeps_the_exposed_face_usable(self):
        conduit = (7, 64, 8)
        self.engine.bundles.add((0, conduit))
        self.engine.block_entities[0, conduit] = BlockEntityData()
        self.engine.sided_item_ports[0, POSITION] = {"west": self.generator.item_port(0, POSITION, "west")}
        self.server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(conduit), dimension=0))
        self.assertEqual(self.server.block_at(0, conduit), BLOCK_ID)
        use = self.server.events["ServerBlockUseEvent"]
        click = dict(blockName=BLOCK, playerId="player", dimensionId=0, x=8, y=64, z=8,
                     face=4, clickX=0, clickY=0.75, clickZ=0.75, cancel=False)
        use(click)
        self.assertTrue(click["cancel"])
        _, event, state = self.server.messages[-1]
        self.assertEqual(event, "ConduitPortState")
        self.assertEqual(state["face"], "east")
        self.assertFalse(self.server.machine_menus.sessions)
        self.server.events["ConduitPortAction"](
            dict(__id__="player", option="close", session=state["session"]))
        use(dict(click, clickY=0.95, cancel=False))
        self.assertEqual(self.server.messages[-1][1], "MachineMenuState")

    def test_block_and_recipe_cross_references(self):
        block = json.loads(BLOCK_FILES["stirling_generator"].read_text())["minecraft:block"]
        components = block["components"]
        self.assertEqual(components["minecraft:geometry"]["identifier"], components["minecraft:item_visual"]["geometry"])
        self.assertEqual(components["netease:block_container"]["container_size"], 2)
        self.assertEqual(components["netease:block_container"]["screen_name"], "enderio_stirling.stirling_generator_screen")
        ui = json.loads((RESOURCES / "ui/enderio_stirling.json").read_text())
        machine_ui = json.loads((RESOURCES / "ui/enderio_machine.json").read_text())
        self.assertEqual(machine_ui["slot"]["collection_name"], "netease_container")
        self.assertIn("stirling_generator_screen@common.inventory_screen_common", ui)
        panel = next(entry["panel"]["controls"] for entry in ui["layout"]["controls"] if "panel" in entry)
        controls = {key.split("@")[0] for child in panel for key in child}
        self.assertIn("inventory", controls)
        self.assertNotIn("inventory_title", controls)
        self.assertIn({"io_overlay@enderio_machine_io.io_overlay": {
            "$io_size": [162, 76], "offset": [7, 83],
        }}, panel)
        definitions = json.loads((RESOURCES / "ui/_ui_defs.json").read_text())
        self.assertIn("ui/enderio_machine_io.json", definitions["ui_defs"])
        entry = json.loads((BEHAVIOR / "netease_recipes/stirling_generator.json").read_text())["minecraft:recipe_shaped"]
        self.assertEqual(entry["pattern"], ["GFG", "IVI", "ODO"])
        self.assertEqual(entry["key"]["G"]["tag"], "c:gears/iron")
        self.assertEqual(entry["key"]["O"]["tag"], "c:obsidians")

    def test_tooltip_layer_and_framed_buttons_use_shared_ui_templates(self):
        ui = json.loads((RESOURCES / "ui/enderio_stirling.json").read_text(encoding="utf-8"))
        shared = json.loads((RESOURCES / "ui/enderio_common.json").read_text(encoding="utf-8"))
        layout = {key: value for child in ui["layout"]["controls"] for key, value in child.items()}
        panel = {key: value for child in layout["panel"]["controls"] for key, value in child.items()}
        self.assertIn("tooltip_layer@enderio_common.tooltip_layer", layout)
        tooltip = shared["tooltip_layer"]
        self.assertIn({"hover@common.hover_text": {"visible": False, "property_bag": {"#hover_text": ""}}},
                      tooltip["controls"])
        notice = next(child["notice@common.item_panel_image"] for child in tooltip["controls"]
                      if "notice@common.item_panel_image" in child)
        self.assertIn("text@common.item_text_label", notice["controls"][0])
        self.assertGreater(tooltip["layer"], layout["flying_item_renderer@common.flying_item_renderer"]["layer"])
        machine_io = json.loads((RESOURCES / "ui/enderio_machine_io.json").read_text(encoding="utf-8"))
        self.assertIn("io@enderio_machine_io.config_button", panel)
        for icon in (panel["redstone@enderio_common.icon_button"]["$icon"],
                     machine_io["config_button@enderio_common.icon_button"]["$icon"]):
            self.assertTrue((RESOURCES / (icon + ".png")).is_file())
        self.assertEqual(machine_io["io_overlay"]["size"], "$io_size")
        io = {key: value for child in machine_io["io_overlay"]["controls"] for key, value in child.items()}
        self.assertEqual(io["background@enderio_common.icon"]["size"], "$io_size")
        self.assertEqual(io["background@enderio_common.icon"]["texture"], "textures/ui/Black")
        self.assertGreater(machine_io["io_overlay"]["layer"], shared["player_inventory"]["layer"])
        scene = io["scene"]
        layers = {key: value for child in scene["controls"] for key, value in child.items()}
        models = [name.split("@")[0] for name in layers if name.endswith("@enderio_machine_io.scene_model")]
        self.assertEqual(set(models), {"machine", "terrain", "conduits"})
        drag = io["drag@enderio_common.picker_input"]
        self.assertNotIn("modifications", drag)
        self.assertEqual(drag["button_mappings"], [])
        self.assertTrue(drag["is_handle_button_move_event"])
        self.assertEqual(drag["size"], ["100%", "100%"])
        self.assertGreater(drag["layer"], scene["layer"] + layers["machine@enderio_machine_io.scene_model"]["layer"])
        self.assertEqual(machine_io["scene_model"]["renderer"], "netease_paper_doll_renderer")
        self.assertIn("neighbors@enderio_common.touch_area", io)
        self.assertNotIn("button_mappings", scene)
        self.assertIn("face_mode@enderio_common.label", io)
        self.assertIn("redstone_overlay@enderio_machine.redstone_overlay", layout)
        machine_ui = json.loads((RESOURCES / "ui/enderio_machine.json").read_text())
        overlay = machine_ui["redstone_overlay"]
        self.assertGreater(overlay["layer"], layout["flying_item_renderer@common.flying_item_renderer"]["layer"])
        choices = shared["redstone_choices"]
        self.assertLess(overlay["layer"] + choices["layer"] + 10, tooltip["layer"])
        self.assertIn({"picker@enderio_common.redstone_choices": {}}, overlay["controls"])
        self.assertEqual(choices["size"], [96, 30])
        self.assertEqual(choices["anchor_to"], "top_left")
        self.assertNotIn("selected@enderio_port.touch_selection", {
            key for entry in shared["redstone_choice@enderio_common.icon_button"]["controls"] for key in entry
        })
        screen = ui["stirling_generator_screen@common.inventory_screen_common"]
        self.assertEqual(screen["$screen_content"], "enderio_stirling.layout")
        self.assertIn({"requires": "$pocket_screen", "$screen_content": "enderio_stirling.pocket_layout",
                       "$use_custom_pocket_toast": True}, screen["variables"])
        self.assertEqual(ui["pocket_layout@enderio_stirling.layout"], {"$port_pocket": True})
        self.assertEqual(panel["close_tab@enderio_machine.close_tab"], {"visible": False})
        self.assertIn("compact_close_area@enderio_machine.compact_close_area", layout)
        compact = machine_ui["compact_close_area"]
        self.assertEqual(compact["size"], layout["panel"]["size"])
        self.assertIn("close@enderio_machine.close_tab", compact["controls"][0])
        tab = machine_ui["close_tab@enderio_common.icon"]
        self.assertEqual(tab["texture"], "textures/ui/toolbar_background")
        self.assertEqual(tab["anchor_from"], "top_right")
        self.assertEqual(tab["anchor_to"], "top_right")
        self.assertEqual(tab["offset"][0], 0)
        overlap = tab["size"][1] + tab["offset"][1]
        self.assertEqual(overlap, 3)
        self.assertLess(overlap,
                        panel["redstone@enderio_common.icon_button"]["offset"][1])
        join = panel["close_tab_join@enderio_common.icon"]
        self.assertEqual(join["anchor_from"], tab["anchor_from"])
        self.assertEqual(join["anchor_to"], tab["anchor_to"])
        self.assertGreater(min(join["size"]), overlap)
        self.assertLess(join["layer"], panel["background@enderio_common.icon"]["layer"])
        self.assertLess(join["layer"], tab["layer"])
        self.assertIn({"close@common.light_close_button": {
            "size": ["100%", "100%"], "anchor_from": "center", "anchor_to": "center",
            "$close_button_offset": [0, 0],
        }}, tab["controls"])
