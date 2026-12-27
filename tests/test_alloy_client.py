import importlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, RESOURCES


class AlloyClientTests(unittest.TestCase):
    def make_view(self):
        node, client, api = make_client_screen()
        api.GetEngineCompFactory().CreateRecipe = lambda _: SimpleNamespace(GetRecipesByInput=lambda *args: [])
        api.GetTopUINode = Mock(return_value=node)
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api):
            alloy = importlib.import_module("EnderIOScripts.alloy.client")
            for name in ("machines.client.view", "machines.client.screen", "machines.client.ioconfig.overlay"):
                module = importlib.import_module("EnderIOScripts." + name)
                self.enterContext(patch.object(module, "clientApi", api))
            return alloy.AlloyView(client, ""), node

    def test_recipe_cache_waits_for_machine_state_before_counting_refresh_ticks(self):
        view, _ = self.make_view()
        view.on_state(dict(open=True, session=1))
        view.on_push({"screenDef": view.screen})
        with patch.object(view.recipes, "refresh") as refresh:
            for _ in range(3):
                view.update()
            refresh.assert_not_called()
            view.state = dict(view.state, installed=False)
            view.clock = 199
            view.update()
            view.update()
            refresh.assert_called_once_with()

    def test_both_flames_use_one_interpolated_value_without_redrawing_the_menu(self):
        view, node = self.make_view()
        view.on_state(dict(open=True, session=8))
        view.on_push({"screenDef": view.screen})
        view.update()
        full = dict(session=8, installed=True, energy=500, capacity=1000, progress=0.4,
                    mode="all", status="active", reasons=["active"], redstone="always_active",
                    position=(1, 2, 3), facing="west", faces={})
        with patch("time.time", return_value=1.0) as clock:
            view.on_state(full)
            clock.return_value = 1.1
            view.on_state(dict(session=8, progress_step=0.5))
            view.on_state(dict(session=7, progress_step=0.9))
            view.on_state(dict(session=8, progress_step=0.3))
            self.assertEqual(view.panel.tip_content("progress"), ("进度 50％",))
            view.panel.render_progress(1.25)
            for side in ("left", "right"):
                clip = view.panel.get("/progress_" + side).asImage().SetSpriteClipRatio
                self.assertAlmostEqual(clip.call_args.args[0], 0.55)
            view.panel.get("/energy").asImage().SetSpriteClipRatio.assert_called_once()
            view.on_state(dict(full, progress=0.5, status="disabled", reasons=["redstone"]))
            view.on_state(dict(session=8, progress_step=0.6))
            view.panel.render_progress(2.0)
            clip.assert_called_with(0.5)

    def test_native_open_mode_selection_and_server_confirmed_progress(self):
        view, node = self.make_view()
        view.on_state(dict(open=True, session=8))
        view.on_push({"screenDef": view.screen})
        view.update()
        self.assertEqual(view.system.sent[-1][1], {"option": "ready", "session": 8})
        snapshot = dict(session=8, installed=True, energy=500, capacity=1000, progress=0.4,
                        mode="all", status="active", reasons=["active"], redstone="always_active",
                        position=(1, 2, 3), facing="west", faces={})
        view.on_state(snapshot)
        get = node.GetBaseUIControl
        for side in ("left", "right"):
            get("/panel/progress_" + side).asImage().SetSpriteClipRatio.assert_called_with(0.6)
        get("/tooltip_layer").GetSize.return_value = (320, 240)
        get("/mode_overlay/picker").GetSize.return_value = (74, 30)
        get("/panel/mode").GetGlobalPosition.return_value = (154, 61)
        get("/panel/mode").GetSize.return_value = (16, 16)
        layout = Mock()
        layout.attach_mock(get("/mode_overlay/cycle").SetPosition, "cycle")
        layout.attach_mock(get("/mode_overlay/picker").SetPosition, "picker")
        layout.attach_mock(get("/mode_overlay").SetVisible, "visible")
        sent = len(view.system.sent)
        get("/panel/mode").asButton().SetButtonTouchUpCallback.call_args.args[0]({})
        self.assertEqual(len(view.system.sent), sent + 1)
        self.assertEqual(layout.mock_calls, [call.cycle((154, 61)), call.picker((126, 83)), call.visible(True)])
        self.assertEqual(view.system.sent[-1][1], {"session": 8, "option": "cycle_mode"})
        get("/mode_overlay/cycle").SetPosition.assert_called_with((154, 61))
        get("/mode_overlay/cycle").asButton().SetButtonTouchUpCallback.call_args.args[0]({})
        self.assertEqual([message[1]["option"] for message in view.system.sent[-2:]], ["cycle_mode", "cycle_mode"])
        get("/mode_overlay/picker/furnace").asButton().SetButtonTouchUpCallback.call_args.args[0]({})
        self.assertEqual(view.system.sent[-1][1], {"session": 8, "option": "mode", "value": "furnace"})
        view.on_state(dict(snapshot, mode="furnace"))
        view.on_state(dict(snapshot, mode="furnace"))
        furnace = get("/panel/background/furnace").SetVisible
        alloys = get("/panel/background/alloys").SetVisible
        furnace.assert_called_once_with(True)
        view.on_state(dict(snapshot, mode="alloys"))
        view.on_state(snapshot)
        self.assertEqual(furnace.call_args_list, [call(True), call(False)])
        self.assertEqual(alloys.call_args_list, [call(True), call(False)])
        get("/panel/background").asImage().SetSprite.assert_not_called()

    def test_native_input_output_and_capacitor_rules(self):
        view, _ = self.make_view()
        view.on_push({"screenDef": view.screen})
        view.state = {"installed": False, "inputs": [{}, {}, {}], "mode": "alloys"}
        for index, name, count, cancel in (
                (0, "minecraft:diamond_sword", 1, True), (0, "minecraft:iron_ingot", 24, False), (3, "minecraft:iron_ingot", 1, True),
                (4, "minecraft:iron_ingot", 1, True), (4, "enderio:double_layer_capacitor", 1, False),
                (4, "enderio:basic_capacitor", 2, True), (3, "minecraft:air", 0, False)):
            event = dict(collectionType="netease_container", collectionName="EnderIO Alloy Smelter",
                         collectionIndex=index, itemDict=dict(newItemName=name, count=count), cancel=False)
            view.on_put(event)
            self.assertEqual(event["cancel"], cancel)
        view.state = {"installed": True}
        event.update(cancel=False, itemDict=dict(newItemName="enderio:octadic_capacitor", count=1))
        view.on_add(event)
        self.assertTrue(event["cancel"])

    def test_native_try_add_and_put_check_live_recipe_mode_and_other_inputs(self):
        view, _ = self.make_view()
        view.on_push({"screenDef": view.screen})
        ore = {"newItemName": "example:ore", "count": 1}
        view.recipes.recipes.GetRecipesByInput = lambda name, *args: [{"output": "minecraft:iron_ingot"}] if name == "example:ore" else []
        for attempt in (view.on_put, view.on_add):
            for mode, other, rejected in (("all", {}, False), ("furnace", {}, False), ("alloys", {}, True),
                                          ("all", {"newItemName": "minecraft:egg", "count": 1}, True)):
                view.state = {"mode": mode, "inputs": [other, {}, {}]}
                event = dict(collectionType="netease_container", collectionName="EnderIO Alloy Smelter",
                             collectionIndex=1, itemDict=ore, cancel=False)
                attempt(event)
                self.assertEqual(event["cancel"], rejected)

    def test_close_button_stays_inside_safe_area_when_gui_scale_changes(self):
        view, node = self.make_view()
        view.on_state(dict(open=True, session=1))
        view.on_push({"screenDef": view.screen})
        get = node.GetBaseUIControl
        # The native layout initially shows the compact control until the size is known.
        sizes = [(182, 213), (320, 246), (320, 180), (320, 245), (320, 260), (160, 260)]
        expected = [False, True, False, False, True, False]
        for size, external in zip(sizes, expected):
            get("/tooltip_layer").GetSize.return_value = size
            view.update()
            self.assertEqual(view.panel.external_close, external)
            if size != sizes[0]:
                get("/panel/close_tab").SetVisible.assert_called_with(external)
                get("/panel/close_tab_join").SetVisible.assert_called_with(external)
                get("/compact_close_area").SetVisible.assert_called_with(not external)
            if size in ((320, 180), (320, 245)):
                get("/compact_close_area/close").SetFullPosition.assert_called_with(
                    "x", {"absoluteValue": -25 if size[1] == 180 else -5})

        ui = json.loads((RESOURCES / "ui/enderio_alloy.json").read_text(encoding="utf8"))
        layout = {key: value for row in ui["layout"]["controls"] for key, value in row.items()}
        compact = layout["compact_close_area"]
        self.assertEqual(compact["size"], ["100%", "100%"])
        self.assertEqual(compact["max_size"], layout["panel"]["size"])
        panel = {key: value for row in layout["panel"]["controls"] for key, value in row.items()}
        self.assertEqual(panel["close_tab@enderio_machine.close_tab"], {"visible": False})
        button = compact["controls"][0]["close@enderio_machine.close_tab"]
        x, y = button["offset"]
        w, h = button["size"]
        io_x, io_y = panel["io@enderio_machine_io.config_button"]["offset"]
        self.assertEqual(compact["max_size"][0] + x - w / 2, io_x + 8)
        self.assertGreaterEqual(y, 0)
        self.assertLess(y + h, io_y)

    def test_layout_matches_native_container_and_upstream_slot_positions(self):
        def load(path):
            return json.loads(path.read_text(encoding="utf8"))
        component = load(BLOCK_FILES["alloy_smelter"])["minecraft:block"]["components"]
        container = component["netease:block_container"]
        ui = load(RESOURCES / "ui/enderio_alloy.json")
        self.assertFalse(ui["progress@enderio_common.icon"]["clip_pixelperfect"])
        namespace, name = container["screen_name"].split(".")
        self.assertEqual(ui["namespace"], namespace)
        self.assertIn(name + "@common.inventory_screen_common", ui)
        panel = next(row["panel"] for row in ui["layout"]["controls"] if "panel" in row)
        slots = {ctrl["$slot"]: ctrl["offset"] for row in panel["controls"] for key, ctrl in row.items()
                 if key.endswith("@enderio_machine.slot")}
        self.assertEqual(slots, {0: [54, 37], 1: [79, 27], 2: [103, 37], 3: [79, 78], 4: [7, 88]})
        self.assertEqual(len(slots), container["container_size"])
        preview = load(RESOURCES / "entity/alloy_io_preview.entity.json")["minecraft:client_entity"]["description"]
        self.assertTrue((RESOURCES / (preview["textures"]["default"] + ".png")).is_file())
        registration = load(BEHAVIOR / "entities/alloy_io_preview.json")
        self.assertEqual(registration["minecraft:entity"]["description"]["identifier"], preview["identifier"])
