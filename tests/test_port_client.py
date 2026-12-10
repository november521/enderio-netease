from collections import defaultdict
from contextlib import contextmanager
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


@contextmanager
def client_modules(api):
    mod, client_package = ModuleType("mod"), ModuleType("mod.client")
    mod.client = client_package
    client_package.extraClientApi = api
    modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
    with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
        yield


def load_client_module(name, api):
    with client_modules(api):
        return importlib.import_module(name)


def make_port_screen(platform=0, simulate_touch=False):
    class ScreenNode:
        def __init__(self):
            self.controls = defaultdict(Mock)

        def GetBaseUIControl(self, path):
            return self.controls[path]

    client = ClientSystem("enderio", "client")
    api = ModuleType("mod.client.extraClientApi")
    api.GetSystem = lambda *_: client
    factory = SimpleNamespace(
        CreateItem=lambda _: SimpleNamespace(GetPlayerAllItems=Mock(return_value=[None] * 36)))
    api.GetEngineCompFactory = lambda: factory
    api.GetLevelId = lambda: "test_level"
    api.GetLocalPlayerId = lambda: "test_player"
    api.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0))
    api.GetPlatform = lambda: platform
    api.IsTouchWithMouse = lambda: simulate_touch
    api.PopTopUI = Mock()
    screen_module = load_client_module("EnderIOScripts.conduits.client.screen", api)
    with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
        config = importlib.import_module("EnderIOScripts.conduits.item_config")
    state = dict(config.DEFAULT_ITEM_CONFIG, session=2, face="west")
    node = ScreenNode()
    node.controls["/tooltip_layer"].GetGlobalPosition.return_value = (0, 0)
    node.controls["/tooltip_layer"].GetSize.return_value = (420, 260)
    node.controls["/tooltip_layer/notice/text"].GetSize.return_value = (78, 9)
    screen = screen_module.ConduitPortScreen(client, node, "", state)
    screen.controls = node.controls
    return screen_module, screen, state, client, api


class PortClientTest(unittest.TestCase):
    def test_inventory_and_filter_editor_use_confirmed_port_state(self):
        screen_module, screen, state, client, api = make_port_screen(1)
        for option in ("insert", "extract", "insert_channel", "extract_channel", "round_robin", "self_feed",
                       "redstone", "priority_up", "priority_down"):
            path = "/options/" + option
            screen.control(path).GetPosition.return_value = (0, 0)
            screen.control(path + "/icon").GetPosition.return_value = (0, 0)
        mode = screen.control("/filter_editor/mode")
        mode.GetGlobalPosition.return_value = (140, 70)
        mode.GetSize.return_value = (20, 20)
        tip = screen.GetBaseUIControl("/tooltip_layer/notice/text").asLabel.return_value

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
            tip.SetText.assert_called_with("黑名单", True)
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
        definitions = {}
        for namespace in ("enderio_port", "enderio_common"):
            layout = json.loads((RESOURCES / ("ui/" + namespace + ".json")).read_text(encoding="utf-8"))
            for key, value in layout.items():
                if "@" in key:
                    name, parent = key.split("@")
                    definitions[namespace + "." + name] = parent, value
        for name in ("enderio_common.touch_area", "enderio_common.icon_button", "enderio_port.priority_button",
                     "enderio_port.swatch", "enderio_common.redstone_choice", "enderio_port.close_button",
                     "enderio_common.picker_input", "enderio_port.channel_trigger", "enderio_port.touch_redstone_choice",
                     "enderio_port.filter_icon_button", "enderio_port.filter_config_button", "enderio_port.filter_close_button"):
            with self.subTest(template=name):
                press_event = None
                template = name
                while template != "common.button":
                    template, definition = definitions[template]
                    press_event = press_event or definition.get("$pressed_button_name|default")
                self.assertEqual(press_event, "button.enderio_port_action")

    def test_filter_editor_close_target_fits_the_header(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        editor = layout["filter_editor"]
        controls = {name: value for child in editor["controls"] for name, value in child.items()}
        x, y = controls["close@enderio_port.filter_close_button"]["offset"]
        close = layout["filter_close_button@enderio_common.button"]
        width, height = close["size"]
        self.assertEqual(close["size"], [24, 18])
        self.assertGreaterEqual(min(x, y), 0)
        self.assertLessEqual(x + width, editor["size"][0])
        self.assertLess(y + height, controls["sample_targets"]["offset"][1])
        back_y = controls["back@enderio_port.filter_icon_button"]["offset"][1]
        back_height = layout["filter_icon_button@enderio_common.button"]["size"][1]
        self.assertEqual(y + height / 2, back_y + back_height / 2)

    def test_port_panel_protects_its_visible_surfaces_with_native_input(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        shared = json.loads((RESOURCES / "ui/enderio_common.json").read_text(encoding="utf-8"))
        no_drop = shared["container_no_drop@common.root_panel"]
        self.assertEqual(no_drop["size"], ["100%", "100%"])
        screen = {name: value for child in layout["port_panel"]["controls"] for name, value in child.items()}
        panel = {name: value for child in screen["panel"]["controls"] for name, value in child.items()}
        for name in ("background", "tab"):
            self.assertIn({"no_drop@enderio_common.container_no_drop": {}},
                          panel[name + "@enderio_common.atlas_slice"]["controls"])
        self.assertNotIn("no_drop@enderio_common.container_no_drop", screen)
        self.assertIn({"no_drop@enderio_common.container_no_drop": {}}, layout["filter_editor"]["controls"])
        filter_controls = {name.split("@", 1)[0] for child in layout["filter_slots"]["controls"] for name in child}
        self.assertNotIn("quick_install", filter_controls)
        for picker in (shared["redstone_choices"], layout["channel_picker"], layout["touch_redstone_picker"]):
            children = {name: value for child in picker["controls"] for name, value in child.items()}
            surface = children["frame_input@enderio_common.container_no_drop"]
            frame = children["frame@enderio_common.icon"]
            self.assertEqual(surface.get("size", no_drop["size"]), ["100%", "100%"])
            self.assertEqual(surface.get("offset", [0, 0]), frame.get("offset", [0, 0]))

    def test_port_screen_selects_channels_independently_and_sends_relative_priority(self):
        screen_module, screen, state, client, api = make_port_screen()
        api_patch = patch.object(screen_module, "clientApi", api)
        api_patch.start()
        self.addCleanup(api_patch.stop)
        screen.Create()
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        shared = json.loads((RESOURCES / "ui/enderio_common.json").read_text(encoding="utf-8"))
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
        overlay = next(control["redstone_picker"] for control in panel["controls"] if "redstone_picker" in control)
        self.assertIn({"choices@enderio_common.redstone_choices": {"offset": [73, 69]}}, overlay["controls"])
        picker = shared["redstone_choices"]
        picker_frame = next(control["frame@enderio_common.icon"] for control in picker["controls"]
                            if "frame@enderio_common.icon" in control)
        frame_png = (RESOURCES / (picker_frame["texture"] + ".png")).read_bytes()
        self.assertEqual(list(struct.unpack(">II", frame_png[16:24])), picker["size"])
        choices = [(key.split("@")[0], value) for control in picker["controls"] for key, value in control.items()
                   if key.endswith("@enderio_common.redstone_choice")]
        self.assertEqual([mode for mode, _ in choices],
                         list(screen_module.redstone_control.MODES))
        self.assertEqual([value["offset"] for _, value in choices], [[x, 6] for x in (6, 28, 50, 72)])
        choice_template = shared["redstone_choice@enderio_common.icon_button"]
        self.assertEqual(choice_template["size"], [18, 18])
        self.assertEqual(choice_template["$icon_offset"], [1, 1])
        self.assertEqual(dict(choices)["active_with_signal"]["$icon_offset"], [1, 1.5])
        self.assertEqual(shared["icon"]["anchor_from"], "top_left")
        self.assertEqual(shared["icon"]["anchor_to"], "top_left")
        options = next(control["options"]["controls"] for control in panel["controls"] if "options" in control)
        option_layout = {key.split("@")[0]: value for control in options for key, value in control.items()}
        for name in ("insert", "extract"):
            self.assertEqual(option_layout[name]["$icon_offset"], [0.5, -0.5])
        close_key = "close@enderio_port.close_button"
        close_offset = next(control[close_key]["offset"] for control in panel["controls"] if close_key in control)
        close_template = layout["close_button@enderio_common.button"]
        self.assertEqual(close_template["size"], [34, 34])
        self.assertGreater(close_template["layer"], choice_template["layer"])
        dismiss_layout = next(control["palette_dismiss@enderio_common.picker_input"]
                              for control in layout["port_panel"]["controls"]
                              if "palette_dismiss@enderio_common.picker_input" in control)
        self.assertEqual(dismiss_layout["size"], ["100%", "100%"])
        self.assertGreater(channel_picker["layer"], dismiss_layout["layer"])
        self.assertGreater(close_template["layer"], channel_picker["layer"] + layout["swatch@enderio_common.button"]["layer"])
        self.assertLessEqual(close_offset[0] + close_template["size"][0], panel["size"][0])
        tab = next(control["tab_icon@enderio_common.icon"] for control in panel["controls"]
                   if "tab_icon@enderio_common.icon" in control)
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

        def hover(path):
            button = screen.controls["/panel" + path].asButton.return_value
            callback = button.SetButtonHoverInCallback.call_args.args[0]
            callback({"ButtonPath": "/screen/panel" + path})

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
        tooltip = screen.controls["/tooltip_layer/hover"]
        self.assertEqual(shared["label"]["anchor_from"], "top_left")
        self.assertEqual(shared["label"]["anchor_to"], "top_left")
        self.assertIn({"tooltip_layer@enderio_common.tooltip_layer": {}}, layout["port_panel"]["controls"])
        hover("/options/round_robin")
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "轮送禁用"})
        tooltip.SetPosition.assert_not_called()
        tooltip.SetSize.assert_not_called()
        screen.set_state(dict(state, round_robin=True))
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "轮送启用"})
        leave("/options/round_robin")
        tooltip.SetVisible.assert_called_with(False)
        screen.set_state(state)
        hover("/options/self_feed")
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "自供给禁用"})
        leave("/options/self_feed")

        touch("/options/insert_channel")
        screen.controls["/panel/palette"].SetVisible.assert_called_with(True)
        screen.controls["/panel/options"].SetVisible.assert_not_called()
        dismiss.SetVisible.assert_called_with(True)
        popup.SetPosition.assert_called_with((-28, 49))
        screen.controls["/panel/palette/picker/frame_input"].asButton.assert_not_called()
        self.assertEqual(client.sent, [])
        hover("/palette/picker/swatches/blue")
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "蓝色"})
        hover("/options/round_robin")
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "蓝色"})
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
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "红石模式\n收到信号工作"})
        screen.set_state(dict(state, extract_redstone_control="active_without_signal"))
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "红石模式\n收到信号不工作"})
        hover("/redstone_picker/choices/always_active")
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "始终工作"})
        hover("/redstone_picker/choices/never_active")
        leave("/redstone_picker/choices/always_active")
        tooltip.SetVisible.assert_called_with(True)
        tooltip.SetPropertyBag.assert_called_with({"#hover_text": "从不工作"})
        touch("/redstone_picker/choices/never_active")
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
        screen.controls["/panel/redstone_picker/choices/frame_input"].asButton.assert_not_called()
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
        self.assertFalse(layout["touch_selection@enderio_common.icon"]["visible"])
        self.assertIn({"selected@enderio_port.touch_selection": {"anchor_from": "top_right", "anchor_to": "top_right"}},
                      layout["swatch@enderio_common.button"]["controls"])
        self.assertIn({"selected@enderio_port.touch_selection": {"offset": [21, 2]}},
                      layout["touch_redstone_choice@enderio_common.button"]["controls"])
        for platform, simulate_touch in ((1, False), (0, True)):
            with self.subTest(platform=platform, simulate_touch=simulate_touch):
                screen_module, screen, state, client, api = make_port_screen(platform, simulate_touch)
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
                    notice = screen.controls["/tooltip_layer/notice"].SetVisible
                    notice.assert_called_with(False)
                    self.assertEqual(client.sent[-1], ("ConduitPortAction", {
                        "session": 2, "option": "insert_channel", "value": "blue", "request_id": 1}))
                    state = dict(state, insert_channel="blue")
                    screen.set_state(state)
                    notice.assert_called_with(False)
                    screen.set_state(dict(state, request_id=last_request()))
                    notice.assert_called_with(True)
                    caption = screen.controls["/tooltip_layer/notice/text"].asLabel.return_value.SetText
                    caption.assert_called_with("蓝色", True)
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
                    caption.assert_called_with("有信号时工作", True)

                    for field, text in (("round_robin", "轮送启用"), ("self_feed", "自供给启用"),
                                        ("insert", "存入启用"), ("extract", "提取禁用")):
                        caption.reset_mock()
                        tap("/options/" + field)
                        screen.set_state(state)
                        caption.assert_not_called()
                        state = dict(state, **{field: not state[field]})
                        screen.set_state(dict(state, request_id=last_request()))
                        caption.assert_called_once_with(text, True)

                    tap("/options/round_robin")
                    state = dict(state, round_robin=False)
                    screen.set_state(dict(state, request_id=last_request()))
                    caption.assert_called_with("轮送禁用", True)

                    tap("/options/step")
                    caption.assert_called_with("调整步长 ×10", True)
                    tap("/options/priority_down")
                    earlier_priority = last_request()
                    tap("/options/priority_down")
                    screen.set_state(dict(state, priority=-10, request_id=earlier_priority))
                    notice.assert_called_with(False)
                    state = dict(state, priority=-20)
                    screen.set_state(dict(state, request_id=last_request()))
                    caption.assert_called_with("优先级 -20", True)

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
                    caption.assert_called_once_with("轮送启用", True)
                    state = dict(state, priority=0)
                    screen.set_state(dict(state, request_id=second_step))
                    caption.assert_called_with("优先级 0", True)
                    screen.controls["/tooltip_layer/notice"].SetPosition.assert_called_with((62, 26))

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
        api.GetPlatform = lambda: 0
        api.GetNativeScreenManagerCls = Mock()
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
        self.assertIn("TapBeforeClientEvent", client.events)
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
        client.events["PopScreenEvent"]({"screenName": "conduit_port_screen"})
        self.assertIsNone(client.panel)
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {"session": 1, "option": "close"}))

        machine_reply = {"screen": "enderio_stirling.stirling_generator_screen", "session": 2, "open": True}
        client.events["MachineMenuState"](machine_reply)
        self.assertEqual(client.stirling.state, machine_reply)

        api.GetNativeScreenManagerCls().instance().RegisterScreenProxy.assert_called_once_with(
            client.stirling.screen, client_module.PREVIEW_PROXY)
        self.assertNotIn("OnKeyPressInGame", client.events)
        with patch.object(client.stirling, "panel", Mock()) as panel:
            client.events["PushScreenEvent"]({"screenDef": client.stirling.screen})
            client.events["GameRenderTickEvent"]({})
            panel.io.preview.render_frame.assert_called_once_with()
            panel.io.visible = False
            client.events["GameRenderTickEvent"]({})
            panel.io.preview.render_frame.assert_called_once_with()
            panel.io.visible = True
            client.events["PushScreenEvent"]({"screenName": "chat_screen"})
            panel.io.preview.drag.leave.assert_called_once_with()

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

    def test_world_tap_picks_plate_at_touch_point_before_the_machine(self):
        origin = (8.5, 64.75, 6.5)
        touch = (1060, 480)
        direction = (-0.6, 0, 0.8)
        camera = SimpleNamespace(
            GetWorldRayFromScreenPoint=Mock(return_value={"origin": origin, "direction": direction}),
            PickFacing=Mock(),
        )
        client = SimpleNamespace(ready=True, panel=None, NotifyToServer=Mock())
        player = SimpleNamespace(isSneaking=Mock(return_value=False))
        factory = SimpleNamespace(
            CreateCamera=lambda _: camera,
            CreateGame=lambda _: SimpleNamespace(GetCurrentDimension=lambda: 0),
            CreateBlockInfo=lambda _: None,
            CreateItem=lambda _: SimpleNamespace(GetCarriedItem=lambda: {"newItemName": "minecraft:stone"}),
            CreatePlayer=lambda _: player,
        )
        api = ModuleType("mod.client.extraClientApi")
        api.GetLocalPlayerId = lambda: "local-player"
        api.GetTouchPos = Mock(return_value=touch)
        api.GetMinecraftEnum = lambda: SimpleNamespace(RayFilterType=SimpleNamespace(BothEntitiesAndBlock=3))
        machine_hit = {
            "type": "Block", "identifier": "enderio:stirling_generator", "hitPos": (7, 64.75, 8.5),
        }
        api.getEntitiesOrBlockFromRay = Mock(return_value=[
            {"type": "Entity", "entityId": "local-player", "hitPos": origin},
            machine_hit,
        ])
        module = load_client_module("EnderIOScripts.conduits.client.display", api)
        with patch.object(module, "clientApi", api):
            display = module.PortDisplay(client, factory, "level")
            chunk, position = (0, 0, 0), (7, 64, 8)
            display.chunks[chunk] = {position: (2 << 8, 0, 0, 0)}
            display.rendered.add((chunk, position))

            args = {"cancel": False}
            display.on_tap(args)
            self.assertTrue(args["cancel"])
            camera.GetWorldRayFromScreenPoint.assert_called_once_with(*touch)
            camera.PickFacing.assert_not_called()
            api.getEntitiesOrBlockFromRay.assert_called_once_with(origin, direction, 8, True, 3)
            client.NotifyToServer.assert_called_once_with("ConduitPortAction", {
                "option": "open", "position": [7, 64, 8], "face": 4,
            })

            blocker = {"type": "Block", "identifier": "minecraft:stone", "hitPos": (7.9, 64.75, 7.3)}
            client.NotifyToServer.reset_mock()
            for hit_list, ray_direction, sneaking in (
                    ([blocker, machine_hit], direction, False),
                    ([machine_hit], (0, 0, 1), False),
                    ([machine_hit], direction, True)):
                with self.subTest(hits=hit_list, direction=ray_direction, sneaking=sneaking):
                    api.getEntitiesOrBlockFromRay.return_value = hit_list
                    camera.GetWorldRayFromScreenPoint.return_value = {"origin": origin, "direction": ray_direction}
                    player.isSneaking.return_value = sneaking
                    args = {"cancel": False}
                    display.on_tap(args)
                    self.assertFalse(args["cancel"])
            client.NotifyToServer.assert_not_called()

    def test_local_port_actor_retains_appearance_and_is_released_with_its_chunk(self):
        api = ModuleType("mod.client.extraClientApi")
        api.GetLocalPlayerId = lambda: "player"
        mod, client_package = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client_package
        client_package.extraClientApi = api
        modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            display_type = importlib.import_module("EnderIOScripts.conduits.client.display").PortDisplay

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
        preview = display.preview_conduit(BLOCK_ID, position)
        self.assertEqual(preview, {"ports": 768, "insert_colors": 2, "extract_colors": 15, "arms": 32})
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


class StirlingClientTest(unittest.TestCase):
    def make_view(self, platform, simulate_touch=False, installed=True):
        _, screen, _, client, api = make_port_screen(platform, simulate_touch)
        with client_modules(api):
            stirling = importlib.import_module("EnderIOScripts.stirling.client")
            machine_screen = importlib.import_module("EnderIOScripts.machines.screen")
            overlay = importlib.import_module("EnderIOScripts.machines.ioconfig.overlay")
        api.GetTopUINode = Mock(return_value=screen.node)
        for module in (stirling, machine_screen, overlay):
            api_patch = patch.object(module, "clientApi", api)
            api_patch.start()
            self.addCleanup(api_patch.stop)
        client.CreateClientEntityByTypeStr = Mock(return_value="ghost")
        client.DestroyClientEntity = Mock()
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        view = stirling.StirlingView(client, "")
        view.panel = stirling.StirlingPanel(screen.node, view.root, view.request, client.display.preview_conduit)
        screen.GetBaseUIControl("/tooltip_layer").GetSize.return_value = (280, 210)
        screen.GetBaseUIControl("/redstone_overlay").GetGlobalPosition.return_value = (10, 8)
        screen.GetBaseUIControl("/redstone_overlay").GetSize.return_value = (276, 210)
        screen.GetBaseUIControl("/redstone_overlay/picker").GetSize.return_value = (96, 30)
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
                    "textures/ui/enderio/stirling/redstone_active_with_signal")
                if panel.touch:
                    caption.assert_called_once_with("收到信号时工作", True)
                overlay.GetSize.return_value = (225, 210)
                self.tap_control(trigger)
                picker.SetPosition.assert_called_with((127, 64))
                self.tap_control(panel.get_control("/redstone_overlay/dismiss"))
                overlay.SetVisible.assert_called_with(False)
                self.assertEqual(len(view.system.sent), 1)
