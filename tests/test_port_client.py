from collections import defaultdict
import importlib
import json
import struct
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_conduit_connections import BEHAVIOR, BLOCK_ID, RESOURCES


class ClientSystem:
    def __init__(self, namespace, name):
        self.events = {}
        self.sent = []

    def ListenForEvent(self, namespace, name, event, listener, handler):
        self.events[event] = lambda *args: getattr(listener, handler.__name__)(*args)

    def NotifyToServer(self, event, args):
        self.sent.append((event, args))


def make_port_screen(platform=0, simulate_touch=False):
    class ScreenNode:
        def __init__(self):
            self.controls = defaultdict(Mock)

        def GetBaseUIControl(self, path):
            return self.controls[path]

    client = ClientSystem("enderio", "client")
    api = ModuleType("mod.client.extraClientApi")
    api.GetSystem = lambda *_: client
    mouse = Mock(return_value=None)
    game = SimpleNamespace(GetScreenSize=lambda: (2800, 2100))
    factory = SimpleNamespace(CreateGame=lambda _: game,
                              CreateItem=lambda _: SimpleNamespace(GetPlayerAllItems=Mock(return_value=[None] * 36)),
                              CreateActorMotion=lambda _: SimpleNamespace(GetMousePosition=mouse))
    api.GetEngineCompFactory = lambda: factory
    api.GetLevelId = lambda: "test_level"
    api.GetLocalPlayerId = lambda: "test_player"
    api.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0))
    api.GetPlatform = lambda: platform
    api.IsTouchWithMouse = lambda: simulate_touch
    api.PopTopUI = Mock()
    mod, client_package = ModuleType("mod"), ModuleType("mod.client")
    mod.client = client_package
    client_package.extraClientApi = api
    modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
    with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
        screen_module = importlib.import_module("EnderIOScripts.port_screen")
        config = importlib.import_module("EnderIOScripts.conduits.item_config")
        state = dict(config.DEFAULT_ITEM_CONFIG, session=2, face="west")
        node = ScreenNode()
        screen = screen_module.ConduitPortScreen(client, node, "", state)
        screen.controls = node.controls
    return screen_module, screen, state, client, api, mouse


class PortClientTest(unittest.TestCase):
    def test_inventory_and_filter_editor_use_confirmed_port_state(self):
        screen_module, screen, state, client, api, _ = make_port_screen(1)
        for option in ("insert", "extract", "insert_channel", "extract_channel", "round_robin", "self_feed",
                       "redstone", "priority_up", "priority_down"):
            path = "/options/" + option
            screen.control(path).GetPosition.return_value = (0, 0)
            screen.control(path + "/icon").GetPosition.return_value = (0, 0)
        mode = screen.control("/filter_editor/mode")
        mode.GetGlobalPosition.return_value = (140, 70)
        mode.GetSize.return_value = (20, 20)
        screen.GetBaseUIControl("/tooltip_layer").GetSize.return_value = (420, 260)
        tip = screen.GetBaseUIControl("/tooltip_layer/tooltip/first_line").asLabel.return_value

        def tap(path):
            button = screen.control(path).asButton.return_value
            button.SetButtonTouchUpCallback.call_args.args[0]({"ButtonPath": "/panel" + path})

        with patch.object(screen_module, "clientApi", api):
            screen.Create()
            config = {"deny": False, "samples": [None] * 9}
            state = dict(state, filters={"insert_filter": config})
            screen.set_state(state)
            screen.control("/filter_slots/insert_config").SetVisible.assert_called_with(True)
            screen.control("/filter_slots/insert_target").SetVisible.assert_not_called()

            tap("/filter_slots/insert_config")
            action = client.sent[-1][1]
            self.assertEqual(action["option"], "filter_editor")
            self.assertEqual(action["value"], "insert_filter")
            state = dict(state, filter_editor="insert_filter")
            screen.set_state(dict(state, request_id=action["request_id"]))
            screen.control("/inventory").SetPosition.assert_called_with((22, 87))
            screen.control("/close").SetVisible.assert_called_with(False)
            tap("/filter_editor/mode")
            action = client.sent[-1][1]
            self.assertEqual(action["value"], {"field": "insert_filter", "deny": True})
            config = dict(config, deny=True)
            state = dict(state, filters={"insert_filter": config})
            screen.set_state(dict(state, request_id=action["request_id"]))
            screen.control("/filter_editor/mode/deny").SetVisible.assert_called_with(True)
            tip.SetText.assert_called_with("黑名单")
            samples = [None] * 8 + [["minecraft:apple", 0]]
            screen.set_state(dict(state, filters={"insert_filter": dict(config, samples=samples)}))
            screen.control("/filter_editor/samples/sample_8/item").asItemRenderer.return_value.SetUiItem.assert_called_with(
                "minecraft:apple", 0, False, {})
            tap("/filter_editor/clear")
            screen.control("/filter_editor/sample_targets").SetVisible.assert_called_with(False)
            tap("/filter_editor/samples/sample_8/clear_hit")
            action = client.sent[-1][1]
            self.assertEqual(action["value"], {"field": "insert_filter", "sample": 8})
            screen.set_state(dict(state, request_id=action["request_id"]))
            screen.control("/filter_editor/samples/sample_8/item").SetVisible.assert_called_with(False)
            tap("/filter_editor/back")
            screen.set_state(dict(state, filter_editor=None, request_id=client.sent[-1][1]["request_id"]))
            screen.control("/options").SetVisible.assert_called_with(True)
            screen.control("/inventory").SetPosition.assert_called_with((22, 112))
            screen.control("/close").SetVisible.assert_called_with(True)

            screen.set_state(dict(state, filter_editor="insert_filter"))
            tap("/filter_editor/close")
            api.PopTopUI.assert_called_once_with()
            screen.set_state(dict(state, filters={}, filter_editor=None))
            screen.control("/filter_slots/insert_config").SetVisible.assert_called_with(False)
            screen.control("/filter_slots/insert_target").SetVisible.assert_not_called()
            screen.control("/filter_slots/extract_target").asButton.assert_not_called()

    def test_port_buttons_supply_the_common_button_press_event(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        definitions = {key.split("@", 1)[0]: (key, value) for key, value in layout.items()}
        for name in ("touch_area", "icon_button", "priority_button", "swatch", "redstone_choice",
                     "close_button", "picker_input", "channel_trigger", "touch_redstone_choice", "filter_icon_button",
                     "filter_config_button", "filter_close_button"):
            with self.subTest(template=name):
                press_event = None
                template = name
                while True:
                    key, definition = definitions[template]
                    press_event = press_event or definition.get("$pressed_button_name|default")
                    parent = key.split("@", 1)[1]
                    if parent == "common.button":
                        break
                    template = parent.removeprefix("enderio_port.")
                self.assertEqual(press_event, "button.enderio_port_action")

    def test_filter_editor_close_target_fits_the_header(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        editor = layout["filter_editor"]
        controls = {name: value for child in editor["controls"] for name, value in child.items()}
        x, y = controls["close@enderio_port.filter_close_button"]["offset"]
        close = layout["filter_close_button@enderio_port.port_button"]
        width, height = close["size"]
        self.assertEqual(close["size"], [24, 18])
        self.assertGreaterEqual(min(x, y), 0)
        self.assertLessEqual(x + width, editor["size"][0])
        self.assertLess(y + height, controls["sample_targets"]["offset"][1])
        back_y = controls["back@enderio_port.filter_icon_button"]["offset"][1]
        back_height = layout["filter_icon_button@enderio_port.port_button"]["size"][1]
        self.assertEqual(y + height / 2, back_y + back_height / 2)

    def test_port_panel_protects_its_visible_surfaces_with_native_input(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        no_drop = layout["container_no_drop@common.root_panel"]
        self.assertEqual(no_drop["size"], ["100%", "100%"])
        screen = {name: value for child in layout["port_panel"]["controls"] for name, value in child.items()}
        panel = {name: value for child in screen["panel"]["controls"] for name, value in child.items()}
        for name in ("background", "tab"):
            self.assertIn({"no_drop@enderio_port.container_no_drop": {}},
                          panel[name + "@enderio_port.atlas_slice"]["controls"])
        self.assertNotIn("no_drop@enderio_port.container_no_drop", screen)
        self.assertIn({"no_drop@enderio_port.container_no_drop": {}}, layout["filter_editor"]["controls"])
        filter_controls = {name.split("@", 1)[0] for child in layout["filter_slots"]["controls"] for name in child}
        self.assertNotIn("quick_install", filter_controls)
        for picker, size in ((panel["redstone_picker"], [96, 30]),
                             (layout["channel_picker"], ["100%", "100%"]),
                             (layout["touch_redstone_picker"], ["100%", "100%"])):
            children = {name: value for child in picker["controls"] for name, value in child.items()}
            surface = children["frame_input@enderio_port.container_no_drop"]
            frame = children["frame@enderio_port.icon"]
            self.assertEqual(surface.get("size", no_drop["size"]), size)
            self.assertEqual(surface.get("offset", [0, 0]), frame.get("offset", [0, 0]))

    def test_port_screen_selects_channels_independently_and_sends_relative_priority(self):
        screen_module, screen, state, client, api, mouse = make_port_screen()
        api_patch = patch.object(screen_module, "clientApi", api)
        api_patch.start()
        self.addCleanup(api_patch.stop)
        screen.Create()
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        panel = next(control["panel"] for control in layout["port_panel"]["controls"] if "panel" in control)
        self.assertEqual(panel["size"], [206, 195])
        palette = next(control["palette"] for control in panel["controls"] if "palette" in control)
        self.assertFalse(palette["visible"])
        self.assertFalse(panel["clips_children"])
        channel_picker = layout["channel_picker"]
        self.assertEqual(channel_picker["$picker_size|default"], [118, 96])
        self.assertEqual(channel_picker["$swatches_offset|default"], [0, 0])
        touch_palette = palette["controls"][1]["touch_picker@enderio_port.channel_picker"]
        self.assertEqual(touch_palette["$picker_size"], [118, 112])
        self.assertEqual(touch_palette["$swatches_offset"], [0, 16])
        self.assertIn({"swatches@enderio_port.channel_swatches": {"offset": "$swatches_offset"}},
                      channel_picker["controls"])
        swatches = [(key, value) for entry in layout["channel_swatches"]["controls"] for key, value in entry.items()
                    if key.endswith(".swatch")]
        self.assertEqual([key.split("@")[0] for key, _ in swatches], list(screen_module.CHANNELS))
        for index, (key, swatch) in enumerate(swatches):
            self.assertEqual(swatch["offset"], [6 + 22 * (index % 5), 6 + 22 * (index // 5)])
            channel = key.split("@")[0]
            self.assertEqual(swatch["$icon"], "textures/ui/enderio/dye_color/" + channel)
            self.assertTrue((RESOURCES / (swatch["$icon"] + ".png")).is_file())
        for frame_path, size in ((channel_picker["$picker_frame|default"], [118, 96]),
                                 (touch_palette["$picker_frame"], [118, 112])):
            channel_frame_png = (RESOURCES / (frame_path + ".png")).read_bytes()
            self.assertEqual(list(struct.unpack(">II", channel_frame_png[16:24])), size)
        picker = next(control["redstone_picker"] for control in panel["controls"] if "redstone_picker" in control)
        picker_frame = next(control["frame@enderio_port.icon"] for control in picker["controls"]
                            if "frame@enderio_port.icon" in control)
        frame_png = (RESOURCES / (picker_frame["texture"] + ".png")).read_bytes()
        self.assertEqual(list(struct.unpack(">II", frame_png[16:24])), picker_frame["size"])
        choices = [(key.split("@")[0], value) for control in picker["controls"] for key, value in control.items()
                   if key.endswith("@enderio_port.redstone_choice")]
        self.assertEqual([mode for mode, _ in choices],
                         list(screen_module.redstone_control.MODES))
        self.assertEqual([value["offset"] for _, value in choices], [[x, 75] for x in (79, 101, 123, 145)])
        choice_template = layout["redstone_choice@enderio_port.icon_button"]
        self.assertEqual(choice_template["size"], [18, 18])
        self.assertEqual(choice_template["$icon_offset"], [1, 1])
        self.assertEqual(dict(choices)["active_with_signal"]["$icon_offset"], [1, 1.5])
        self.assertEqual(layout["icon"]["anchor_from"], "top_left")
        self.assertEqual(layout["icon"]["anchor_to"], "top_left")
        options = next(control["options"]["controls"] for control in panel["controls"] if "options" in control)
        option_layout = {key.split("@")[0]: value for control in options for key, value in control.items()}
        for name in ("insert", "extract"):
            self.assertEqual(option_layout[name]["$icon_offset"], [0.5, -0.5])
        close_key = "close@enderio_port.close_button"
        close_offset = next(control[close_key]["offset"] for control in panel["controls"] if close_key in control)
        close_template = layout["close_button@enderio_port.port_button"]
        self.assertEqual(close_template["size"], [34, 34])
        self.assertGreater(close_template["layer"], layout["redstone_choice@enderio_port.icon_button"]["layer"])
        dismiss_layout = next(control["palette_dismiss@enderio_port.picker_input"]
                              for control in layout["port_panel"]["controls"]
                              if "palette_dismiss@enderio_port.picker_input" in control)
        self.assertEqual(dismiss_layout["size"], ["100%", "100%"])
        self.assertGreater(channel_picker["layer"], dismiss_layout["layer"])
        self.assertGreater(close_template["layer"], channel_picker["layer"] + layout["swatch@enderio_port.port_button"]["layer"])
        self.assertLessEqual(close_offset[0] + close_template["size"][0], panel["size"][0])
        tab = next(control["tab_icon@enderio_port.icon"] for control in panel["controls"]
                   if "tab_icon@enderio_port.icon" in control)
        for face in close_template["controls"]:
            image, = face.values()
            png = (RESOURCES / (image["texture"] + ".png")).read_bytes()
            self.assertEqual(list(struct.unpack(">II", png[16:24])), image["size"])
            self.assertEqual(image["size"], [15, 15])
            close_y = close_offset[1] + close_template["size"][1] / 2 + image["offset"][1]
            self.assertEqual(close_y, tab["offset"][1] + tab["size"][1] / 2)

        def touch(path, parent="/panel"):
            path = parent + path
            control = screen.controls[path]
            callback = control.asButton.return_value.SetButtonTouchUpCallback.call_args.args[0]
            callback({"ButtonPath": "/screen" + path})

        def hover(path, x=240, y=85):
            button = screen.controls["/panel" + path].asButton.return_value
            callback = button.SetButtonHoverInCallback.call_args.args[0]
            callback({"ButtonPath": "/screen/panel" + path, "TouchPosX": x, "TouchPosY": y})

        def leave(path):
            button = screen.controls["/panel" + path].asButton.return_value
            callback = button.SetButtonHoverOutCallback.call_args.args[0]
            callback({"ButtonPath": "/screen/panel" + path})

        root = screen.controls["/panel"]
        root.GetGlobalPosition.return_value = (100, 50)
        root.GetSize.return_value = (206, 195)
        popup = screen.controls["/panel/palette/picker"]
        popup.GetSize.return_value = (118, 96)
        dismiss = screen.controls["/palette_dismiss"]
        dismiss.GetSize.return_value = (406, 295)
        for field, x in (("insert_channel", 22), ("extract_channel", 112)):
            trigger = screen.controls["/panel/options/" + field]
            trigger.GetPosition.return_value = (x, 27)
            trigger.GetSize.return_value = (16, 16)
        screen.controls["/tooltip_layer"].GetSize.return_value = (400, 300)
        tooltip = screen.controls["/tooltip_layer/tooltip"]
        tooltip_background = screen.controls["/tooltip_layer/tooltip/background"]
        first_line = screen.controls["/tooltip_layer/tooltip/first_line"]
        second_line = screen.controls["/tooltip_layer/tooltip/second_line"]
        first_text = first_line.asLabel.return_value.SetText
        second_text = second_line.asLabel.return_value.SetText
        background, = layout["tooltip"]["controls"][0].values()
        text_layout = layout["tooltip_line@enderio_port.label"]
        self.assertNotIn("base_size", background)
        self.assertNotIn("nineslice_size", background)
        self.assertEqual(layout["label"]["anchor_from"], "top_left")
        self.assertEqual(layout["label"]["anchor_to"], "top_left")
        self.assertEqual(text_layout["text_alignment"], "center")
        metadata = json.loads((RESOURCES / (background["texture"] + ".json")).read_text())
        png = (RESOURCES / (background["texture"] + ".png")).read_bytes()
        self.assertEqual(metadata["nineslice_size"], [2, 2, 2, 2])
        self.assertEqual(metadata["base_size"], list(struct.unpack(">II", png[16:24])))
        tooltip_layer = next(control["tooltip_layer"] for control in layout["port_panel"]["controls"]
                             if "tooltip_layer" in control)
        self.assertEqual(tooltip_layer["size"], ["100%", "100%"])
        self.assertNotIn("follows_cursor", tooltip_layer)
        self.assertEqual(tooltip_layer["controls"], [{"tooltip@enderio_port.tooltip": {}}])
        hover("/options/round_robin", 0, 0)
        tooltip.SetPosition.assert_not_called()
        tooltip.SetVisible.assert_called_with(False)
        hover("/options/round_robin")
        tooltip.SetPosition.assert_called_once_with((244, 89))
        mouse.return_value = (0, 0)
        screen.on_render_tick()
        tooltip.SetPosition.assert_called_once_with((244, 89))
        mouse.return_value = (244 * 7, 91 * 7)
        screen.Update()
        tooltip.SetPosition.assert_called_once_with((244, 89))
        screen.on_render_tick()
        tooltip.SetPosition.assert_called_with((248, 95))
        mouse.return_value = (248 * 7, 93 * 7)
        screen.on_render_tick()
        tooltip.SetPosition.assert_called_with((252, 97))
        mouse.return_value = None
        screen.on_render_tick()
        tooltip.SetPosition.assert_called_with((252, 97))
        tooltip.SetSize.assert_called_with((44, 17))
        tooltip_background.SetSize.assert_called_with((44, 17))
        first_line.SetSize.assert_called_with((36, 11))
        first_line.SetPosition.assert_called_with((4, 4))
        first_text.assert_called_with("轮送禁用")
        second_line.SetVisible.assert_called_with(False)
        screen.set_state(dict(state, round_robin=True))
        first_text.assert_called_with("轮送启用")
        leave("/options/round_robin")
        tooltip.SetVisible.assert_called_with(False)
        mouse.reset_mock()
        screen.on_render_tick()
        mouse.assert_not_called()
        screen.set_state(state)
        hover("/options/self_feed", 266, 85)
        tooltip.SetPosition.assert_called_with((270, 89))
        mouse.return_value = (270, 89)
        screen.on_render_tick()
        tooltip.SetPosition.assert_called_with((274, 93))
        tooltip.SetSize.assert_called_with((53, 17))
        leave("/options/self_feed")

        touch("/options/insert_channel")
        screen.controls["/panel/palette"].SetVisible.assert_called_with(True)
        screen.controls["/panel/options"].SetVisible.assert_not_called()
        dismiss.SetVisible.assert_called_with(True)
        popup.SetPosition.assert_called_with((-28, 49))
        screen.controls["/panel/palette/picker/frame_input"].asButton.assert_not_called()
        self.assertEqual(client.sent, [])
        hover("/palette/picker/swatches/blue")
        first_text.assert_called_with("蓝色")
        hover("/options/round_robin")
        first_text.assert_called_with("蓝色")
        touch("/palette/picker/swatches/blue")
        screen.controls["/panel/palette"].SetVisible.assert_called_with(False)
        dismiss.SetVisible.assert_called_with(False)
        tooltip.SetVisible.assert_called_with(False)
        touch("/options/extract_channel")
        popup.SetPosition.assert_called_with((62, 49))
        touch("/palette/insert_channel")
        popup.SetPosition.assert_called_with((-28, 49))
        root.GetGlobalPosition.return_value = (10, 8)
        dismiss.GetSize.return_value = (226, 211)
        screen.Update()
        popup.SetPosition.assert_called_with((-8, 49))
        touch("/palette/extract_channel")
        touch("/palette/picker/swatches/red")
        touch("/options/step")
        touch("/options/priority_down")
        touch("/options/round_robin")
        touch("/options/self_feed")
        self.assertEqual([event for _, event in client.sent], [
            {"session": 2, "option": "insert_channel", "value": "blue"},
            {"session": 2, "option": "extract_channel", "value": "red"},
            {"session": 2, "option": "priority_step", "value": -10},
            {"session": 2, "option": "round_robin", "value": True},
            {"session": 2, "option": "self_feed", "value": True},
        ])
        screen.set_state(dict(state, insert_channel="blue", extract_channel="red", priority=-10, round_robin=True))
        screen.controls["/panel/options/insert_channel/icon"].asImage.return_value.SetSprite.assert_called_with(
            "textures/ui/enderio/dye_color/blue")
        screen.controls["/panel/options/step/label"].asLabel.return_value.SetText.assert_called_with("-10 ×10")
        screen.controls["/panel/options/round_robin/icon"].asImage.return_value.SetSprite.assert_called_with(
            "textures/ui/enderio/round_robin_enabled")

        touch("/options/redstone")
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {
            "session": 2, "option": "extract_redstone_control", "value": "active_with_signal",
        }))
        screen.controls["/panel/redstone_picker"].SetVisible.assert_called_with(True)
        screen.controls["/panel/options"].SetVisible.assert_not_called()
        screen.set_state(dict(state, extract_redstone_control="active_with_signal"))
        screen.controls["/panel/options/redstone/icon"].SetPosition.assert_called_with((0, 0.5))
        hover("/redstone_picker/cycle")
        first_text.assert_called_with("红石模式")
        second_text.assert_called_with("收到信号工作")
        tooltip.SetSize.assert_called_with((62, 28))
        tooltip_background.SetSize.assert_called_with((62, 28))
        first_line.SetSize.assert_called_with((54, 11))
        second_line.SetSize.assert_called_with((54, 11))
        second_line.SetPosition.assert_called_with((4, 15))
        second_line.SetVisible.assert_called_with(True)
        screen.set_state(dict(state, extract_redstone_control="active_without_signal"))
        second_text.assert_called_with("收到信号不工作")
        tooltip_background.SetSize.assert_called_with((71, 28))
        first_line.SetSize.assert_called_with((63, 11))
        second_line.SetSize.assert_called_with((63, 11))
        hover("/redstone_picker/always_active", 189, 135)
        tooltip.SetPosition.assert_called_with((193, 139))
        tooltip_background.SetSize.assert_called_with((44, 17))
        first_line.SetSize.assert_called_with((36, 11))
        second_line.SetVisible.assert_called_with(False)
        first_text.assert_called_with("始终工作")
        hover("/redstone_picker/never_active")
        leave("/redstone_picker/always_active")
        tooltip.SetVisible.assert_called_with(True)
        first_text.assert_called_with("从不工作")
        touch("/redstone_picker/never_active")
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {
            "session": 2, "option": "extract_redstone_control", "value": "never_active",
        }))
        screen.controls["/panel/redstone_picker"].SetVisible.assert_called_with(True)
        screen.set_state(dict(state, extract_redstone_control="never_active"))
        screen.controls["/panel/options/redstone/icon"].asImage.return_value.SetSprite.assert_called_with(
            "textures/ui/enderio/redstone_never_active")
        screen.controls["/panel/options/redstone/icon"].SetPosition.assert_called_with((0, 0))
        touch("/redstone_picker/cycle")
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {
            "session": 2, "option": "extract_redstone_control", "value": "always_active",
        }))
        sent = len(client.sent)
        screen.controls["/panel/redstone_picker/frame_input"].asButton.assert_not_called()
        screen.controls["/panel/redstone_picker"].SetVisible.assert_called_with(True)
        touch("/redstone_picker/dismiss")
        tooltip.SetVisible.assert_called_with(False)
        screen.controls["/panel/redstone_picker"].SetVisible.assert_called_with(False)
        screen.controls["/panel/options"].SetVisible.assert_not_called()
        self.assertEqual(len(client.sent), sent)

        close_button = screen.controls["/panel/close"].asButton.return_value
        close_button.AddTouchEventParams.assert_called_once_with({"isSwallow": True})
        touch("/close")
        touch("/options/insert_channel")
        touch("/close")
        touch("/palette_dismiss", parent="")
        touch("/options/redstone")
        touch("/close")
        self.assertEqual(api.PopTopUI.call_count, 3)

    def test_touch_pickers_keep_json_positions_and_report_confirmed_settings(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        panel = next(control["panel"] for control in layout["port_panel"]["controls"] if "panel" in control)
        main_options = next(entry["options"]["controls"] for entry in panel["controls"] if "options" in entry)
        self.assertFalse(layout["touch_selection@enderio_port.icon"]["visible"])
        self.assertIn({"selected@enderio_port.touch_selection": {"anchor_from": "top_right", "anchor_to": "top_right"}},
                      layout["swatch@enderio_port.port_button"]["controls"])
        self.assertIn({"selected@enderio_port.touch_selection": {"offset": [21, 2]}},
                      layout["touch_redstone_choice@enderio_port.port_button"]["controls"])
        for platform, simulate_touch in ((1, False), (0, True)):
            with self.subTest(platform=platform, simulate_touch=simulate_touch):
                screen_module, screen, state, client, api, mouse = make_port_screen(platform, simulate_touch)
                for entry in main_options:
                    key, data = next(iter(entry.items()))
                    if not key.endswith((".icon_button", ".priority_button")):
                        continue
                    name = key.split("@")[0]
                    path = "/options/" + name
                    control = screen.control(path)
                    control.GetPosition.return_value = tuple(data["offset"])
                    control.GetGlobalPosition.return_value = tuple(data["offset"])
                    control.GetSize.return_value = (18, 18)
                    control.SetPosition.side_effect = lambda position, control=control: setattr(
                        control.GetPosition, "return_value", position)
                    screen.control(path + "/icon").GetPosition.return_value = tuple(data.get("$icon_offset", (0, 0)))
                for field in screen_module.CHANNEL_FIELDS:
                    screen.control("/palette/" + field).GetPosition.return_value = (0, 0)
                    screen.control("/options/" + field).GetSize.return_value = (18, 18)
                    screen.control("/options/" + field).GetGlobalPosition.return_value = (78, 53)
                screen.control("/options/step").GetGlobalPosition.return_value = (62, 47)
                screen.control("/options/step").GetSize.return_value = (28, 16)
                palette = "/palette/touch_picker"
                swatches = palette + "/swatches"
                for entry in layout["channel_swatches"]["controls"]:
                    key = next(iter(entry))
                    if key.endswith(".swatch"):
                        swatch = screen.control(swatches + "/" + key.split("@")[0])
                        swatch.GetPosition.return_value = (0, 0)
                screen.control(palette).GetSize.return_value = (118, 112)
                screen.control("").GetGlobalPosition.return_value = (2, 6)
                screen.controls["/palette_dismiss"].GetSize.return_value = (226, 208)
                screen.controls["/tooltip_layer"].GetSize.return_value = (226, 208)
                def tap(path):
                    control = screen.control(path).asButton.return_value
                    callback = control.SetButtonTouchUpCallback.call_args.args[0]
                    callback({"ButtonPath": "/screen/panel" + path})

                def last_request():
                    return client.sent[-1][1]["request_id"]

                with patch.object(screen_module, "clientApi", api):
                    screen.Create()
                    screen.control("/options/round_robin").SetSize.assert_called_once_with((18, 18))
                    screen.control("/options/round_robin").SetPosition.assert_called_once_with((131, 26))
                    screen.control("/options/round_robin/default").SetPosition.assert_called_once_with((1, 1))
                    screen.control("/options/round_robin").asButton.return_value.AddHoverEventParams.assert_not_called()
                    screen.on_render_tick()
                    mouse.assert_not_called()

                    tap("/options/insert_channel")
                    screen.control("/palette/picker").SetVisible.assert_called_with(False)
                    screen.control(palette).SetVisible.assert_called_with(True)
                    screen.control("/palette/insert_channel").SetPosition.assert_called_with((21, 26))
                    screen.control(palette).SetPosition.assert_called_with((0, 50))
                    current = screen.control(palette + "/current").asLabel.return_value.SetText
                    current.assert_called_with("当前：绿色")
                    screen.control(palette + "/channel_title").asLabel.return_value.SetText.assert_called_with("存入频道")
                    screen.control(swatches + "/green/selected").SetVisible.assert_called_once_with(True)
                    self.assertEqual(set(screen_module.COLOR_CAPTIONS), set(screen_module.CHANNELS))
                    for channel in screen_module.CHANNELS:
                        swatch = screen.control(swatches + "/" + channel)
                        swatch.GetPosition.assert_not_called()
                        swatch.SetPosition.assert_not_called()
                        screen.control(swatches + "/" + channel + "/selected").SetPosition.assert_not_called()
                    screen.set_state(dict(state, insert_channel="red"))
                    current.assert_called_with("当前：红色")
                    screen.control(swatches + "/green/selected").SetVisible.assert_called_with(False)
                    screen.control(swatches + "/red/selected").SetVisible.assert_called_once_with(True)
                    tap(swatches + "/blue")
                    notice = screen.controls["/tooltip_layer/tooltip"].SetVisible
                    notice.assert_called_with(False)
                    self.assertEqual(client.sent[-1], ("ConduitPortAction", {
                        "session": 2, "option": "insert_channel", "value": "blue", "request_id": 1}))
                    state = dict(state, insert_channel="blue")
                    screen.set_state(state)
                    notice.assert_called_with(False)
                    screen.set_state(dict(state, request_id=last_request()))
                    notice.assert_called_with(True)
                    caption = screen.controls["/tooltip_layer/tooltip/first_line"].asLabel.return_value.SetText
                    caption.assert_called_with("蓝色")
                    with patch.object(screen_module.time, "time", return_value=screen.touch_notice_until):
                        screen.Update()
                    notice.assert_called_with(False)

                    sent = list(client.sent)
                    tap("/options/redstone")
                    self.assertEqual(client.sent, sent)
                    screen.control("/redstone_picker").SetVisible.assert_called_with(False)
                    screen.control("/touch_redstone_picker").SetVisible.assert_called_with(True)
                    screen.control("/touch_redstone_picker/always_active/selected").SetVisible.assert_called_once_with(True)
                    tap("/touch_redstone_picker/active_with_signal")
                    self.assertEqual(client.sent[-1], ("ConduitPortAction", {
                        "session": 2, "option": "extract_redstone_control", "value": "active_with_signal", "request_id": 2}))
                    screen.control("/touch_redstone_picker").SetVisible.assert_called_with(False)
                    state = dict(state, extract_redstone_control="active_with_signal")
                    screen.set_state(dict(state, request_id=last_request()))
                    caption.assert_called_with("有信号时工作")

                    for field, text in (("round_robin", "轮送启用"), ("self_feed", "自供给启用"),
                                        ("insert", "存入启用"), ("extract", "提取禁用")):
                        caption.reset_mock()
                        tap("/options/" + field)
                        screen.set_state(state)
                        caption.assert_not_called()
                        state = dict(state, **{field: not state[field]})
                        screen.set_state(dict(state, request_id=last_request()))
                        caption.assert_called_once_with(text)

                    tap("/options/round_robin")
                    state = dict(state, round_robin=False)
                    screen.set_state(dict(state, request_id=last_request()))
                    caption.assert_called_with("轮送禁用")

                    tap("/options/step")
                    caption.assert_called_with("调整步长 ×10")
                    tap("/options/priority_down")
                    earlier_priority = last_request()
                    tap("/options/priority_down")
                    screen.set_state(dict(state, priority=-10, request_id=earlier_priority))
                    notice.assert_called_with(False)
                    state = dict(state, priority=-20)
                    screen.set_state(dict(state, request_id=last_request()))
                    caption.assert_called_with("优先级 -20")

                    tap("/options/priority_up")
                    first_step = last_request()
                    tap("/options/round_robin")
                    round_robin = last_request()
                    tap("/options/priority_up")
                    second_step = last_request()
                    tap("/options/redstone")
                    screen.control("/touch_redstone_picker/always_active/selected").SetVisible.assert_called_with(False)
                    screen.control("/touch_redstone_picker/active_with_signal/selected").SetVisible.assert_called_once_with(True)
                    caption.reset_mock()
                    screen.set_state(dict(state, priority=-10, request_id=first_step))
                    caption.assert_not_called()
                    state = dict(state, priority=-10, round_robin=True)
                    screen.set_state(dict(state, request_id=round_robin))
                    caption.assert_called_once_with("轮送启用")
                    state = dict(state, priority=0)
                    screen.set_state(dict(state, request_id=second_step))
                    caption.assert_called_with("优先级 0")
                    screen.controls["/tooltip_layer/tooltip"].SetPosition.assert_called_with((62, 27))

                    tap("/touch_redstone_picker/never_active")
                    caption.reset_mock()
                    screen.set_state(dict(state, request_id=last_request(), rejected=True))
                    caption.assert_not_called()
                    self.assertEqual(screen.pending_touch_settings, {})

    def test_camera_hit_sends_port_open_and_reply_binds_to_native_screen(self):
        game = SimpleNamespace(GetCurrentDimension=lambda: 0)
        player = SimpleNamespace(held=None, sneaking=False)
        camera = SimpleNamespace(
            GetPosition=lambda: (6.5, 64.75, 5.5),
            GetForward=lambda: (0.2, 0, 1),
            PickFacing=lambda: {"type": "None"},
        )
        writes = []
        def set_molang(*args):
            writes.append(args)
            return len(writes) > 1

        blocks = SimpleNamespace(SetBlockEntityMolangValue=set_molang)
        factory = SimpleNamespace(
            CreateCamera=lambda _: camera, CreateGame=lambda _: game, CreateBlockInfo=lambda _: blocks,
            CreateItem=lambda _: SimpleNamespace(GetCarriedItem=lambda: player.held),
            CreatePlayer=lambda _: SimpleNamespace(isSneaking=lambda: player.sneaking),
            CreateQueryVariable=lambda _: SimpleNamespace(Register=lambda *_: False),
            CreateBlockUseEventWhiteList=lambda _: SimpleNamespace(AddBlockItemListenForUseEvent=lambda _: True),
        )
        api = ModuleType("mod.client.extraClientApi")
        api.GetEngineCompFactory = lambda: factory
        api.GetEngineNamespace = lambda: "engine"
        api.GetEngineSystemName = lambda: "client"
        api.GetLevelId = lambda: "test"
        api.GetLocalPlayerId = lambda: "player"
        api.GetClientSystemCls = lambda: ClientSystem
        native_node = Mock()
        api.GetTopUINode = Mock(return_value=native_node)
        api.PopTopUI = Mock()
        mod, client = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client
        client.extraClientApi = api
        modules = {"mod": mod, "mod.client": client, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            client_module = importlib.import_module("EnderIOScripts.client")
            client = client_module.EnderIOClient("enderio", "client")

        client.events["UiInitFinished"]({})
        model_event = {"blockName": BLOCK_ID, "dimensionId": 0, "posX": 7, "posY": 64, "posZ": 8}
        client.events["ModBlockEntityLoadedClientEvent"](model_event)
        client.events["OnScriptTickClient"]()
        self.assertEqual(client.sent, [])
        client.events["OnLocalPlayerStopLoading"]({})
        client.events["OnScriptTickClient"]()
        self.assertEqual(client.sent, [("ConduitPortInterest", {"chunk": [0, 0, 0]})])
        # The renderer can still be unavailable when the server snapshot arrives.
        client.events["ConduitPortAppearance"](
            {"chunk": [0, 0, 0], "snapshot": True, "ports": [[7, 64, 8, 512, 0, 983040]]})
        self.assertEqual(writes, [((7, 64, 8), "variable.enderio_insert_colors", 0.0)])
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])

        for _ in range(5):
            client.events["OnScriptTickClient"]()
        self.assertEqual(writes[-3:], [((7, 64, 8), "variable.enderio_extract_colors", 983040.0),
                                       ((7, 64, 8), "variable.enderio_ports", 512.0),
                                       ((7, 64, 8), "variable.enderio_arms", 0.0)])
        self.assertEqual(len(writes), 5)
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertTrue(payload["cancel"])
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {"option": "open", "position": [7, 64, 8], "face": 4}))

        request = client.sent[-1]
        for item in ({"itemName": "minecraft:apple"}, {"newItemName": "minecraft:stone"}, {"newItemName": BLOCK_ID}):
            with self.subTest(item=item):
                player.held = item
                payload = {"cancel": False}
                before = len(client.sent)
                client.events["RightClickBeforeClientEvent"](payload)
                self.assertTrue(payload["cancel"])
                self.assertEqual(client.sent[before:], [request])

        player.sneaking = True
        payload = {"cancel": False}
        before = len(client.sent)
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])
        self.assertEqual(len(client.sent), before)
        player.sneaking = False
        unobstructed = camera.PickFacing
        camera.PickFacing = lambda: {"type": "Block", "hitPosX": 6.6, "hitPosY": 64.75, "hitPosZ": 6}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])
        self.assertEqual(len(client.sent), before)
        camera.PickFacing = unobstructed

        reply = {"session": 1, "face": "west", "open": True, "insert": False, "extract": True}
        client.events["ConduitPortState"](reply)
        client.events["PushScreenEvent"]({"screenDef": "chest.small_chest_screen"})
        client.events["OnScriptTickClient"]()
        api.GetTopUINode.assert_not_called()
        client.events["PushScreenEvent"]({"screenDef": "enderio_port.conduit_port_screen"})
        with patch.object(client_module, "ConduitPortScreen") as controller:
            client.events["OnScriptTickClient"]()
            controller.assert_called_once_with(client, native_node, client_module.NATIVE_ROOT, reply)
            panel = controller.return_value
            panel.Create.assert_called_once_with()
            panel.request.assert_called_once_with("ready", None)
        client.events["GameRenderTickEvent"]()
        panel.on_render_tick.assert_called_once_with()
        client.events["PopScreenEvent"]({"screenName": "conduit_port_screen"})
        self.assertIsNone(client.panel)
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {"session": 1, "option": "close"}))

        client.events["ModBlockEntityLoadedClientEvent"](model_event)
        self.assertEqual(len(writes), 9)
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "snapshot": True, "ports": []})
        self.assertEqual(writes[-3:], [((7, 64, 8), "variable.enderio_extract_colors", 0.0),
                                       ((7, 64, 8), "variable.enderio_ports", 0.0),
                                       ((7, 64, 8), "variable.enderio_arms", 0.0)])
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "ports": [[7, 64, 8, 0, 0, 0, 4]]})
        self.assertEqual(writes[-1], ((7, 64, 8), "variable.enderio_arms", 4.0))
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])
        client.events["ChunkAcquireDiscardedClientEvent"]({"dimension": 0, "chunkPosX": 0, "chunkPosZ": 0})
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])

    def test_local_port_actor_retains_appearance_and_is_released_with_its_chunk(self):
        api = ModuleType("mod.client.extraClientApi")
        api.GetLocalPlayerId = lambda: "player"
        mod, client_package = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client_package
        client_package.extraClientApi = api
        modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            display_type = importlib.import_module("EnderIOScripts.port_display").PortDisplay

        client = Mock()
        level_queries = Mock()
        queries = Mock()
        queries.Set.side_effect = [False] + [True] * 24
        factory = Mock()
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
        factory.CreateQueryVariable.side_effect = lambda entity: level_queries if entity == "level" else queries
        display = display_type(client, factory, "level")
        display.on_world_ready({})
        chunk = (0, 0, 0)
        position = (7, 64, 8)
        entry = chunk, position
        model_event = dict(blockName=BLOCK_ID, dimensionId=0, posX=7, posY=64, posZ=8)
        display.on_model_loaded(model_event)
        display.on_tick()
        appearance = {"chunk": list(chunk), "ports": [list(position) + [768, 2, 15, 32]]}
        display.on_appearance(appearance)
        self.assertIn(entry, display.pending)
        for _ in range(5):
            display.on_tick()
        self.assertIn(entry, display.rendered)
        client.CreateClientEntityByTypeStr.assert_called_once_with(
            "enderio:conduit_port_visual", (7.5, 64, 8.5), (0, 180))
        factory.CreateModel.assert_called_once_with(client.CreateClientEntityByTypeStr.return_value)
        factory.CreateModel.return_value.SetEntityShadowShow.assert_called_once_with(False)
        queries.Set.assert_called_with("query.mod.enderio_ports", 768.0)
        queries.Set.assert_any_call("query.mod.enderio_insert_colors", 2.0)
        queries.Set.assert_any_call("query.mod.enderio_extract_colors", 15.0)
        queries.Set.assert_any_call("query.mod.enderio_arms", 32.0)
        factory.CreateBlockInfo.return_value.SetBlockEntityMolangValue.assert_not_called()
        display.on_model_loaded(model_event)
        self.assertEqual(client.CreateClientEntityByTypeStr.call_count, 1)

        display.on_appearance({"chunk": list(chunk), "ports": [list(position) + [0, 0, 0, 2]]})
        self.assertIn(entry, display.rendered)
        self.assertEqual(client.CreateClientEntityByTypeStr.call_count, 1)
        queries.Set.assert_any_call("query.mod.enderio_arms", 2.0)
        queries.Set.assert_called_with("query.mod.enderio_ports", 0.0)

        display.on_appearance({"chunk": list(chunk), "ports": [list(position) + [0]]})
        self.assertNotIn(entry, display.rendered)
        client.DestroyClientEntity.assert_called_once()
        display.on_appearance(appearance)
        display.on_chunk_unloaded(dict(dimension=0, chunkPosX=0, chunkPosZ=0))
        self.assertEqual(client.DestroyClientEntity.call_count, 2)
        self.assertNotIn(chunk, display.chunks)
        self.assertEqual(display.actors.ids, {})
        display.on_model_loaded(model_event)
        display.on_appearance(appearance)
        display.on_dimension_changed(dict(playerId="player", fromDimensionId=0, toDimensionId=1))
        self.assertEqual(client.DestroyClientEntity.call_count, 3)
        display.actors.shutdown()
        self.assertEqual(level_queries.UnRegister.call_count, 4)
