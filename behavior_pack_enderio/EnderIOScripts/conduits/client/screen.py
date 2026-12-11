# -*- coding: utf-8 -*-
import time

import mod.client.extraClientApi as clientApi

from EnderIOScripts import redstone_control
from EnderIOScripts.conduits.bundle import FAMILIES
from EnderIOScripts.conduits.client.inventory_screen import PortInventoryScreen
from EnderIOScripts.conduits.layout import FAMILY_ORDER
from EnderIOScripts.conduits.item_config import (
    CHANNEL_FIELDS, CHANNELS, EXTRACT_REDSTONE_CONTROL, EXTRACTION_TOGGLES, IO_FIELDS, PRIORITY_STEPS,
    REDSTONE_CHANNEL as SIGNAL_CHANNEL,
)
from EnderIOScripts.container_tooltip import ContainerTooltip


CHANNEL_CAPTIONS = {"insert_channel": u"存入频道", "extract_channel": u"提取频道", SIGNAL_CHANNEL: u"红石频道"}
TAB_NAMES = ("first", "second", "third", "fourth")
REDSTONE_IO = {"extract": u"输入", "insert": u"输出"}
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
TOUCH_SWITCH_CAPTIONS = dict(TOGGLE_CAPTIONS, insert=u"存入", extract=u"提取", strong_output=u"强信号")
TOUCH_REDSTONE_CAPTIONS = dict(REDSTONE_CAPTIONS, active_with_signal=u"有信号时工作",
                               active_without_signal=u"无信号时工作")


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
        self.tooltip = ContainerTooltip(self.GetBaseUIControl)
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
        self.inventory.create()
        self.bind_button("/panel/close", self.close)
        self.bind_button("/panel/filter_editor/close", self.close)
        for tab in TAB_NAMES:
            self.bind_button("/panel/" + tab + "_part", self.select_part)
        for name in IO_FIELDS + EXTRACTION_TOGGLES + ("strong_output",):
            self.bind_button("/panel/options/" + name, self.toggle, tooltip=name in TOGGLE_CAPTIONS)
        for field in CHANNEL_FIELDS + (SIGNAL_CHANNEL,):
            self.bind_button("/panel/options/" + field, self.open_palette, tooltip=True)
            self.bind_button("/panel/palette/" + field, self.open_palette, tooltip=True)
        for channel in CHANNELS:
            self.bind_button("/panel" + self.palette_picker + "/swatches/" + channel, self.select_channel, tooltip=True)
        self.bind_button("/palette_dismiss", self.back)
        self.bind_button("/panel/options/redstone", self.open_redstone_picker, tooltip=True)
        for mode in redstone_control.MODES:
            self.bind_button("/panel/redstone_picker/choices/" + mode, self.select_redstone_mode, tooltip=True)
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
        part_changed = previous.get("part", "item") != state.get("part", "item")
        self.state = state
        self.session = state["session"]

        def changed(field):
            return initial or session_changed or part_changed or previous.get(field) != state.get(field)

        for field in IO_FIELDS + ("strong_output",):
            if field in state and changed(field):
                self.control("/options/" + field + "/icon").SetVisible(state[field])
        for field in EXTRACTION_TOGGLES:
            if field in state and changed(field):
                suffix = "_enabled" if state[field] else "_disabled"
                self.set_icon(field, field + suffix)
        for field in CHANNEL_FIELDS:
            if field in state and changed(field):
                self.set_icon(field, "dye_color/" + state[field])
        mode = state.get(EXTRACT_REDSTONE_CONTROL)
        if mode is not None and changed(EXTRACT_REDSTONE_CONTROL):
            margin = int(self.touch_mode)
            self.set_icon("redstone", "redstone_" + mode,
                          offset=(margin, margin + (0.5 if mode == redstone_control.ACTIVE_WITH_SIGNAL else 0)))
        if session_changed or part_changed:
            self.channel_field = None
            self.redstone_picker_open = False
            self.step_index = 0
            self.pending_touch_settings.clear()
            self.show_overlays()
        if "priority" in state and changed("priority"):
            self.update_priority()
        if self.touch_mode:
            if self.channel_field is not None and changed(self.channel_field):
                self.update_touch_color_picker()
            if self.redstone_picker_open and changed(EXTRACT_REDSTONE_CONTROL):
                self.update_touch_redstone_selection(mode)
            self.confirm_touch_setting()
        self.inventory.set_state(state, session_changed)
        if (initial or part_changed) and ("redstone" in (state.get("part"), previous.get("part"))):
            self.position_io(state.get("part") == "redstone")
        if (initial or session_changed or part_changed or any(previous.get(key) != state.get(key)
                for key in ("parts", "energy_tier", "item_tier", "fluid_tier", "filter_editor",
                            EXTRACT_REDSTONE_CONTROL, SIGNAL_CHANNEL))):
            self.draw_parts()
        if self.hovered is not None:
            self.update_tooltip()

    def select_part(self, args):
        tab = args["ButtonPath"].rsplit("/", 1)[-1].split("_")[0]
        index = TAB_NAMES.index(tab)
        parts = self.tab_parts()
        if index < len(parts) and parts[index] != self.state.get("part", "item"):
            self.request("select_part", parts[index])

    def tab_parts(self):
        available = self.state.get("parts", (self.state.get("part", "item"),))
        return [part for part in FAMILY_ORDER if part in available]

    def position_io(self, redstone):
        # Redstone calls extraction into the network its input, shown on the left.
        margin = int(self.touch_mode)
        for field in IO_FIELDS:
            left = (field == "extract") if redstone else (field == "insert")
            x = 22 if left else 112
            self.control("/options/" + field).SetPosition((x - margin, 7 - margin))
            self.control("/options/" + field + "_title").SetPosition((x + 18, 11))
            title = REDSTONE_IO[field] if redstone else TOUCH_SWITCH_CAPTIONS[field]
            self.touch_label("/options/" + field + "_title", title)
            for group in ("/options/", "/palette/"):
                self.control(group + field + "_channel").SetPosition((x - margin, 27 - margin))

    def draw_parts(self):
        state = self.state
        part = state.get("part", "item")
        redstone = part == "redstone"
        editing = bool(state.get("filter_editor"))
        parts = self.tab_parts()
        for index, tab in enumerate(TAB_NAMES):
            visible = index < len(parts) and not editing
            self.control("/" + tab + "_part").SetVisible(visible and len(parts) > 1)
            icon_path = "/tab_icon" if index == 0 else "/" + tab + "_icon"
            if index:
                self.control("/" + tab + "_tab").SetVisible(visible)
                self.control(icon_path).SetVisible(visible)
            if visible:
                family = parts[index]
                tiers = FAMILIES[family]
                tier = max(1, min(len(tiers), state.get(family + "_tier") or 1))
                self.control(icon_path).asImage().SetSprite(ICON_ROOT + tiers[tier - 1].split(":")[1])
        if not editing and part in parts:
            self.control("/tab_join").SetPosition((203, 4 + 26 * parts.index(part)))
        self.control("/filter_slots").SetVisible(part == "item" and not editing)
        for field in EXTRACTION_TOGGLES:
            self.control("/options/" + field).SetVisible(part == "item")
        for field in ("priority_title", "step", "priority_up", "priority_down", "redstone"):
            self.control("/options/" + field).SetVisible(not redstone)
        for field in ("strong_output", "strong_title", "left_color_title", "right_color_title"):
            self.control("/options/" + field).SetVisible(redstone)
        for field in CHANNEL_FIELDS:
            for group in ("/options/", "/palette/"):
                self.control(group + field).SetVisible(part != "energy")
        show_signal = SIGNAL_CHANNEL in state and redstone_control.is_signal_sensitive(state.get(EXTRACT_REDSTONE_CONTROL))
        if not show_signal and self.channel_field == SIGNAL_CHANNEL:
            self.back(None)
        for group in ("/options/", "/palette/"):
            self.control(group + SIGNAL_CHANNEL).SetVisible(show_signal)
        if show_signal:
            self.set_icon(SIGNAL_CHANNEL, "dye_color/" + state.get(SIGNAL_CHANNEL, "red"))

    def set_icon(self, control, asset, offset=None):
        icon = self.control("/options/" + control + "/icon")
        icon.asImage().SetSprite(ICON_ROOT + asset)
        if offset is not None:
            icon.SetPosition(offset)

    def hide_tooltip(self):
        self.hovered = None
        self.touch_notice_until = None
        self.tooltip.hide()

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
        self.touch_label(self.palette_picker + "/channel_title", self.channel_caption(self.channel_field))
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
        if field in CHANNEL_CAPTIONS:
            message = COLOR_CAPTIONS[value]
        elif field in TOUCH_SWITCH_CAPTIONS:
            title = (REDSTONE_IO[field] if self.state.get("part") == "redstone" and field in IO_FIELDS
                     else TOUCH_SWITCH_CAPTIONS[field])
            message = title + (u"启用" if value else u"禁用")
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
        placement = "below"
        if self.channel_field is not None or self.redstone_picker_open:
            # A late reply may arrive with a picker open. Put the notice above its trigger.
            placement = "above"
        self.tooltip.show_notice((message,), self.control(path), placement)
        self.touch_notice_until = time.time() + 1.5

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
        if self.touch_notice_until is not None:
            self.hide_tooltip()
        self.hovered = path
        self.update_tooltip()

    def on_hover_out(self, args):
        if args["ButtonPath"] == self.hovered:
            self.hide_tooltip()

    def OnDeactive(self):
        self.hide_tooltip()

    def channel_caption(self, field):
        if self.state.get("part") == "redstone" and field in CHANNEL_FIELDS:
            return REDSTONE_IO[field.split("_")[0]] + u"频道"
        return CHANNEL_CAPTIONS[field]

    def update_tooltip(self):
        button = self.hovered.rsplit("/", 1)[-1]
        if "/filter_slots/" in self.hovered or "/filter_editor/" in self.hovered:
            lines = self.inventory.tooltip(button)
        elif button in TOGGLE_CAPTIONS:
            lines = (TOGGLE_CAPTIONS[button] + (u"启用" if self.state[button] else u"禁用"),)
        elif button in CHANNEL_CAPTIONS:
            lines = (self.channel_caption(button), COLOR_CAPTIONS[self.state[button]])
        elif button in COLOR_CAPTIONS:
            lines = (COLOR_CAPTIONS[button],)
        elif button in ("redstone", "cycle"):
            lines = (u"红石模式", REDSTONE_CAPTIONS[self.state[EXTRACT_REDSTONE_CONTROL]])
        else:
            lines = (REDSTONE_CAPTIONS[button],)
        if not lines:
            self.hide_tooltip()
            return
        self.tooltip.show_hover(lines)

    def request(self, option, value, request_id=None):
        payload = {
            "session": self.session, "option": option, "value": value,
        }
        if self.state.get("part"):
            payload["part"] = self.state["part"]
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
