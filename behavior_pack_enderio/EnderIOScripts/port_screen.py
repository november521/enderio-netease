# -*- coding: utf-8 -*-
import time

import mod.client.extraClientApi as clientApi

from EnderIOScripts.conduits import redstone_control
from EnderIOScripts.conduits.item_config import (
    CHANNEL_FIELDS, CHANNELS, EXTRACT_REDSTONE_CONTROL, EXTRACTION_TOGGLES, IO_FIELDS, PRIORITY_STEPS,
)
from EnderIOScripts.port_inventory_screen import PortInventoryScreen


CHANNEL_CAPTIONS = {"insert_channel": u"存入频道", "extract_channel": u"提取频道"}
COLOR_CAPTIONS = {
    "green": u"绿色", "brown": u"棕色", "blue": u"蓝色", "purple": u"紫色",
    "cyan": u"青色", "light_gray": u"淡灰色", "gray": u"灰色", "pink": u"粉红色",
    "lime": u"黄绿色", "yellow": u"黄色", "light_blue": u"淡蓝色", "magenta": u"品红色",
    "orange": u"橙色", "white": u"白色", "black": u"黑色", "red": u"红色",
}
ICON_ROOT = "textures/ui/enderio/"
REDSTONE_CAPTIONS = {
    redstone_control.ALWAYS_ACTIVE: u"始终工作",
    redstone_control.ACTIVE_WITH_SIGNAL: u"收到信号工作",
    redstone_control.ACTIVE_WITHOUT_SIGNAL: u"收到信号不工作",
    redstone_control.NEVER_ACTIVE: u"从不工作",
}
TOGGLE_CAPTIONS = {"round_robin": u"轮送", "self_feed": u"自供给"}
TOUCH_SWITCH_CAPTIONS = dict(TOGGLE_CAPTIONS, insert=u"存入", extract=u"提取")
TOUCH_REDSTONE_CAPTIONS = dict(REDSTONE_CAPTIONS, active_with_signal=u"有信号时工作",
                               active_without_signal=u"无信号时工作")
TOOLTIP_ROW_STEP = 11
TOOLTIP_PADDING = 4
TOOLTIP_INK_HEIGHT = 9
TOOLTIP_CURSOR_GAP = 4
TOOLTIP_PATH = "/tooltip_layer/tooltip"
TOOLTIP_LINE_PATHS = ("/first_line", "/second_line", "/third_line")
HOVER_BUTTON_SIZE = 18


class ConduitPortScreen(object):
    def __init__(self, client, node, root, params):
        self.client = client
        self.node = node
        self.root = root
        self.state = params
        self.session = params["session"]
        self.channel_field = None
        self.palette_picker = "/palette/picker"
        self.palette_view_size = None
        self.redstone_picker_open = False
        self.step_index = 0
        self.hovered = None
        self.cursor_position = None
        self.cursor_scale = None
        self.cursor_view_size = None
        self.read_mouse = None
        self.game = None
        self.touch_mode = False
        self.channel_selection = None
        self.redstone_selection = None
        self.request_serial = 0
        self.pending_touch_settings = {}
        self.touch_notice_until = None
        self.inventory = PortInventoryScreen(self)

    def Create(self):
        self.touch_mode = clientApi.GetPlatform() != 0 or clientApi.IsTouchWithMouse()
        if self.touch_mode:
            self.palette_picker = "/palette/touch_picker"
        factory = clientApi.GetEngineCompFactory()
        player = clientApi.GetLocalPlayerId()
        self.inventory.create()
        self.game = factory.CreateGame(clientApi.GetLevelId())
        if not self.touch_mode:
            motion = factory.CreateActorMotion(player)
            self.read_mouse = getattr(motion, "GetMousePosition", None)
        self.bind_button("/panel/close", self.close)
        self.bind_button("/panel/filter_editor/close", self.close)
        for name in IO_FIELDS + EXTRACTION_TOGGLES:
            self.bind_button("/panel/options/" + name, self.toggle, tooltip=name in TOGGLE_CAPTIONS)
        for field in CHANNEL_FIELDS:
            self.bind_button("/panel/options/" + field, self.open_palette, tooltip=True)
            self.bind_button("/panel/palette/" + field, self.open_palette, tooltip=True)
        for channel in CHANNELS:
            self.bind_button("/panel" + self.palette_picker + "/swatches/" + channel, self.select_channel, tooltip=True)
        self.bind_button("/palette_dismiss", self.back)
        self.bind_button("/panel/options/redstone", self.open_redstone_picker, tooltip=True)
        for mode in redstone_control.MODES:
            self.bind_button("/panel/redstone_picker/" + mode, self.select_redstone_mode, tooltip=True)
        self.bind_button("/panel/redstone_picker/cycle", self.open_redstone_picker, tooltip=True)
        self.bind_button("/panel/redstone_picker/dismiss", self.back)
        self.bind_button("/panel/options/priority_down", self.adjust_priority)
        self.bind_button("/panel/options/priority_up", self.adjust_priority)
        self.bind_button("/panel/options/step", self.cycle_step)
        if self.touch_mode:
            self.prepare_touch_layout()
        self.show_overlays()
        self.set_state(self.state, initial=True)

    def control(self, path):
        return self.GetBaseUIControl("/panel" + path)

    def GetBaseUIControl(self, path):
        return self.node.GetBaseUIControl(self.root + path)

    def bind_button(self, path, callback, tooltip=False):
        button = self.GetBaseUIControl(path).asButton()
        button.AddTouchEventParams({"isSwallow": True})
        button.SetButtonTouchUpCallback(callback)
        if tooltip and not self.touch_mode:
            button.AddHoverEventParams()
            button.SetButtonHoverInCallback(self.on_hover_in)
            button.SetButtonHoverOutCallback(self.on_hover_out)

    def label(self, path, text):
        self.control(path).asLabel().SetText(text)

    def touch_label(self, path, text):
        self.label(path, text.encode("utf-8") if isinstance("", bytes) else text)

    def set_state(self, state, initial=False):
        previous = self.state
        session_changed = previous["session"] != state["session"]
        self.state = state
        self.session = state["session"]

        def changed(field):
            return initial or session_changed or previous[field] != state[field]

        for field in IO_FIELDS:
            if changed(field):
                self.control("/options/" + field + "/icon").SetVisible(state[field])
        for field in EXTRACTION_TOGGLES:
            if changed(field):
                suffix = "_enabled" if state[field] else "_disabled"
                self.set_icon(field, field + suffix)
        for field in CHANNEL_FIELDS:
            if changed(field):
                self.set_icon(field, "dye_color/" + state[field])
        mode = state[EXTRACT_REDSTONE_CONTROL]
        if changed(EXTRACT_REDSTONE_CONTROL):
            margin = int(self.touch_mode)
            self.set_icon("redstone", "redstone_" + mode,
                          offset=(margin, margin + (0.5 if mode == redstone_control.ACTIVE_WITH_SIGNAL else 0)))
        if session_changed:
            self.channel_field = None
            self.redstone_picker_open = False
            self.step_index = 0
            self.pending_touch_settings.clear()
            self.show_overlays()
        if changed("priority"):
            self.update_priority()
        if self.touch_mode:
            if self.channel_field is not None and changed(self.channel_field):
                self.update_touch_color_picker()
            if self.redstone_picker_open and changed(EXTRACT_REDSTONE_CONTROL):
                self.update_touch_redstone_selection(mode)
            self.confirm_touch_setting()
        self.inventory.set_state(state, session_changed)
        if self.hovered is not None:
            self.update_tooltip()

    def set_icon(self, control, asset, offset=None):
        icon = self.control("/options/" + control + "/icon")
        icon.asImage().SetSprite(ICON_ROOT + asset)
        if offset is not None:
            icon.SetPosition(offset)

    def hide_tooltip(self):
        self.hovered = None
        self.touch_notice_until = None
        self.GetBaseUIControl(TOOLTIP_PATH).SetVisible(False)

    def show_overlays(self):
        self.hide_tooltip()
        picking = self.channel_field is not None
        self.control("/palette").SetVisible(picking)
        dismiss = self.GetBaseUIControl("/palette_dismiss")
        touch_redstone = self.touch_mode and self.redstone_picker_open
        dismiss.SetVisible(picking or touch_redstone)
        self.control("/redstone_picker").SetVisible(self.redstone_picker_open and not self.touch_mode)
        self.control("/touch_redstone_picker").SetVisible(touch_redstone)
        if picking:
            self.position_palette(dismiss.GetSize())
            if self.touch_mode:
                self.update_touch_color_picker()
        if touch_redstone:
            self.update_touch_redstone_selection(self.state[EXTRACT_REDSTONE_CONTROL])

    def Update(self):
        if self.touch_notice_until is not None and time.time() >= self.touch_notice_until:
            self.hide_tooltip()
        self.inventory.update()
        if self.channel_field is not None:
            view_size = self.GetBaseUIControl("/palette_dismiss").GetSize()
            if view_size != self.palette_view_size:
                self.position_palette(view_size)

    def prepare_touch_layout(self):
        for name in IO_FIELDS + CHANNEL_FIELDS + EXTRACTION_TOGGLES + ("redstone",):
            path = "/options/" + name
            self.expand_touch_target(path, (38 if name in IO_FIELDS else 18, 18), (1, 1))
        self.expand_touch_target("/options/priority_up", (11, 10), (1, 1))
        self.expand_touch_target("/options/priority_down", (11, 10), (1, 0))
        for field in CHANNEL_FIELDS:
            trigger = self.control("/palette/" + field)
            trigger.SetSize((18, 18))
            trigger.SetPosition(self.control("/options/" + field).GetPosition())

        self.control("/palette/picker").SetVisible(False)
        self.control(self.palette_picker).SetVisible(True)
        self.control(self.palette_picker + "/channel_title").SetVisible(True)
        self.control(self.palette_picker + "/current").SetVisible(True)

        root = "/panel/touch_redstone_picker"
        for mode in redstone_control.MODES:
            self.bind_button(root + "/" + mode, self.select_redstone_mode)

    def expand_touch_target(self, path, size, margin):
        button = self.control(path)
        icon = self.control(path + "/icon")
        x, y = button.GetPosition()
        icon_x, icon_y = icon.GetPosition()
        left, top = margin
        button.SetSize(size)
        button.SetPosition((x - left, y - top))
        for face in ("default", "hover", "pressed"):
            self.control(path + "/" + face).SetPosition(margin)
        icon.SetPosition((icon_x + left, icon_y + top))

    def update_touch_color_picker(self):
        channel = self.state[self.channel_field]
        self.touch_label(self.palette_picker + "/channel_title", CHANNEL_CAPTIONS[self.channel_field])
        self.touch_label(self.palette_picker + "/current", u"当前：" + COLOR_CAPTIONS[channel])
        self.update_touch_selection(self.palette_picker + "/swatches", self.channel_selection, channel)
        self.channel_selection = channel

    def update_touch_redstone_selection(self, mode):
        self.update_touch_selection("/touch_redstone_picker", self.redstone_selection, mode)
        self.redstone_selection = mode

    def update_touch_selection(self, root, previous, selected):
        if previous == selected:
            return
        if previous is not None:
            self.control(root + "/" + previous + "/selected").SetVisible(False)
        self.control(root + "/" + selected + "/selected").SetVisible(True)

    def confirm_touch_setting(self):
        request_id = self.state.get("request_id")
        if request_id is None:
            return
        # Only the latest request for each setting can produce a notice.
        field = next((name for name, pending in self.pending_touch_settings.items() if pending[0] == request_id), None)
        if field is None:
            return
        del self.pending_touch_settings[field]
        if self.state.get("rejected"):
            return
        value = self.state[field]
        control = field
        if field in CHANNEL_FIELDS:
            message = COLOR_CAPTIONS[value]
        elif field in TOUCH_SWITCH_CAPTIONS:
            message = TOUCH_SWITCH_CAPTIONS[field] + (u"启用" if value else u"禁用")
        elif field == EXTRACT_REDSTONE_CONTROL:
            control = "redstone"
            message = TOUCH_REDSTONE_CAPTIONS[value]
        else:
            control = "step"
            message = u"优先级 %d" % value
        self.show_touch_notice(message, control)

    def show_touch_notice(self, message, control):
        self.show_notice(message, "/options/" + control)

    def show_notice(self, message, path):
        width, height = self.draw_tooltip((message,))
        trigger = self.control(path)
        x, y = trigger.GetGlobalPosition()
        view_width, view_height = self.GetBaseUIControl("/tooltip_layer").GetSize()
        left = max(2, min(x, view_width - width - 2))
        if self.channel_field is not None or self.redstone_picker_open:
            # A late reply may arrive with a picker open. Put the notice above its trigger.
            top = y - height - 3
        else:
            top = y + trigger.GetSize()[1] + 3
        top = max(2, min(top, view_height - height - 2))
        tooltip = self.GetBaseUIControl(TOOLTIP_PATH)
        tooltip.SetPosition((left, top))
        tooltip.SetVisible(True)
        self.touch_notice_until = time.time() + 1.5

    def on_render_tick(self):
        if self.hovered is not None and self.read_mouse is not None:
            self.follow_mouse()

    def position_palette(self, view_size):
        self.palette_view_size = view_size
        picker = self.control(self.palette_picker)
        trigger = self.control("/options/" + self.channel_field)
        width, height = picker.GetSize()
        trigger_width, trigger_height = trigger.GetSize()
        x, y = trigger.GetPosition()
        # The Java picker centers the columns using the swatch width, two units wider than the trigger.
        x += (trigger_width + 2 - width) / 2.0
        y += trigger_height + 6
        view_width, view_height = view_size
        panel_x, panel_y = self.control("").GetGlobalPosition()
        if view_width >= width + 4 and view_height >= height + 4:
            x = max(2 - panel_x, min(x, view_width - width - panel_x - 2))
            y = max(2 - panel_y, min(y, view_height - height - panel_y - 2))
        picker.SetPosition((x, y))

    def on_hover_in(self, args):
        path = args["ButtonPath"]
        if self.channel_field is not None and "/palette/" not in path:
            return
        if self.redstone_picker_open and "/redstone_picker/" not in path:
            return
        x, y = args.get("TouchPosX"), args.get("TouchPosY")
        if x is None or y is None or (x, y) == (0, 0):
            self.hide_tooltip()
            return
        self.hovered = path
        self.cursor_scale = None
        self.position_tooltip(x, y)
        self.update_tooltip()

    def position_tooltip(self, x, y):
        self.cursor_position = (x, y)
        self.GetBaseUIControl(TOOLTIP_PATH).SetPosition((x + TOOLTIP_CURSOR_GAP, y + TOOLTIP_CURSOR_GAP))

    def follow_mouse(self):
        sample = self.read_mouse()
        if sample is None or sample == (0, 0):
            return
        mouse_x, mouse_y = sample
        view_size = self.GetBaseUIControl("/tooltip_layer").GetSize()
        if self.cursor_scale is None or view_size != self.cursor_view_size:
            self.cursor_scale = self.resolve_mouse_scale(mouse_x, mouse_y, view_size)
            self.cursor_view_size = view_size
        if self.cursor_scale is None:
            return
        scale_x, scale_y = self.cursor_scale
        x, y = mouse_x * scale_x, mouse_y * scale_y
        if (x, y) != self.cursor_position and 0 <= x < view_size[0] and 0 <= y < view_size[1]:
            self.position_tooltip(x, y)

    def resolve_mouse_scale(self, mouse_x, mouse_y, view_size):
        # The hover event is in GUI units. The SDK does not specify the units of GetMousePosition.
        view_width, view_height = view_size
        pixel_width, pixel_height = self.game.GetScreenSize() or (0, 0)
        scales = [(1.0, 1.0)]
        if min(view_width, view_height, pixel_width, pixel_height) > 0:
            scales.append((float(view_width) / pixel_width, float(view_height) / pixel_height))
        x, y = self.cursor_position

        def distance(scale):
            return max(abs(mouse_x * scale[0] - x), abs(mouse_y * scale[1] - y))

        scale = min(scales, key=distance)
        if distance(scale) <= HOVER_BUTTON_SIZE:
            return scale
        return None

    def on_hover_out(self, args):
        if args["ButtonPath"] == self.hovered:
            self.hide_tooltip()

    def OnDeactive(self):
        self.hide_tooltip()

    def update_tooltip(self):
        button = self.hovered.rsplit("/", 1)[-1]
        if "/filter_slots/" in self.hovered or "/filter_editor/" in self.hovered:
            lines = self.inventory.tooltip(button)
        elif button in TOGGLE_CAPTIONS:
            lines = (TOGGLE_CAPTIONS[button] + (u"启用" if self.state[button] else u"禁用"),)
        elif button in CHANNEL_CAPTIONS:
            lines = (CHANNEL_CAPTIONS[button], COLOR_CAPTIONS[self.state[button]])
        elif button in COLOR_CAPTIONS:
            lines = (COLOR_CAPTIONS[button],)
        elif button in ("redstone", "cycle"):
            lines = (u"红石模式", REDSTONE_CAPTIONS[self.state[EXTRACT_REDSTONE_CONTROL]])
        else:
            lines = (REDSTONE_CAPTIONS[button],)
        if not lines:
            self.hide_tooltip()
            return
        self.draw_tooltip(lines)
        self.GetBaseUIControl(TOOLTIP_PATH).SetVisible(True)

    def draw_tooltip(self, lines):
        # These captions use the normal Chinese font, with room for its shadow.
        text_width = max(len(line) for line in lines) * 9
        width = text_width + 2 * TOOLTIP_PADDING
        height = (len(lines) - 1) * TOOLTIP_ROW_STEP + TOOLTIP_INK_HEIGHT + 2 * TOOLTIP_PADDING
        tooltip = self.GetBaseUIControl(TOOLTIP_PATH)
        tooltip.SetSize((width, height))
        self.GetBaseUIControl(TOOLTIP_PATH + "/background").SetSize((width, height))
        item_tip = len(lines) == 3
        for index, line_path in enumerate(TOOLTIP_LINE_PATHS):
            label = self.GetBaseUIControl(TOOLTIP_PATH + line_path)
            has_line = index < len(lines)
            if has_line:
                line_width = len(lines[index]) * 9 if item_tip else text_width
                label.SetSize((line_width, TOOLTIP_ROW_STEP))
                label.SetPosition((TOOLTIP_PADDING, TOOLTIP_PADDING + index * TOOLTIP_ROW_STEP))
                text = lines[index]
                text_label = label.asLabel()
                text_label.SetText(text.encode("utf-8") if isinstance("", bytes) else text)
                shade = 0.68 if item_tip and index == 1 else 1.0
                text_label.SetTextColor((shade, shade, shade))
            label.SetVisible(has_line)
        return width, height

    def request(self, option, value, request_id=None):
        payload = {
            "session": self.session, "option": option, "value": value,
        }
        if request_id is not None:
            payload["request_id"] = request_id
        self.client.NotifyToServer("ConduitPortAction", payload)

    def request_setting(self, option, value):
        if self.touch_mode:
            if self.touch_notice_until is not None:
                self.hide_tooltip()
            request_id = self.next_request_id()
            field = "priority" if option == "priority_step" else option
            self.pending_touch_settings[field] = (request_id, value)
            self.request(option, value, request_id)
        else:
            self.request(option, value)

    def next_request_id(self):
        self.request_serial += 1
        return self.request_serial

    def toggle(self, args):
        option = args["ButtonPath"].rsplit("/", 1)[-1]
        enabled = self.state[option]
        pending = self.pending_touch_settings.get(option)
        if pending is not None:
            enabled = pending[1]
        self.request_setting(option, not enabled)

    def open_palette(self, args):
        field = args["ButtonPath"].rsplit("/", 1)[-1]
        self.channel_field = None if self.channel_field == field else field
        self.redstone_picker_open = False
        self.show_overlays()

    def select_channel(self, args):
        if self.channel_field is not None:
            channel = args["ButtonPath"].rsplit("/", 1)[-1]
            field = self.channel_field
            self.back(args)
            self.request_setting(field, channel)

    def open_redstone_picker(self, args):
        if not self.touch_mode:
            modes = redstone_control.MODES
            index = modes.index(self.state[EXTRACT_REDSTONE_CONTROL])
            self.request(EXTRACT_REDSTONE_CONTROL, modes[(index + 1) % len(modes)])
        self.channel_field = None
        self.redstone_picker_open = True
        self.show_overlays()

    def select_redstone_mode(self, args):
        mode = args["ButtonPath"].rsplit("/", 1)[-1]
        if self.touch_mode:
            self.back(args)
        self.request_setting(EXTRACT_REDSTONE_CONTROL, mode)

    def back(self, args):
        self.channel_field = None
        self.redstone_picker_open = False
        self.show_overlays()

    def adjust_priority(self, args):
        direction = 1 if args["ButtonPath"].endswith("/priority_up") else -1
        self.request_setting("priority_step", direction * PRIORITY_STEPS[self.step_index])

    def cycle_step(self, args):
        self.step_index = (self.step_index + 1) % len(PRIORITY_STEPS)
        self.update_priority()
        if self.touch_mode:
            self.show_touch_notice(u"调整步长 ×%d" % PRIORITY_STEPS[self.step_index], "step")

    def update_priority(self):
        text = str(self.state["priority"])
        if self.step_index:
            text += " ×%d" % PRIORITY_STEPS[self.step_index]
        self.label("/options/step/label", text)

    def close(self, args):
        clientApi.PopTopUI()
