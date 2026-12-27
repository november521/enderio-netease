# -*- coding: utf-8 -*-
import math
from functools import partial

from EnderIOScripts.block_faces import BODY_YAW
from EnderIOScripts.machines.client.screen import MachineScreen
from EnderIOScripts.machines.io_config import mode_variables


REDSTONE = {
    "always_active": u"始终工作", "active_with_signal": u"收到信号时工作",
    "active_without_signal": u"未收到信号时工作", "never_active": u"从不工作",
}
STATUS = {
    "active": u"工作中", "idle": u"空闲", "empty": u"输入为空", "redstone": u"红石信号阻止工作",
    "capacitor": u"缺少电容", "full": u"能量已满",
}


class CapacitorEnergyWidget(object):
    """Classic EIO capacitor and activity widgets on the 176 x 166 menus."""
    textures = "textures/ui/enderio/stirling/"

    def draw_capacitor(self, installed):
        for path in ("/capacitor_hint", "/capacitor_arrow", "/capacitor_ghost"):
            self.get(path).SetVisible(not installed)

    def animate(self, state, clock):
        super(CapacitorEnergyWidget, self).animate(state, clock)
        if self.has_energy and not state["installed"]:
            self.icon("/capacitor_arrow", "capacitor_arrow_%d" % (clock % 90 // 10))
            self.get("/capacitor_hint").SetPosition((12, 27 + round(math.sin(clock * 0.05) * 12)))


class PoweredMachinePanel(MachineScreen):
    """Shared menu controls for EIO's horizontally oriented powered machines."""
    panel_height = 166
    close_switch_height = 0
    has_energy = True
    preview_entity = None
    model_name = None
    textures = None
    status_labels = STATUS

    def __init__(self, node, root, request, conduit_at):
        super(PoweredMachinePanel, self).__init__(node, root, request)
        self.viewport = self.get_control("/tooltip_layer")
        self.external_close = False
        self.close_beside_controls = False
        self.choices = {}
        self.open_choice = None
        self.pending = {}
        self.add_io_config(self.preview_appearance, self.model_name, conduit_at)
        self.add_choice("redstone", REDSTONE)
        if self.status_labels:
            self.bind("/panel/status", None, "status")
        if self.has_energy:
            self.bind("/panel/energy_hit", None, "energy")

    def layout_close_button(self):
        width, height = self.viewport.GetSize()
        external = width >= 176 and height >= self.panel_height + 2 * 19
        # Tall panels can be cropped. Keep the close button clear of their slots.
        beside = height < self.close_switch_height
        if beside != self.close_beside_controls:
            self.get_control("/compact_close_area/close").SetFullPosition(
                "x", {"absoluteValue": self.cropped_close_x if beside else self.compact_close_x})
            self.close_beside_controls = beside
        if external != self.external_close:
            self.get("/close_tab_join").SetVisible(external)
            self.get("/close_tab").SetVisible(external)
            self.get_control("/compact_close_area").SetVisible(not external)
            self.external_close = external

    def preview_appearance(self, state):
        values = mode_variables(state["faces"])
        values["variable.eio_body_yaw"] = BODY_YAW.get(state["facing"], 0.0)
        values["variable.eio_active"] = float(state.get("active", False))
        return {"entity_identifier": self.preview_entity, "molang_dict": values}

    def icon(self, path, texture):
        directory = "textures/ui/enderio/" if texture.startswith("redstone_") else self.textures
        self.get(path).asImage().SetSprite(directory + texture)

    def clip(self, path, progress):
        self.get(path).asImage().SetSpriteClipRatio(1.0 - min(1.0, max(0.0, progress)))

    def add_choice(self, name, labels):
        self.choices[name] = labels
        self.bind("/panel/" + name, partial(self.open_picker, name), name)
        overlay = "/" + name + "_overlay"
        self.bind(overlay + "/dismiss", self.close_picker)
        for value in labels:
            self.bind(overlay + "/picker/" + value, partial(self.select_choice, name, value), value)

    def open_picker(self, name, args):
        if self.open_choice is not None:
            return
        self.open_choice = name
        self.pending.pop(name, None)
        self.hide_tip()
        overlay = self.get_control("/" + name + "_overlay")
        picker = self.get_control("/" + name + "_overlay/picker")
        trigger = self.get("/" + name)
        origin_x, origin_y = self.viewport.GetGlobalPosition()
        view_width, _ = self.viewport.GetSize()
        x, y = trigger.GetGlobalPosition()
        button_width, button_height = trigger.GetSize()
        width, _ = picker.GetSize()
        left = x - origin_x + (button_width + 2 - width) / 2.0
        top = y - origin_y + button_height + 6
        picker.SetPosition((max(2, min(left, view_width - width - 2)), top))
        overlay.SetVisible(True)

    def close_picker(self, args):
        if self.open_choice:
            self.get_control("/" + self.open_choice + "_overlay").SetVisible(False)
            self.open_choice = None
            self.hide_tip()

    def select_choice(self, name, value, args):
        if self.open_choice == name:
            self.close_picker(args)
            if self.touch:
                self.pending[name] = value
            self.request(name, value=value)

    def hover_in(self, topic, args):
        if self.open_choice is None or topic in self.choices[self.open_choice]:
            super(PoweredMachinePanel, self).hover_in(topic, args)

    def draw_machine(self, state, previous):
        for name in self.choices:
            if previous is None or previous[name] != state[name]:
                self.icon("/" + name + "/icon", name + "_" + state[name])
            if self.pending.get(name) == state[name]:
                self.pending.pop(name)
                if self.tip_topic is None:
                    self.show_tip(name, self.get("/" + name))
        if self.status_labels:
            self.icon("/status/icon", "status_" + state["status"])
        if self.has_energy:
            capacity = state["capacity"] if state.get("installed", True) else 0
            self.clip("/energy", state["energy"] / float(capacity) if capacity else 0)
            if "installed" in state:
                self.draw_capacitor(state["installed"])

    def draw_capacitor(self, installed):
        self.get("/energy_error").SetVisible(not installed)

    def tip_content(self, topic):
        if topic == "energy":
            capacity = self.state["capacity"]
            if self.state["installed"] and capacity:
                return (u"{:,}/{:,} \u00b5I".format(min(self.state["energy"], capacity), capacity),)
            return (u"缺少电容", u"插入电容后机器才能工作")
        if topic == "status":
            return tuple(self.status_labels[reason] for reason in self.state["reasons"])
        if topic in self.choices:
            return (self.choices[topic][self.state[topic]],)
        for labels in self.choices.values():
            if topic in labels:
                return (labels[topic],)
        return super(PoweredMachinePanel, self).tip_content(topic)


class ProcessingMachinePanel(PoweredMachinePanel):
    """Common controls for EIO's 176 by 208 processing-machine screens."""
    textures = "textures/ui/enderio/alloy/"
    panel_height = 208
    compact_close_x = -5
    close_switch_height = 202
    cropped_close_x = -25
    status_labels = {
        "active": u"机器正在运行", "idle": u"机器已就绪", "empty": u"未输入物品",
        "redstone": u"机器已被红石信号关闭", "capacitor": u"安装电容才能使用机器",
        "energy": u"能量不足，机器无法工作", "full": u"输出槽空间不足",
    }
