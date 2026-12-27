import json
import sys
import unittest
from unittest.mock import Mock, patch

from client_fixture import client_modules
from pack_paths import BEHAVIOR, RESOURCES
from test_port_client import make_port_screen

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.fluid import DEFAULT_FLUID_CONFIG
    from EnderIOScripts.conduits.item_config import CHANNELS, DEFAULT_ITEM_CONFIG
    from EnderIOScripts.conduits.redstone import DEFAULT as REDSTONE_DEFAULT
    from EnderIOScripts.conduits.layout import layout_cores, pick_part, render_values
    from EnderIOScripts.conduits.picking import pick_bundle_port
    from EnderIOScripts.conduits.port_views import PORT_RENDER_FIELDS


class BundleLaneTests(unittest.TestCase):
    def test_energy_arrows_are_red_in_world_and_every_machine_preview(self):
        faces = ("down", "up", "north", "south", "west", "east")
        for asset, suffixes in (("conduit_ports", [""]), ("io_neighbors", ["_io_" + f for f in faces])):
            controllers = json.loads((RESOURCES / "render_controllers" / (asset + ".json")).read_bytes())["render_controllers"]
            for face in faces:
                for direction in ("insert", "extract"):
                    arrow = face + "_" + direction
                    for name in ("bundle_energy_" + arrow, "four_" + arrow + "_energy"):
                        for suffix in suffixes:
                            key = "controller.render.enderio." + name + suffix
                            self.assertEqual(controllers[key]["textures"], ["Texture.red"], key)

    def test_channel_arrows_use_the_java_defaults_and_the_same_palette_in_previews(self):
        for config, extract in ((DEFAULT_ITEM_CONFIG, "green"), (DEFAULT_FLUID_CONFIG, "green"),
                                (REDSTONE_DEFAULT, "red")):
            self.assertEqual((config["insert"], config["extract"]), (False, True))
            self.assertEqual((config["insert_channel"], config["extract_channel"]), ("green", extract))
        for name in ("conduit_ports", "conduit_port_visual", "io_neighbors"):
            actor = json.loads((RESOURCES / "entity" / (name + ".entity.json")).read_bytes())
            textures = actor["minecraft:client_entity"]["description"]["textures"]
            for color in CHANNELS:
                self.assertEqual(textures[color], "textures/entity/conduit_arrows/" + color)
        for name, copies in (("conduit_ports", 1), ("io_neighbors", 6)):
            path = RESOURCES / "render_controllers" / (name + ".json")
            controllers = json.loads(path.read_bytes())["render_controllers"]
            arrows = [c for c in controllers.values() if c["textures"][0].startswith("Array.channel[")]
            # Item-only, two-lane item, and the three configurable families in mixed bundles.
            self.assertEqual(len(arrows), copies * 6 * 2 * 5)
            for c in arrows:
                self.assertEqual(c["arrays"]["textures"]["Array.channel"], ["Texture." + k for k in CHANNELS])

    def test_clicking_each_connector_on_the_same_four_part_plate_selects_its_own_tab(self):
        north_port = 1 << 4
        appearance = (north_port, 0, 0, 0, north_port, 0, 3, 2, north_port, 0, 3, north_port, 0, 1, 0)
        cells = [((0, 0, 0), appearance)]
        for x, y, part in ((0.5, 0.3125, "energy"), (0.3125, 0.5, "fluid"),
                           (0.5, 0.6875, "item"), (0.6875, 0.5, "redstone")):
            self.assertEqual(pick_bundle_port((x, y, -1), (0, 0, 1), cells, 8), ((0, 0, 0), 2, part))

    def test_two_shared_lanes_can_be_selected_from_the_side_and_on_the_plate(self):
        pos = (0, 0, 0)
        # Running north/south, EIO sorts the energy lane under the item lane.
        for height, part in ((0.3125, "energy"), (0.6875, "item")):
            self.assertEqual(pick_part((-1, height, 0.4), (1, 0, 0), pos, 12, 12), part)
            appearance = (1 << 4, 0, 0, 0, 2 << 4, 0, 1, 1)
            self.assertEqual(pick_bundle_port((0.5, height, -1), (0, 0, 1), [(pos, appearance)], 8),
                             (pos, 2, part))
        # Vertical pipes move along Z, while a non-shared arm stays centred.
        self.assertEqual(pick_part((-1, 0.45, 0.3125), (1, 0, 0), pos, 3, 3), "energy")
        self.assertEqual(pick_part((-1, 0.6875, 0.5), (1, 0, 0), pos, 0, 12), "item")

    def test_core_junction_and_single_energy_preview(self):
        self.assertEqual(layout_cores(12, 12, True), (2, 2, 0))
        self.assertEqual(layout_cores(1, 2, True), (0, 0, 1))
        item, energy, junction = layout_cores(15, 15, True)
        self.assertEqual((item, energy), (0, 0))
        self.assertNotEqual(junction, 0)
        values = dict(zip(PORT_RENDER_FIELDS, render_values((0, 0, 0, 0, 0, 0, 3, 0))))
        self.assertEqual((values["tier"], values["item_core"], values["energy_core"]), (3, 0, 1))

    def test_branch_keeps_single_offset_core_outside_eio_junction(self):
        horizontal = (1 << 4) | (1 << 5)
        vertical = (1 << 0) | (1 << 1)
        for branch in (1 << 0, 1 << 1):
            self.assertEqual(layout_cores(horizontal, horizontal | branch, True), (2, 0, 9))
            self.assertEqual(layout_cores(horizontal | branch, horizontal, True), (0, 2, 3))
        for branch in (1 << 2, 1 << 3):
            self.assertEqual(layout_cores(vertical, vertical | branch, True), (4, 0, 17))
            self.assertEqual(layout_cores(vertical | branch, vertical, True), (0, 4, 5))

    def test_exported_junction_uses_eio_box_tile_on_all_faces(self):
        for asset in ("conduit_ports", "conduit_port_visual", "io_neighbors"):
            path = RESOURCES / ("models/entity/" + asset + ".geo.json")
            models = json.loads(path.read_text())["minecraft:geometry"]
            junctions = [m for m in models if "junction" in m["description"]["identifier"]]
            self.assertTrue(junctions)
            for model in junctions:
                bones = {b["name"]: b["cubes"][0] for b in model["bones"]}
                self.assertEqual(bones["junction_9"]["size"], [3, 6, 3])
                self.assertEqual(bones["junction_17"]["size"], [3, 3, 6])
                for cube in bones.values():
                    for face in cube["uv"].values():
                        for origin, length in zip(face["uv"], face["uv_size"]):
                            self.assertEqual(sorted((origin, origin + length)), [0, 12])

    def test_removing_energy_clears_previously_written_client_variables(self):
        import importlib
        chunk, pos = (0, 0, 0), (1, 1, 1)
        mixed = (0, 0, 0, 12, 0, 12, 2, 1)
        with client_modules(Mock()):
            cls = importlib.import_module("EnderIOScripts.conduits.client.display").PortDisplay
        for native in (False, True):
            with self.subTest(native=native):
                factory = Mock()
                factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
                display = cls(Mock(), factory, "level")
                display.actors.enabled = not native
                display.apply(chunk, pos, mixed)
                calls = (factory.CreateBlockInfo.return_value.SetBlockEntityMolangValue if native
                         else factory.CreateQueryVariable.return_value.Set)
                calls.reset_mock()
                display.apply(chunk, pos, (0, 0, 0, 12))
                self.assertTrue(any(call.args[-2].endswith("enderio_tier") and call.args[-1] == 0
                                    for call in calls.call_args_list))
                calls.reset_mock()
                display.apply(chunk, pos, (0, 0, 0, 4))
                self.assertEqual(calls.call_count, 4)

    def test_world_and_preview_register_all_three_upstream_textures(self):
        for stem in ("conduit_ports", "conduit_port_visual", "io_neighbors"):
            actor = json.loads((RESOURCES / ("entity/" + stem + ".entity.json")).read_text())
            textures = actor["minecraft:client_entity"]["description"]["textures"]
            for name in ("energy", "enhanced_energy", "ender_energy"):
                self.assertTrue((RESOURCES / (textures[name] + ".png")).is_file())
        actor = json.loads((RESOURCES / "models/entity/conduit_port_visual.geo.json").read_text())
        model = next(m for m in actor["minecraft:geometry"]
                     if m["description"]["identifier"] == "geometry.enderio.bundle_energy_lanes_visual")
        bones = {b["name"]: b for b in model["bones"]}
        for face, axis in (("east", 1), ("up", 2)):
            def coord(which):
                return bones["energy_arm_" + face + "_" + which]["cubes"][0]["origin"][axis]
            self.assertEqual(coord("offset"), coord("centre") - 3)

    def test_shared_endpoint_tabs_and_energy_controls(self):
        module, screen, state, client, api = make_port_screen()
        with patch.object(module, "clientApi", api):
            screen.Create()
            state = dict(state, part="energy", parts=["item", "energy"], energy_tier=3,
                         extract_redstone_control="active_with_signal", extract_redstone_channel="yellow")
            screen.set_state(state)
            screen.control("/tab_icon").asImage().SetSprite.assert_called_with("textures/ui/enderio/ender_energy")
            screen.control("/filter_slots").SetVisible.assert_called_with(False)
            screen.control("/options/round_robin").SetVisible.assert_called_with(False)
            screen.control("/options/extract_redstone_channel").SetVisible.assert_called_with(True)
            screen.select_part({"ButtonPath": "/panel/second_part"})
            self.assertEqual(client.sent[-1][1], {"session": state["session"], "part": "energy",
                                                  "option": "select_part", "value": "item"})
            screen.set_state(dict(state, part="item"))
            screen.control("/filter_slots").SetVisible.assert_called_with(True)
