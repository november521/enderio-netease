import importlib
import json
import struct
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import ClientSystem, load_client_module, make_client_screen
from pack_paths import BEHAVIOR, RESOURCES
from server_fixture import BLOCK_ID


def make_port_screen(platform=0, simulate_touch=False):
    node, client, api = make_client_screen(platform, simulate_touch)
    screen_module = load_client_module("EnderIOScripts.conduits.client.screen", api)
    with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
        config = importlib.import_module("EnderIOScripts.conduits.item_config")
    state = dict(config.DEFAULT_ITEM_CONFIG, session=2, face="west")
    screen = screen_module.ConduitPortScreen(client, node, "", state)
    screen.controls = node.controls
    return screen_module, screen, state, client, api


class PortClientTest(unittest.TestCase):
    def test_four_tabs_and_redstone_input_output_match_selected_part(self):
        module, screen, state, client, api = make_port_screen()
        with patch.object(module, "clientApi", api):
            screen.Create()
            parts = ["item", "energy", "fluid", "redstone"]
            redstone = dict(session=2, part="redstone", parts=parts, item_tier=2, energy_tier=1, fluid_tier=3,
                            extract=True, insert=False, strong_output=False, insert_channel="green", extract_channel="red")
            screen.set_state(redstone)
            for tab, sprite in (("tab_icon", "energy"), ("second_icon", "ender_fluid"),
                                ("third_icon", "enhanced_item"), ("fourth_icon", "redstone")):
                screen.control("/" + tab).asImage().SetSprite.assert_called_with(module.ICON_ROOT + sprite)
            screen.control("/tab_join").SetPosition.assert_called_with((203, 82))
            screen.control("/options/extract").SetPosition.assert_called_with((22, 7))
            screen.control("/options/insert_title").asLabel().SetText.assert_called_with("输出")
            screen.control("/options/strong_output").SetVisible.assert_called_with(True)
            screen.control("/options/redstone").SetVisible.assert_called_with(False)
            screen.control("/options/priority_up").SetVisible.assert_called_with(False)
            screen.toggle({"ButtonPath": "/panel/options/strong_output"})
            self.assertEqual(client.sent[-1][1]["option"], "strong_output")
            self.assertTrue(client.sent[-1][1]["value"])
            screen.select_part({"ButtonPath": "/panel/second_part"})
            self.assertEqual(client.sent[-1][1]["value"], "fluid")
            fluid = dict(state, part="fluid", parts=parts, fluid_tier=3,
                         extract_redstone_channel="orange", extract_redstone_control="active_without_signal")
            screen.set_state(fluid)
            screen.control("/options/insert").SetPosition.assert_called_with((22, 7))
            screen.control("/options/strong_output").SetVisible.assert_called_with(False)
            screen.control("/options/extract_redstone_channel").SetVisible.assert_called_with(True)
            screen.control("/options/round_robin").SetVisible.assert_called_with(False)
            screen.control("/filter_slots").SetVisible.assert_called_with(False)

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
            "session": 2, "option": "extract_redstone_control", "value": "always_active",
        }))
        screen.set_state(dict(state, extract_redstone_control="always_active"))
        touch("/redstone_picker/cycle")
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
                    screen.control("/touch_redstone_picker/never_active/selected").SetVisible.assert_called_once_with(True)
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
                    screen.control("/touch_redstone_picker/never_active/selected").SetVisible.assert_called_with(False)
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
        item_data_events = set()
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
            CreateRecipe=lambda _: Mock(),
            CreateCamera=lambda _: camera, CreateGame=lambda _: game, CreateBlockInfo=lambda _: blocks,
            CreateItem=lambda _: SimpleNamespace(GetCarriedItem=lambda: player.held,
                GetUserDataInEvent=lambda event: item_data_events.add(event) or True),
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
        self.assertIn("PlayerTryPutCustomContainerItemClientEvent", item_data_events)
        self.assertIn("PlayerTryAddCustomContainerItemClientEvent", item_data_events)
        self.assertIn("TapBeforeClientEvent", client.events)
        with patch.object(client_module, "request_capture", return_value=True) as use:
            client.events["HoldBeforeClientEvent"]({})
            repeated = {}
            client.events["TapBeforeClientEvent"](repeated)
            self.assertTrue(repeated["cancel"])
            use.assert_called_once()
            client.events["TapOrHoldReleaseClientEvent"]({})
            client.events["TapBeforeClientEvent"]({})
            self.assertEqual(use.call_count, 2)
            client.events["TapOrHoldReleaseClientEvent"]({})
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
        for item in ({"itemName": "minecraft:apple"}, {"newItemName": "minecraft:stone"}):
            with self.subTest(item=item):
                player.held = item
                payload = {"cancel": False}
                before = len(client.sent)
                client.events["RightClickBeforeClientEvent"](payload)
                self.assertTrue(payload["cancel"])
                self.assertEqual(client.sent[before:], [request])

        # Conduit placement is resolved by the server, including installation
        # into this bundle. The client must not open the end plate first.
        for conduit in (BLOCK_ID, "enderio:energy_conduit"):
            player.held = {"newItemName": conduit}
            payload = {"cancel": False}
            before = len(client.sent)
            client.events["RightClickBeforeClientEvent"](payload)
            self.assertFalse(payload["cancel"])
            self.assertEqual(len(client.sent), before)
        player.held = {"newItemName": "minecraft:stone"}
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

        registered = api.GetNativeScreenManagerCls().instance().RegisterScreenProxy.call_args_list
        self.assertCountEqual([args.args for args in registered], [
            (client.stirling.screen, client_module.MACHINE_PROXY),
            (client.alloy.screen, client_module.MACHINE_PROXY),
            (client.sag_mill.screen, client_module.MACHINE_PROXY),
            (client.slicer.screen, client_module.MACHINE_PROXY),
            (client.soul_binder.screen, client_module.MACHINE_PROXY),
            (client.engine.screen, client_module.MACHINE_PROXY),
            (client.bank.screen, client_module.MACHINE_PROXY),
            (client.vat.screen, client_module.MACHINE_PROXY),
            (client.tank.screen, client_module.MACHINE_PROXY),
        ])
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

        self.assertCountEqual(client.processing_views, (client.alloy, client.sag_mill, client.slicer,
                                                        client.soul_binder, client.vat))
        mill = client.sag_mill
        client.events["MachineMenuState"]({"screen": mill.screen, "session": 3, "open": True})
        client.events["PushScreenEvent"]({"screenDef": mill.screen})
        with patch.object(mill, "panel", Mock()) as panel:
            panel.io.visible = False
            client.events["GameRenderTickEvent"]({})
            panel.render_progress.assert_called_once_with()
            client.events["MachineMenuState"]({"screen": mill.screen, "session": 3, "closed": True})
            client.events["GameRenderTickEvent"]({})
            panel.render_progress.assert_called_once_with()
        client.events["PopScreenEvent"]({"screenDef": mill.screen})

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

        client.UnListenForEvent = Mock()
        client.Destroy()
        removed = api.GetNativeScreenManagerCls().instance().UnRegisterScreenProxy.call_args_list
        self.assertCountEqual([call.args for call in removed], [call.args for call in registered])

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
        self.assertEqual([call.args[0] for call in level_queries.UnRegister.call_args_list],
                         [call.args[0] for call in level_queries.Register.call_args_list])
