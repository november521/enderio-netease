import importlib
import json
import math
import sys
import unittest
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR, RESOURCES


def turn(v, axis, angle):
    i, j = (axis + 1) % 3, (axis + 2) % 3
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    out = list(v)
    out[i], out[j] = c * v[i] - s * v[j], s * v[i] + c * v[j]
    return out


class MachinePreviewTest(unittest.TestCase):
    def test_paper_dolls_fill_a_centered_viewport(self):
        ui = json.loads((RESOURCES / "ui/enderio_machine_io.json").read_text(encoding="utf-8"))
        scene = next(row["scene"] for row in ui["io_overlay"]["controls"] if "scene" in row)
        self.assertEqual(scene["size"], ["100%", 76])
        self.assertEqual((scene["anchor_from"], scene["anchor_to"]), ("center", "center"))
        self.assertEqual(scene.get("offset", [0, 0]), [0, 0])
        self.assertEqual(ui["scene_model"]["size"], ["100%", "100%"])
        cells = [child for row in scene["controls"] for key, child in row.items()
                 if key.endswith("@enderio_machine_io.scene_model")]
        self.assertEqual(len(cells), 3)
        self.assertTrue(all("size" not in cell for cell in cells))

    def test_only_neighbor_toggle_overrides_model_input(self):
        ui = json.loads((RESOURCES / "ui/enderio_machine_io.json").read_text(encoding="utf-8"))
        overlay = {key.split("@")[0]: value for row in ui["io_overlay"]["controls"] for key, value in row.items()}
        scene = overlay["scene"]
        caption = overlay["face_mode"]["layer"]
        self.assertNotIn("face_button@enderio_common.touch_area", ui)
        for face in self.faces.FACES:
            self.assertNotIn(face, overlay)
            self.assertNotIn(face + "_direction", overlay)
        for machine in ("stirling", "alloy", "sag_mill", "slice_and_splice", "soul_binder"):
            screen = (RESOURCES / ("ui/enderio_%s.json" % machine)).read_text(encoding="utf8")
            self.assertIn("io_overlay@enderio_machine_io.io_overlay", screen)
            self.assertNotIn("$io_face_icon", screen)
        for key in ("drag", "mouse"):
            target = overlay[key]
            self.assertEqual(target["size"], ["100%", "100%"])
            self.assertEqual(target.get("offset", [0, 0]), [0, 0])
            self.assertGreater(target["layer"], caption)
            self.assertGreater(overlay["neighbors"]["layer"], target["layer"])
        for row in scene["controls"]:
            for key, child in row.items():
                self.assertGreater(caption, scene["layer"] + child.get("layer", 0), key)

    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            cls.camera = importlib.import_module("EnderIOScripts.machines.client.ioconfig.camera").PreviewCamera
            cls.drag = importlib.import_module("EnderIOScripts.machines.client.ioconfig.drag").PreviewDrag
            cls.faces = importlib.import_module("EnderIOScripts.block_faces")
            cls.config = importlib.import_module("EnderIOScripts.machines.io_config")
            cls.display = importlib.import_module("EnderIOScripts.machines.client.model_display").MachineModelDisplay
            cls.sync = importlib.import_module("EnderIOScripts.machines.model_sync")

    def test_camera_pick_matches_projected_face_centres_at_every_cardinal_and_oblique_view(self):
        for yaw, face in [(0, "north"), (90, "east"), (180, "south"), (270, "west")]:
            self.assertEqual(self.camera(0, yaw).pick(0, 0), face)
        self.assertEqual(self.camera(80, 30).pick(0, 0), "up")
        self.assertEqual(self.camera(-80, 30).pick(0, 0), "down")
        for yaw in range(-180, 181, 15):
            for pitch in (-80, -45, -15, 0, 30, 60, 80):
                camera = self.camera(pitch, yaw)
                for face, normal in zip(self.faces.FACES, self.faces.OFFSETS):
                    x, y, depth = camera.project(normal)
                    if depth < -1e-6:
                        self.assertEqual(camera.pick(x * 10, y * 10), face, (yaw, pitch, face))
                self.assertIsNone(camera.pick(30, 32))
        camera = self.camera(25, 0)
        camera.drag(1 / 16, 0)
        self.assertGreater(camera.project((0, 0, -1))[0], 0)  # Old front moves right.
        self.assertEqual(camera.project((0, 1, 0))[0], 0)  # World vertical never rolls.

    def test_only_a_tap_on_the_cube_changes_a_mode(self):
        button, api, cycle, rotate = Mock(), Mock(), Mock(), Mock()
        button.GetSize.return_value = (94, 76)
        button.GetGlobalPosition.return_value = (10, 20)
        api.GetPlatform.return_value = 1
        camera = self.camera(0, 0)

        def pick(x, y):
            face = camera.pick(x, y)
            if face:
                cycle(face)

        scene = {"/drag": Mock(), "/mouse": Mock(), "/mouse/pressed": Mock()}
        scene["/drag"].asButton.return_value = button
        drag = self.drag(scene.__getitem__, api, lambda: (300, 180), rotate, pick)
        def pos(x, y):
            return {"TouchPosX": x, "TouchPosY": y}
        centre = pos(57, 58)
        drag.start(centre)
        drag.finish(pos(58, 58))
        cycle.assert_called_once_with("north")
        rotate.assert_not_called()
        drag.start(centre)
        drag.touch_move(pos(80, 58))
        drag.finish(centre)
        drag.start(pos(11, 22))
        drag.finish(pos(11, 22))
        drag.start(centre)
        drag.stop()
        drag.finish(centre)
        self.assertEqual(cycle.call_count, 1)

    def test_desktop_uses_native_pressed_state_even_without_global_events_or_button_up(self):
        button, api, rotate, pick = Mock(), Mock(), Mock(), Mock()
        button.GetGlobalPosition.return_value = (10, 20)
        button.GetSize.return_value = (94, 76)
        api.GetPlatform.return_value = 0
        api.IsTouchWithMouse.return_value = False
        factory = api.GetEngineCompFactory.return_value
        factory.CreateGame.return_value.GetScreenSize.return_value = (600, 360)
        mouse = factory.CreateActorMotion.return_value.GetMousePosition
        mouse.return_value = (114, 116)
        scene = {"/drag": Mock(), "/mouse": Mock(), "/mouse/pressed": Mock()}
        scene["/mouse"].asButton.return_value = button
        touch = scene["/drag"].asButton.return_value
        touch.GetGlobalPosition.return_value = (10, 20)
        touch.GetSize.return_value = (94, 76)
        pressed = scene["/mouse/pressed"].GetVisible
        drag = self.drag(scene.__getitem__, api, lambda: (300, 180), rotate, pick)
        button.SetVisible.assert_called_once_with(True)
        button.AddTouchEventParams.assert_not_called()
        scene["/drag"].asButton().SetVisible.assert_called_once_with(False)
        centre = {"TouchPosX": 57, "TouchPosY": 58}
        drag.calibrate(centre)
        drag.poll()
        rotate.assert_not_called()

        pressed.return_value = True
        drag.mouse_rotate({})
        mouse.return_value = (116, 116)
        drag.poll()
        self.assertAlmostEqual(rotate.call_args.args[0], 1 / 300)
        pressed.return_value = False
        mouse.return_value = (140, 116)
        drag.start({"TouchPosX": 70, "TouchPosY": 58})  # Hidden touch control cannot re-arm rotation.
        drag.poll()
        drag.poll()
        self.assertEqual(rotate.call_count, 1)
        pick.assert_not_called()

        mouse.return_value = (114, 116)
        pressed.return_value = True  # A secondary press also changes the button visual.
        drag.mouse_pick({})
        mouse.return_value = (154, 120)
        drag.poll()
        pressed.return_value = False
        self.assertEqual(rotate.call_count, 1)
        self.assertEqual(pick.call_count, 1)
        for coordinate in pick.call_args.args:
            self.assertAlmostEqual(coordinate, 0)

        pressed.return_value = True
        drag.mouse_rotate(centre)
        mouse.return_value = None
        drag.poll()
        mouse.return_value = (154, 120)  # Same physical position as on Down.
        drag.poll()
        self.assertEqual(rotate.call_count, 1)
        mouse.return_value = (160, 120)
        drag.poll()
        self.assertEqual(rotate.call_count, 2)
        drag.mouse_rotate(centre)
        api.IsTouchWithMouse.return_value = True
        drag.poll()
        self.assertIsNone(drag.previous)
        button.SetVisible.assert_called_with(False)
        scene["/drag"].asButton().SetVisible.assert_called_with(True)
        drag.start(centre)
        drag.mouse_rotate({"ButtonState": 0})
        drag.mouse_pick(centre)
        drag.finish(centre)
        self.assertEqual(pick.call_count, 2)

    def test_palette_block_axes_match_projected_neighbor_positions(self):
        for pitch in (-80, -20, 0, 36, 80):
            for yaw in range(0, 360, 15):
                camera = self.camera(pitch, yaw)
                pose = camera.palette_pose()
                for normal in self.faces.OFFSETS:
                    # Reference mesh basis from the directional block faces.
                    v = turn(turn(normal, 0, 90), 1, 180)
                    v = turn(v, 2, pose["init_rot_z"])
                    v = turn(v, 1, -pose["init_rot_y"])
                    v = turn(v, 0, -pose["init_rot_x"])
                    for actual, expected in zip((-v[0], -v[1], v[2]), camera.project(normal)):
                        self.assertAlmostEqual(actual, expected)

    def test_neighbor_port_plate_touches_the_machine_face_throughout_orbit(self):
        models = json.loads((RESOURCES / "models/entity/conduit_port_visual.geo.json").read_text())
        plates = {b["name"]: b["cubes"][0] for b in models["minecraft:geometry"][0]["bones"]}
        for i, offset in enumerate(self.faces.OFFSETS):
            # The conduit is one cell away, with its plate facing back toward the machine.
            plate = plates["port_" + self.faces.FACES[i ^ 1] + "_plate"]
            size = plate["size"]
            x, y, z = [o + s / 2 for o, s in zip(plate["origin"], size)]
            centre = (-x / 16, y / 16 - 0.5, z / 16)
            contact = [v - n * s / 32 for v, n, s in zip(centre, offset, size)]
            for pitch, yaw in ((0, 0), (0, 90), (0, 180), (0, 270), (31.8, 95.3), (-60, 117)):
                camera = self.camera(pitch, yaw)
                pose = camera.paper_doll_pose()
                # The world actor at heading 180 aligns the authored axes with the block.
                v = turn(contact, 1, 180 - pose["init_rot_y"])
                x, y, z = turn(v, 0, -pose["init_rot_x"])
                plate_offset = (-x, -y, z)
                cell = camera.project(offset)
                machine_face = camera.project(tuple(n / 2 for n in offset))
                for anchor, relative, target in zip(cell, plate_offset, machine_face):
                    self.assertAlmostEqual(anchor + relative, target, msg=(i, pitch, yaw))

    def test_conduit_and_machine_actors_share_one_pivot_and_horizontal_drag_skips_layout(self):
        from EnderIOScripts.machines.client.ioconfig.render import PreviewModel
        for model in ({"entity_identifier": "enderio:io_neighbors"}, {"entity_identifier": "enderio:stirling_io_preview"}):
            control = Mock()
            actor = PreviewModel(control)
            camera = self.camera(35, 180)
            actor.draw(camera, model)
            control.SetPosition.assert_called_once_with((0, -20 * math.cos(math.radians(35))))
            args = control.asNeteasePaperDoll.return_value.RenderEntity.call_args.args[0]
            self.assertAlmostEqual(args["scale"] * 31.25, camera.BLOCK_SIZE)
            for yaw in (240, 15, 60):
                camera.set_angles(35, yaw)
                actor.draw(camera, model)
            control.SetPosition.assert_called_once()
            control.SetVisible.assert_called_once_with(True)
            control.asNeteasePaperDoll.assert_called_once()
            actor.hide()
            control.SetVisible.assert_called_with(False)

    def test_solid_preview_draws_after_neighbors_without_testing_their_depth(self):
        def load(path):
            return json.loads((RESOURCES / path).read_text(encoding="utf-8"))
        scene = next(c["scene"] for c in load("ui/enderio_machine_io.json")["io_overlay"]["controls"] if "scene" in c)
        layers = {key.split("@")[0]: value for c in scene["controls"] for key, value in c.items()}
        self.assertLess(layers["terrain"]["layer"], layers["terrain_shade"]["layer"])
        self.assertLess(layers["terrain_shade"]["layer"], layers["conduits"]["layer"])
        self.assertLess(layers["conduits"]["layer"], layers["machine"]["layer"])
        ghost = load("materials/entity.material")["materials"]["enderio_io_ghost:guardian_ghost"]
        self.assertIn("DisableDepthWrite", ghost["+states"])
        actor = load("entity/stirling_io_preview.entity.json")["minecraft:client_entity"]["description"]
        material = actor["materials"]["default"]
        entry = load("materials/entity.material")["materials"][material + ":entity_alphatest_one_sided"]
        self.assertEqual(set(entry["+states"]), {"DisableDepthTest", "DisableDepthWrite"})
        world = load("entity/stirling_io_model.entity.json")["minecraft:client_entity"]["description"]
        self.assertNotEqual(world["materials"]["default"], material)

    def test_world_and_paper_doll_share_decals_but_empty_machine_has_a_solid_pass(self):
        def load(name):
            return json.loads((RESOURCES / name).read_text(encoding="utf-8"))
        def actor(name):
            return load("entity/" + name + ".entity.json")["minecraft:client_entity"]["description"]
        ui, world = actor("stirling_io_preview"), actor("stirling_io_model")
        body_id = "controller.render.enderio.io_body"
        self.assertEqual(ui["render_controllers"], [body_id] + world["render_controllers"])
        self.assertEqual(ui["geometry"]["decal"], world["geometry"]["decal"])
        self.assertNotIn("query.is_in_ui", json.dumps(ui))
        self.assertNotIn("initialize", ui["scripts"])
        registered = json.loads((BEHAVIOR / "entities/stirling_io_preview.json").read_text())
        self.assertEqual(registered["minecraft:entity"]["description"]["identifier"], ui["identifier"])
        body = load("models/entity/stirling_io_body.geo.json")["minecraft:geometry"][0]
        self.assertEqual(ui["geometry"]["default"], body["description"]["identifier"])
        model = body["bones"][0]
        self.assertEqual(model["pivot"], [0, 8, 0])
        cube, = model["cubes"]
        self.assertEqual(cube["origin"], [-8, 0, -8])
        self.assertEqual(cube["size"], [16, 16, 16])
        self.assertEqual(set(cube["uv"]), set(self.faces.FACES))
        controller = load("render_controllers/machine_io.json")["render_controllers"][body_id]
        self.assertEqual(controller["textures"], ["Texture.default"])
        self.assertNotIn("part_visibility", controller)
        self.assertTrue((RESOURCES / (ui["textures"]["default"] + ".png")).is_file())

    def test_ghost_scene_preserves_conduit_geometry_uvs_ports_and_offsets(self):
        def read(name):
            return json.loads((RESOURCES / name).read_text(encoding="utf-8"))
        src = read("models/entity/conduit_port_visual.geo.json")["minecraft:geometry"]
        copies = {g["description"]["identifier"]: g for g in read("models/entity/io_neighbors.geo.json")["minecraft:geometry"]}
        controllers = read("render_controllers/io_neighbors.json")["render_controllers"]
        for face, (x, y, z) in zip(self.faces.FACES, self.faces.OFFSETS):
            delta = (-16 * x, 16 * y, 16 * z)
            for model in src:
                copy = copies[model["description"]["identifier"] + "_io_" + face]
                for a, b in zip(model["bones"], copy["bones"]):
                    self.assertEqual(a["name"], b["name"])
                    for orig, inst in zip(a["cubes"], b["cubes"]):
                        self.assertEqual(inst["uv"], orig["uv"])
                        self.assertEqual(inst["size"], orig["size"])
                        self.assertEqual(inst["origin"], [v + d for v, d in zip(orig["origin"], delta)])
            self.assertIn("variable.eio_" + face + "_ports", str(controllers["controller.render.enderio.conduit_ports_io_" + face]))
        self.assertTrue(all(c["color"]["a"] == 0.4 for c in controllers.values()))

    def test_world_model_load_and_edit_use_confirmed_face_data(self):
        server, machine = Mock(), Mock()
        pos = (2, 65, 7)
        machine.io_config = self.config.IOConfig("machine")
        machine.data_at.return_value = {"machine": {"faces": {"north": "push"}}}
        server.factory.CreateDimension.return_value.GetPlayerDimensionId.return_value = 0
        server.factory.CreatePos.return_value.GetFootPos.return_value = pos
        server.block_at.return_value = "test:machine"
        sync = self.sync.MachineModelSync(server, {"test:machine": machine}, lambda: ["one", "two"])
        sync.on_request({"__id__": "one", "dimension": 0, "position": list(pos)})
        player, event, state = server.NotifyToClient.call_args.args
        self.assertEqual((player, state["faces"]), ("one", {"north": "push"}))
        client, api = Mock(), Mock()
        display = self.display(client, api, ["test:machine"])
        factory = api.GetEngineCompFactory.return_value
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
        block = factory.CreateBlockInfo.return_value
        block.GetBlock.return_value = ("test:machine", 0)
        block.SetBlockEntityMolangValue.side_effect = [False] + [True] * 12
        display.on_load(dict(blockName="test:machine", posX=2, posY=65, posZ=7, dimensionId=0))
        client.NotifyToServer.assert_called_once_with("MachineIOModelRequest", {"dimension": 0, "position": pos})
        display.on_state(state)
        display.tick()
        self.assertFalse(display.pending)
        block.SetBlockEntityMolangValue.assert_any_call(pos, "variable.eio_north", 1.0)
        block.SetBlockEntityMolangValue.assert_any_call(pos, "variable.eio_south", 0.0)
        sync.publish(0, pos, {"south": "disable"})
        self.assertEqual(server.NotifyToClient.call_count, 3)
        display.on_state(server.NotifyToClient.call_args.args[2])
        block.SetBlockEntityMolangValue.assert_any_call(pos, "variable.eio_north", 0.0)
        block.SetBlockEntityMolangValue.assert_any_call(pos, "variable.eio_south", 4.0)

    def test_world_model_retries_an_unavailable_block_and_drops_replaced_targets(self):
        pos = (2, 65, 7)
        state = {"dimension": 0, "position": pos, "faces": {"north": "push"}}
        api = Mock()
        display = self.display(Mock(), api, ["test:machine"])
        factory = api.GetEngineCompFactory.return_value
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
        blocks = factory.CreateBlockInfo.return_value
        blocks.GetBlock.side_effect = [None, (None, 0), ("test:machine", 0)]
        display.on_state(state)
        display.tick()
        blocks.SetBlockEntityMolangValue.assert_not_called()
        display.tick()
        self.assertEqual(blocks.SetBlockEntityMolangValue.call_count, 6)
        self.assertFalse(display.pending)

        blocks.reset_mock()
        blocks.GetBlock.side_effect = [None, ("minecraft:stone", 0)]
        display.on_state(state)
        display.tick()
        self.assertFalse(display.pending)
        blocks.SetBlockEntityMolangValue.assert_not_called()
        blocks.GetBlock.side_effect = None
        blocks.GetBlock.return_value = None
        display.on_state(state)
        for _ in range(10):
            display.tick()
        self.assertEqual(blocks.GetBlock.call_count, 2 + 5)
        self.assertFalse(display.pending)

    def test_each_decal_pass_draws_only_the_confirmed_world_face(self):
        def load(name):
            return json.loads((RESOURCES / name).read_text(encoding="utf-8"))
        actor = load("entity/stirling_io_model.entity.json")["minecraft:client_entity"]["description"]
        world = load("blocks.json")["enderio:stirling_generator"]["client_entity"]
        self.assertEqual(actor["identifier"], world["identifier"])
        self.assertFalse(world["hand_model_use_client_entity"])
        controllers = load("render_controllers/machine_io.json")["render_controllers"]
        models = load("models/entity/machine_io.geo.json")["minecraft:geometry"]
        skin = next(m for m in models if m["description"]["identifier"] == actor["geometry"]["decal"])
        bones = {b["name"]: b for b in skin["bones"]}
        for face, normal in zip(self.faces.FACES, self.faces.OFFSETS):
            cube, = bones[face]["cubes"]
            self.assertEqual(set(cube["uv"]), {face})
            axis = next(i for i, n in enumerate(normal) if n)
            x, y, z = cube["origin"]
            point = (-x, y, z)  # Block entity coordinates start at a corner.
            shell = 16 if normal[axis] > 0 else 0
            clearance = (point[axis] - shell) * normal[axis]
            self.assertEqual(clearance, 1 / 16, face)
            self.assertEqual(cube["size"][axis], 0)
        for index, mode in enumerate(self.config.MODES[1:], 1):
            controller = controllers["controller.render.enderio.io_" + mode]
            self.assertEqual(controller["textures"], ["Texture." + mode])
            self.assertTrue((RESOURCES / (actor["textures"][mode] + ".png")).is_file())
            visible = {face: expr for item in controller["part_visibility"] for face, expr in item.items()}
            for face in self.faces.FACES:
                self.assertEqual(visible[face], "variable.eio_" + face + " == " + str(index))
