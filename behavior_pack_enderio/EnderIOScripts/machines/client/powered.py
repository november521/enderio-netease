# -*- coding: utf-8 -*-
from functools import partial

from EnderIOScripts.block_faces import FACES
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


class PoweredMachinePanel(MachineScreen):
    """Shared menu controls for EIO's horizontally oriented powered machines."""
    preview_entity = None
    model_name = None
    textures = None
    status_labels = STATUS

    def __init__(self, node, root, request, conduit_at):
        super(PoweredMachinePanel, self).__init__(node, root, request)
        self.choices = {}
        self.open_choice = None
        self.pending = {}
        self.add_io_config(self.face_texture, self.preview_appearance, self.model_name, conduit_at)
        self.add_choice("redstone", REDSTONE)
        self.bind("/panel/status", None, "status")
        self.bind("/panel/energy_hit", None, "energy")

    @staticmethod
    def face_material(face, facing):
        if face in ("up", "down"):
            texture = "top" if face == "up" else "bottom"
        elif face == facing:
            texture = "back"
        elif FACES[FACES.index(face) ^ 1] == facing:
            texture = "front"
        else:
            texture = "side"
        return texture

    def face_texture(self, face, facing):
        return self.face_textures + "face_" + self.face_material(face, facing)

    def preview_appearance(self, state):
        values = mode_variables(state["faces"])
        values["variable.eio_body_yaw"] = {"east": 90.0, "south": 180.0, "west": -90.0}.get(state["facing"], 0.0)
        values["variable.eio_active"] = float(state.get("active", False))
        return {"entity_identifier": self.preview_entity, "molang_dict": values}

    def icon(self, path, texture):
        self.get(path).asImage().SetSprite(self.textures + texture)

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
        viewport = self.get_control("/tooltip_layer")
        origin_x, origin_y = viewport.GetGlobalPosition()
        view_width, _ = viewport.GetSize()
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
        self.icon("/status/icon", "status_" + state["status"])
        self.clip("/energy", state["energy"] / float(state["capacity"] or 1))

    def tip_content(self, topic):
        if topic == "energy":
            if self.state["installed"]:
                return (u"{:,}/{:,} \u00b5I".format(self.state["energy"], self.state["capacity"]),)
            return (u"缺少电容", u"插入电容后机器才能工作")
        if topic == "status":
            return tuple(self.status_labels[reason] for reason in self.state["reasons"])
        if topic in self.choices:
            return (self.choices[topic][self.state[topic]],)
        for labels in self.choices.values():
            if topic in labels:
                return (labels[topic],)
        return super(PoweredMachinePanel, self).tip_content(topic)
