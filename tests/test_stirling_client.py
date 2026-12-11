import importlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import ClientSystem, client_modules, load_client_module, make_client_screen
from pack_paths import RESOURCES


class StirlingClientTest(unittest.TestCase):
    def make_view(self, platform, simulate_touch=False, installed=True):
        node, client, api = make_client_screen(platform, simulate_touch)
        with client_modules(api):
            stirling = importlib.import_module("EnderIOScripts.stirling.client")
            machine_screen = importlib.import_module("EnderIOScripts.machines.client.screen")
            machine_view = importlib.import_module("EnderIOScripts.machines.client.view")
            overlay = importlib.import_module("EnderIOScripts.machines.client.ioconfig.overlay")
        api.GetTopUINode = Mock(return_value=node)
        for module in (machine_screen, machine_view, overlay):
            api_patch = patch.object(module, "clientApi", api)
            api_patch.start()
            self.addCleanup(api_patch.stop)
        client.CreateClientEntityByTypeStr = Mock(return_value="ghost")
        client.DestroyClientEntity = Mock()
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        view = stirling.StirlingView(client, "")
        view.panel = view.create_panel(node, view.root, view.request)
        node.GetBaseUIControl("/tooltip_layer").GetSize.return_value = (280, 210)
        node.GetBaseUIControl("/redstone_overlay/picker").GetSize.return_value = (96, 30)
        for path, position, size in (("/redstone", (200, 50), (16, 16)), ("/status", (211, 95), (22, 22))):
            trigger = view.panel.get(path)
            trigger.GetGlobalPosition.return_value = position
            trigger.GetSize.return_value = size
        view.panel.draw(dict(
            installed=installed, energy=13120, capacity=64000, generation=40, efficiency=100,
            redstone="always_active", status="active", reasons=["active"], burn_time=10,
            burn_duration=20, position=(8, 64, 8), facing="north", faces={},
        ))
        return api, view

    def test_native_capacitor_slot_allows_each_tier_and_empty_hand_removal(self):
        for platform in (0, 1):
            with self.subTest(platform=platform):
                _, view = self.make_view(platform)
                view.on_push({"screenDef": view.screen})
                target = dict(collectionType="netease_container", collectionName="EnderIO Stirling Generator",
                              collectionIndex=1)
                view.state = {"installed": False}
                for attempt in (view.on_put, view.on_add):
                    for name in ("basic_capacitor", "double_layer_capacitor", "octadic_capacitor"):
                        offered = dict(target, itemDict={"newItemName": "enderio:" + name, "count": 1})
                        attempt(offered)
                        self.assertFalse(offered.get("cancel"))
                    stacked = dict(target, itemDict={"newItemName": "enderio:octadic_capacitor", "count": 2})
                    attempt(stacked)
                    self.assertTrue(stacked["cancel"])
                view.state["installed"] = True
                occupied = dict(target, itemDict={"newItemName": "enderio:double_layer_capacitor", "count": 1})
                view.on_add(occupied)
                self.assertTrue(occupied["cancel"])
                for cursor in (None, {"newItemName": "minecraft:air", "count": 0}):
                    take = dict(target, itemDict=cursor)
                    view.on_add(take)
                    self.assertFalse(take.get("cancel"))

    def test_stirling_uses_shared_overlay_for_preview_and_face_selection(self):
        api, view = self.make_view(0)
        view.state = {"session": 7}
        panel = view.panel
        factory = Mock()
        factory.CreateRot.return_value.GetRot.return_value = (0, 0)
        blocks = factory.CreateBlockInfo.return_value.GetBlock
        below = (8, 63, 8)
        world = {below: ("minecraft:grass", 0), (8, 64, 7): ("enderio:conduit_bundle", 0)}
        blocks.side_effect = lambda p: world.get(p, ("minecraft:air", 0))
        entity_at = view.system.display.preview_conduit
        entity_at.side_effect = lambda name, pos: (
            {"ports": 128, "insert_colors": 0, "extract_colors": 0, "arms": 0}
            if name == "enderio:conduit_bundle" else None)
        bake = factory.CreateBlockGeometry.return_value.CombineBlockFromPosListToGeometry
        renderer = panel.get("/io_overlay/scene/machine").asNeteasePaperDoll.return_value
        ghost = panel.get("/io_overlay/scene/conduits")
        terrain_control = panel.get("/io_overlay/scene/terrain")
        terrain = terrain_control.asNeteasePaperDoll.return_value.RenderBlockGeometryModel
        with patch.object(api, "GetEngineCompFactory", return_value=factory):
            self.tap_control(panel.get("/io"))
            panel.get("/inventory").SetVisible.assert_called_with(False)
            self.assertEqual(renderer.RenderEntity.call_args.args[0]["molang_dict"]["variable.eio_north"], 0)
            params = ghost.asNeteasePaperDoll.return_value.RenderEntity.call_args.args[0]
            self.assertEqual(params["entity_identifier"], "enderio:io_neighbors")
            self.assertNotIn("entity_id", params)
            self.assertEqual(params["molang_dict"]["variable.eio_north_ports"], 128)
            self.assertEqual(params["molang_dict"]["variable.eio_east_preview"], 0)
            self.assertEqual(params["init_rot_y"], renderer.RenderEntity.call_args.args[0]["init_rot_y"])
            mesh = "enderio_stirling_io_preview_terrain"
            self.assertEqual(terrain.call_args.args[0]["block_geometry_model_name"], mesh)
            self.assertEqual(terrain.call_args.args[0]["scale"], 2.0)
            terrain_control.SetPosition.assert_called_with((0, 20))
            panel.animate(panel.state, 10)
            self.tap_control(panel.get("/io_overlay/neighbors"))
            ghost.SetVisible.assert_called_with(False)
            terrain_control.SetVisible.assert_called_with(False)
            self.tap_control(panel.get("/io_overlay/neighbors"))
            bake.assert_called_once_with([below], mesh)
            del world[below]
            panel.animate(panel.state, 20)
            terrain_control.SetVisible.assert_called_with(False)
            self.assertTrue(panel.io.preview.neighbors.conduits.visible)
            factory.CreateActorRender.assert_not_called()
            view.system.CreateClientEntityByTypeStr.assert_not_called()
            panel.io.preview.pick(0, 0)
            self.assertEqual(view.system.sent[-1], ("MachineMenuAction", {
                "session": 7, "option": "cycle_io", "position": (8, 64, 8), "face": "north",
            }))
            panel.draw(dict(panel.state, faces={"north": "push"}, active=True))
            variables = renderer.RenderEntity.call_args.args[0]["molang_dict"]
            self.assertEqual((variables["variable.eio_north"], variables["variable.eio_south"]), (1, 0))
            self.assertEqual(variables["variable.eio_active"], 1)
            badge = panel.get("/io_overlay/north/mode")
            badge.asImage.return_value.SetSprite.assert_called_with("textures/ui/enderio/machine_io/face_mode_push")
            self.tap_control(panel.get("/io"))
            panel.get("/inventory").SetVisible.assert_called_with(True)

    def test_energy_updates_do_not_redraw_faces_or_rewrite_the_selected_caption(self):
        _, view = self.make_view(1)
        panel = view.panel
        east = panel.get("/io_overlay/east/mode")
        north = panel.get("/io_overlay/north/mode")
        icon = panel.get("/io_overlay/east/icon").asImage.return_value.SetSprite
        text = panel.get("/io_overlay/face_mode").asLabel.return_value.SetText
        north.reset_mock()
        icon.reset_mock()
        panel.io.selected_face = "east"
        panel.draw(dict(panel.state, faces={"east": "pull"}))
        text.assert_called_once_with("东  拉取")
        east.asImage.return_value.SetSprite.assert_called_once_with("textures/ui/enderio/machine_io/face_mode_pull")
        east.reset_mock()
        panel.draw(dict(panel.state, energy=13160))
        icon.assert_not_called()
        north.SetVisible.assert_not_called()
        east.SetVisible.assert_not_called()
        text.assert_called_once()
        panel.io.selected_face = "north"
        panel.draw(dict(panel.state, faces={"north": "pull", "east": "pull"}))
        text.assert_called_with("北  拉取")
        panel.draw(dict(panel.state, position=(9, 64, 8)))
        text.assert_called_with("")

    def test_initial_orbit_shows_the_world_front_for_all_four_block_placements(self):
        for facing, front, yaw in (("north", "south", 180), ("east", "west", 270),
                                   ("south", "north", 0), ("west", "east", 90)):
            for side, heading, body_angle in ((front, yaw, 0), (facing, yaw + 180, 180)):
                with self.subTest(facing=facing, viewer_side=side):
                    api, view = self.make_view(0)
                    panel, factory = view.panel, Mock()
                    panel.draw(dict(panel.state, facing=facing))
                    factory.CreateRot.return_value.GetRot.return_value = (0, heading)
                    factory.CreateBlockInfo.return_value.GetBlock.return_value = ("minecraft:air", 0)
                    with patch.object(api, "GetEngineCompFactory", return_value=factory):
                        self.tap_control(panel.get("/io"))
                    render = panel.get("/io_overlay/scene/machine").asNeteasePaperDoll.return_value.RenderEntity
                    params = render.call_args.args[0]
                    self.assertEqual((params["init_rot_y"] + params["molang_dict"]["variable.eio_body_yaw"]) % 360,
                                     body_angle)
                    self.assertEqual(panel.io.preview.camera.pick(0, 0), side)

    def test_preview_retries_failed_native_draw_and_stops_on_close(self):
        api, view = self.make_view(1)
        panel, factory = view.panel, Mock()
        factory.CreateRot.return_value.GetRot.return_value = (20, 40)
        factory.CreateBlockInfo.return_value.GetBlock.return_value = ("minecraft:air", 0)
        render = panel.get("/io_overlay/scene/machine").asNeteasePaperDoll.return_value.RenderEntity
        render.side_effect = [False, True, False, False, False]
        with patch.object(api, "GetEngineCompFactory", return_value=factory):
            self.tap_control(panel.get("/io"))
            for clock in range(1, 30):
                panel.animate(panel.state, clock)
            self.assertEqual(render.call_count, 2)
            self.tap_control(panel.get("/io"))
            panel.draw(dict(panel.state, position=(12, 68, 0)))
            self.tap_control(panel.get("/io"))
            for clock in range(1, 50):
                panel.animate(panel.state, clock)
            self.assertEqual(render.call_count, 5)
            self.tap_control(panel.get("/io"))
            panel.animate(panel.state, 50)
            self.assertEqual(render.call_count, 5)

    def test_preview_drag_uses_eio_angles_and_reuses_the_registered_mesh(self):
        # Desktop coordinates can be screen pixels or GUI units; mobile Move is in GUI units.
        for platform, simulated, factor in ((0, False, 2), (0, False, 1), (0, True, 1), (1, False, 1)):
            with self.subTest(platform=platform, simulated=simulated, factor=factor):
                api, view = self.make_view(platform, simulated)
                view.on_push({"screenDef": view.screen})
                panel = view.panel
                factory = Mock()
                factory.CreateGame.return_value.GetScreenSize.return_value = (560, 420)
                factory.CreateRot.return_value.GetRot.return_value = (20, 45)
                bake = factory.CreateBlockGeometry.return_value.CombineBlockFromPosListToGeometry
                factory.CreateBlockInfo.return_value.GetBlock.return_value = ("minecraft:air", 0)
                mouse = factory.CreateActorMotion.return_value.GetMousePosition
                render = panel.get("/io_overlay/scene/machine").asNeteasePaperDoll.return_value.RenderEntity
                render.return_value = True
                desktop = platform == 0 and not simulated
                path = "/io_overlay/mouse" if desktop else "/io_overlay/drag"
                button = panel.get(path).asButton.return_value
                button.GetGlobalPosition.return_value = (46, 60)
                button.GetSize.return_value = (162, 76)
                if desktop:
                    # Deliver exactly the action named by the native JSON mapping.
                    class Binder:
                        BF_ButtonClick = 2
                        BF_ButtonClickDown = 1

                        @staticmethod
                        def binding(flag, name):
                            def decorate(callback):
                                callback.action = name
                                return callback
                            return decorate
                    api.GetUIScreenProxyCls = lambda: object
                    api.GetViewBinderCls = lambda: Binder
                    api.GetClientSystemCls = lambda: ClientSystem
                    client_module = load_client_module("EnderIOScripts.client", api)
                    path_name, class_name = client_module.PREVIEW_PROXY.rsplit(".", 1)
                    proxy = getattr(load_client_module(path_name, api), class_name)()
                    proxy.GetScreenName = lambda: view.screen
                    view.system.machine_views = {view.screen: view}
                    ui = json.loads((RESOURCES / "ui/enderio_machine_io.json").read_text())
                    target = next(row["mouse@enderio_common.picker_input"] for row in ui["io_overlay"]["controls"]
                                  if "mouse@enderio_common.picker_input" in row)
                    actions = {method.action: method for method in (proxy.rotate, proxy.pick)}
                    dispatch = {m["from_button_id"]: actions[m["to_button_id"]] for m in target["button_mappings"]}
                    down = dispatch["button.menu_select"]
                    pressed = panel.get(path + "/pressed").GetVisible
                    pressed.return_value = True
                else:
                    down = button.SetButtonTouchDownCallback.call_args.args[0]
                    move = button.SetButtonTouchMoveCallback.call_args.args[0]
                    up = button.SetButtonTouchUpCallback.call_args.args[0]

                def drag_to(x, y):
                    mouse.return_value = (x * factor, y * factor)
                    if platform or simulated:
                        move({"TouchPosX": x, "TouchPosY": y})
                    panel.io.preview.render_frame()

                with patch.object(api, "GetEngineCompFactory", return_value=factory):
                    self.tap_control(panel.get("/io"))
                    mouse.return_value = (100 * factor, 80 * factor)
                    down({"TouchPosX": 100, "TouchPosY": 80})
                    drag_to(135, 130)
                    pose = render.call_args.args[0]
                    self.assertAlmostEqual(pose["init_rot_y"], 45)
                    self.assertEqual(pose["init_rot_x"], 80)
                    # The native container can omit the UI Up on desktop.
                    if desktop:
                        pressed.return_value = False
                    else:
                        up({"TouchPosX": 135, "TouchPosY": 130})
                    draws = render.call_count
                    drag_to(120, 90)
                    self.assertEqual(render.call_count, draws)
                    if desktop:
                        pressed.return_value = True
                    down({"TouchPosX": 120, "TouchPosY": 90})
                    drag_to(85, 69)
                    self.assertAlmostEqual(render.call_args.args[0]["init_rot_y"], 135)
                    self.assertAlmostEqual(render.call_args.args[0]["init_rot_x"], 44)
                    draws = render.call_count
                    drag_to(52, 125)  # Bottom caption, beyond the old left edge.
                    drag_to(200, 98)  # Beyond the old right edge, alongside the side buttons.
                    self.assertEqual(render.call_count, draws + 2)
                    draws = render.call_count
                    drag_to(42, 69)  # Outside the entire black overlay.
                    if desktop:
                        pressed.return_value = False  # The pointer is off the native button.
                        drag_to(43, 69)
                        pressed.return_value = True
                    drag_to(90, 69)
                    self.assertEqual(render.call_count, draws)
                    yaw = render.call_args.args[0]["init_rot_y"]
                    drag_to(97, 69)
                    self.assertEqual(render.call_count, draws + 1)
                    self.assertAlmostEqual((yaw - render.call_args.args[0]["init_rot_y"]) % 360, 18)
                    drag_to(42, 69)
                    if desktop:
                        down({"ButtonState": 0})
                    else:
                        up({"TouchPosX": 42, "TouchPosY": 69})
                    draws = render.call_count
                    drag_to(95, 69)
                    drag_to(105, 69)
                    self.assertEqual(render.call_count, draws)
                    bake.assert_not_called()
                    self.assertEqual(view.system.sent, [])
                    if desktop:
                        # Some containers deliver the native Up before updating the pressed visual.
                        mouse.return_value = (127 * factor, 98 * factor)
                        down({"TouchEvent": 1, "TouchPosX": 127, "TouchPosY": 98})
                        down({"ButtonState": 0})
                        drag_to(130, 98)
                        self.assertEqual(render.call_count, draws)
                        with patch.object(panel.io.preview.drag, "pick") as pick:
                            dispatch["button.menu_secondary_select"]({"TouchPosX": 127, "TouchPosY": 98})
                            x, y = pick.call_args.args
                            self.assertAlmostEqual(x, 0)
                            self.assertAlmostEqual(y, 0)
                            self.assertEqual(pick.call_count, 1)
                    # Start a fresh gesture in each side margin and on the caption row.
                    for x, y in ((53, 85), (200, 85), (101, 128)):
                        mouse.return_value = (x * factor, y * factor)
                        down({"TouchPosX": x, "TouchPosY": y})
                        yaw = render.call_args.args[0]["init_rot_y"]
                        drag_to(x + 4, y)
                        self.assertAlmostEqual((yaw - render.call_args.args[0]["init_rot_y"]) % 360,
                                               4 * 720.0 / 280)
                        if desktop:
                            down({"ButtonState": 0})
                        else:
                            up({"TouchPosX": x + 4, "TouchPosY": y})

    def test_drag_stops_on_cancel_screen_exit_and_pop(self):
        api, view = self.make_view(1)
        factory = Mock()
        factory.CreateRot.return_value.GetRot.return_value = (-70, 0)
        factory.CreateBlockInfo.return_value.GetBlock.return_value = ("minecraft:air", 0)
        panel = view.panel
        button = panel.get("/io_overlay/drag").asButton.return_value
        button.GetGlobalPosition.return_value = (10, 20)
        button.GetSize.return_value = (94, 76)
        render = panel.get("/io_overlay/scene/machine").asNeteasePaperDoll.return_value.RenderEntity
        render.return_value = True
        down = button.SetButtonTouchDownCallback.call_args.args[0]
        move = button.SetButtonTouchMoveCallback.call_args.args[0]
        with patch.object(api, "GetEngineCompFactory", return_value=factory):
            self.tap_control(panel.get("/io"))
            for stop in (button.SetButtonTouchCancelCallback.call_args.args[0],
                         button.SetButtonScreenExitCallback.call_args.args[0],
                         lambda _: view.on_pop({"screenName": view.screen_name})):
                down({"TouchPosX": 55, "TouchPosY": 70})
                move({"TouchPosX": 60, "TouchPosY": 40})
                panel.io.preview.render_frame()
                self.assertEqual(render.call_args.args[0]["init_rot_x"], -80)
                stop({})
                draws = render.call_count
                move({"TouchPosX": 100, "TouchPosY": 85})
                panel.io.preview.render_frame()
                self.assertEqual(render.call_count, draws)

    def test_neighbor_retry_and_topology_changes_while_camera_is_idle(self):
        api, view = self.make_view(0)
        panel, factory = view.panel, Mock()
        factory.CreateRot.return_value.GetRot.return_value = (0, 0)
        below, north = (8, 63, 8), (8, 64, 7)
        world = {below: ("minecraft:grass", 0), north: ("minecraft:stone", 0)}
        factory.CreateBlockInfo.return_value.GetBlock.side_effect = lambda p: world.get(p)
        bake = factory.CreateBlockGeometry.return_value.CombineBlockFromPosListToGeometry
        terrain = panel.get("/io_overlay/scene/terrain")
        draw = terrain.asNeteasePaperDoll.return_value.RenderBlockGeometryModel
        draw.side_effect = [False, True, True]
        mesh = "enderio_stirling_io_preview_terrain"
        with patch.object(api, "GetEngineCompFactory", return_value=factory):
            self.tap_control(panel.get("/io"))
        preview = panel.io.preview
        preview.tick(10)
        preview.tick(20)
        self.assertEqual(draw.call_count, 2)
        bake.assert_called_once_with([below, north], mesh)
        self.assertEqual(preview.neighbors.pivot, (0, -0.5, -0.5))
        bake.reset_mock()
        world[north] = ("minecraft:obsidian", 0)
        preview.tick(30)
        bake.assert_called_once_with([below, north], mesh)
        world.clear()
        preview.tick(40)
        terrain.SetVisible.assert_called_with(False)
        preview.close()
        view.system.CreateClientEntityByTypeStr.assert_not_called()
        self.assertEqual(draw.call_count, 3)

    def test_conduit_remains_visible_when_terrain_cannot_be_baked(self):
        api, view = self.make_view(0)
        panel, factory = view.panel, Mock()
        factory.CreateRot.return_value.GetRot.return_value = (25, 45)
        factory.CreateBlockInfo.return_value.GetBlock.side_effect = lambda pos: {
            (8, 63, 8): ("minecraft:grass", 0), (8, 64, 9): ("enderio:conduit_bundle", 0)}.get(pos)
        view.system.display.preview_conduit.side_effect = lambda name, pos: (
            {"ports": 32} if name == "enderio:conduit_bundle" else None)
        bake = factory.CreateBlockGeometry.return_value.CombineBlockFromPosListToGeometry
        bake.return_value = None
        with patch.object(api, "GetEngineCompFactory", return_value=factory):
            self.tap_control(panel.get("/io"))
        preview = panel.io.preview
        for tick in (10, 20, 30, 40):
            preview.tick(tick)
        self.assertEqual(bake.call_count, 3)
        self.assertFalse(preview.neighbors.terrain.visible)
        self.assertTrue(preview.neighbors.conduits.visible)
        args = preview.scene_control("/conduits").asNeteasePaperDoll.return_value.RenderEntity.call_args.args[0]
        self.assertNotIn("entity_id", args)
        self.assertEqual(args["molang_dict"]["variable.eio_south_ports"], 32.0)

    def test_sustained_drag_submits_only_the_occupied_model_types_for_any_neighbor_count(self):
        for count, pipes in ((0, 0), (1, 0), (6, 0), (6, 3), (6, 6)):
            with self.subTest(count=count, pipes=pipes):
                api, view = self.make_view(1)
                panel, factory = view.panel, Mock()
                factory.CreateRot.return_value.GetRot.return_value = (0, 0)
                blocks = factory.CreateBlockInfo.return_value.GetBlock
                blocks.side_effect = ([("enderio:conduit_bundle", 0)] * pipes
                                      + [("minecraft:stone", 0)] * (count - pipes)
                                      + [("minecraft:air", 0)] * (6 - count))
                view.system.display.preview_conduit.side_effect = lambda name, pos: (
                    {"ports": 1, "arms": 4} if name == "enderio:conduit_bundle" else None)
                with patch.object(api, "GetEngineCompFactory", return_value=factory):
                    self.tap_control(panel.get("/io"))
                preview = panel.io.preview
                machine = preview.scene_control("/machine").asNeteasePaperDoll.return_value.RenderEntity
                ghost = preview.scene_control("/conduits").asNeteasePaperDoll.return_value.RenderEntity
                terrain = preview.scene_control("/terrain").asNeteasePaperDoll.return_value.RenderBlockGeometryModel
                terrain.reset_mock()
                machine.reset_mock()
                ghost.reset_mock()
                factory.CreateBlockGeometry.reset_mock()
                for unused in range(60):
                    preview.rotate(1 / 128.0, 1 / 256.0)
                    preview.rotate(1 / 128.0, 1 / 256.0)
                    preview.render_frame()
                preview.render_frame()
                self.assertEqual(machine.call_count, 60)
                self.assertEqual(ghost.call_count, 60 if pipes else 0)
                self.assertEqual(terrain.call_count, 60 if count > pipes else 0)
                if pipes:
                    for main_call, ghost_call in zip(machine.call_args_list, ghost.call_args_list):
                        for key in ("init_rot_x", "init_rot_y", "init_rot_z"):
                            self.assertEqual(main_call.args[0][key], ghost_call.args[0][key])
                self.assertEqual(blocks.call_count, 6)
                factory.CreateBlockGeometry.assert_not_called()
                view.system.CreateClientEntityByTypeStr.assert_not_called()
                preview.close()
                view.system.DestroyClientEntity.assert_not_called()

    def test_delayed_messages_cannot_revive_a_closed_or_replaced_session(self):
        api, view = self.make_view(0)
        opened = {"session": 7, "open": True}
        closed = {"session": 7, "closed": True}
        view.on_state(opened)
        view.on_push({"screenDef": view.screen})
        view.update()
        panel = view.panel
        with patch.object(panel, "draw") as draw:
            snapshot = {"session": 7, "energy": 100}
            view.on_state(snapshot)
            view.on_state(opened)
            self.assertIs(view.state, snapshot)
            self.assertIs(view.panel, panel)
            view.on_state(closed)
            view.on_state(snapshot)
            view.on_state(opened)
            draw.assert_called_once_with(snapshot)
        view.update()
        api.PopTopUI.assert_called_once_with()
        view.on_pop({"screenName": view.screen_name})
        view.on_state(opened)
        self.assertIsNone(view.state)
        next_open = {"session": 8, "open": True}
        view.on_state(next_open)
        view.on_state(opened)
        view.on_state(closed)
        self.assertIs(view.state, next_open)

    def test_machine_view_waits_for_native_container_and_ignores_an_old_session(self):
        api, view = self.make_view(0)
        view.panel = None
        view.on_state({"session": 7, "open": True})
        view.update()
        api.GetTopUINode.assert_not_called()
        view.on_push({"screenDef": view.screen})
        view.update()
        self.assertIsNotNone(view.panel)
        self.assertEqual(view.system.sent, [("MachineMenuAction", {"session": 7, "option": "ready"})])
        view.on_state({"session": 6, "closed": True})
        view.update()
        api.PopTopUI.assert_not_called()
        view.on_state({"session": 7, "closed": True})
        view.update()
        view.update()
        api.PopTopUI.assert_called_once_with()
        view.on_pop({"screenName": view.screen_name})
        self.assertEqual(view.system.sent[-1], ("MachineMenuAction", {"session": 7, "option": "close"}))
        self.assertIsNone(view.panel)

    def test_close_tab_keeps_native_close_mapping(self):
        for platform, simulate_touch in ((1, False), (0, True), (0, False)):
            with self.subTest(platform=platform, simulate_touch=simulate_touch):
                _, view = self.make_view(platform, simulate_touch)
                view.panel.get("/close_tab").SetVisible.assert_not_called()
                view.panel.get("/close_tab/close").asButton.assert_not_called()

    def test_desktop_energy_tooltip_uses_the_native_hover_renderer(self):
        _, view = self.make_view(0)
        panel = view.panel
        tooltip = panel.get_control("/tooltip_layer/hover")
        button = panel.get("/energy_hit").asButton.return_value
        hover_in = button.SetButtonHoverInCallback.call_args.args[0]
        hover_out = button.SetButtonHoverOutCallback.call_args.args[0]

        hover_in({})
        tooltip.SetVisible.assert_called_with(True)
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "13,120/64,000 µI"})
        panel.get("/efficiency").asLabel.return_value.SetText.assert_called_with("效率100％")

        panel.draw(dict(panel.state, energy=16120))
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "16,120/64,000 µI"})
        tooltip.SetPosition.assert_not_called()
        hover_out({})
        tooltip.SetVisible.assert_called_with(False)

    def test_touch_energy_tooltip_is_anchored_toggles_and_expires(self):
        for platform, simulate_touch in ((1, False), (0, True)):
            with self.subTest(platform=platform, simulate_touch=simulate_touch):
                _, view = self.make_view(platform, simulate_touch, installed=False)
                panel = view.panel
                panel.get_control("/tooltip_layer").GetGlobalPosition.return_value = (9, 6)
                tooltip = panel.get_control("/tooltip_layer/notice")
                text = panel.get_control("/tooltip_layer/notice/text")
                trigger = panel.get("/energy_hit")
                trigger.GetGlobalPosition.return_value = (240, 180)
                trigger.GetSize.return_value = (23, 46)
                button = trigger.asButton.return_value
                button.SetButtonHoverInCallback.assert_not_called()
                tap = button.SetButtonTouchUpCallback.call_args.args[0]
                with patch("time.time", return_value=10) as now:
                    text.GetSize.return_value = (90, 19)
                    tap({})
                    tooltip.SetVisible.assert_called_with(True)
                    x, y = tooltip.SetPosition.call_args.args[0]
                    self.assertEqual(x + 90 + 8, 240 - 9 - 4)
                    self.assertEqual(y + 19 + 8, 208)
                    text.asLabel.return_value.SetText.assert_called_with("缺少电容\n插入电容后机器才能工作", True)
                    text.GetSize.return_value = (78, 9)
                    panel.draw(dict(panel.state, installed=True))
                    text.asLabel.return_value.SetText.assert_called_with("13,120/64,000 µI", True)
                    tooltip.SetSize.assert_not_called()
                    tap({})
                    tooltip.SetVisible.assert_called_with(False)
                    self.tap_control(panel.get("/status"))
                    text.asLabel.return_value.SetText.assert_called_with("工作中", True)
                    tooltip.SetVisible.assert_called_with(True)
                    now.return_value = 12
                    panel.animate(panel.state, 1)
                    tooltip.SetVisible.assert_called_with(False)

    @staticmethod
    def tap_control(control):
        button = control.asButton.return_value
        button.SetButtonTouchUpCallback.call_args.args[0]({})

    def test_shared_redstone_picker_opens_without_changing_mode_and_confirms_choice(self):
        for platform, simulate_touch in ((1, False), (0, True), (0, False)):
            with self.subTest(platform=platform, simulate_touch=simulate_touch):
                _, view = self.make_view(platform, simulate_touch)
                view.state = {"session": 7}
                panel = view.panel
                trigger = panel.get("/redstone")
                overlay = panel.get_control("/redstone_overlay")
                picker = panel.get_control("/redstone_overlay/picker")
                viewport = panel.get_control("/tooltip_layer")
                viewport.GetGlobalPosition.return_value = (10, 8)
                viewport.GetSize.return_value = (276, 210)
                self.tap_control(trigger)
                overlay.SetVisible.assert_called_with(True)
                self.assertEqual(view.system.sent, [])
                picker.SetPosition.assert_called_once_with((151, 64))
                choice = panel.get_control("/redstone_overlay/picker/active_with_signal")
                if not panel.touch:
                    choice.asButton.return_value.SetButtonHoverInCallback.call_args.args[0]({})
                    panel.get_control("/tooltip_layer/hover").SetPropertyBag.assert_called_with({
                        "#hover_text": "收到信号时工作",
                    })
                self.tap_control(choice)
                self.assertEqual(view.system.sent[-1][1], {
                    "session": 7, "option": "redstone", "value": "active_with_signal",
                })
                overlay.SetVisible.assert_called_with(False)
                caption = panel.get_control("/tooltip_layer/notice/text").asLabel.return_value.SetText
                panel.draw(dict(panel.state))
                caption.assert_not_called()
                panel.draw(dict(panel.state, redstone="active_with_signal"))
                panel.get("/redstone/icon").asImage.return_value.SetSprite.assert_called_with(
                    "textures/ui/enderio/redstone_active_with_signal")
                if panel.touch:
                    caption.assert_called_once_with("收到信号时工作", True)
                viewport.GetSize.return_value = (225, 210)
                self.tap_control(trigger)
                picker.SetPosition.assert_called_with((127, 64))
                self.tap_control(panel.get_control("/redstone_overlay/dismiss"))
                overlay.SetVisible.assert_called_with(False)
                self.assertEqual(len(view.system.sent), 1)
