# -*- coding: utf-8 -*-
import mod.client.extraClientApi as clientApi

from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.machines import io_config
from EnderIOScripts.machines.client.ioconfig.preview import MachinePreview


MODE_LABELS = {
    io_config.NONE: u"无", io_config.PUSH: u"推送", io_config.PULL: u"拉取",
    io_config.BOTH: u"推拉", io_config.DISABLED: u"禁用",
}
NAMES = {
    "north": u"北", "south": u"南", "west": u"西", "east": u"东", "up": u"上", "down": u"下",
}


class MachineIOOverlay(object):
    def __init__(self, get_control, cycle_face, appearance, model_name, screen_size, conduit_at):
        self.get_control = get_control
        self.cycle_face = cycle_face
        self.appearance = appearance
        self.preview = MachinePreview(get_control, model_name, clientApi,
                                      screen_size, conduit_at, self.select_face)
        self.visible = False
        self.selected_face = None
        self.position = None
        self.caption = u""
        neighbors = get_control("/neighbors").asButton()
        neighbors.AddTouchEventParams({"isSwallow": True})
        neighbors.SetButtonTouchUpCallback(self.preview.toggle_neighbors)

    def toggle(self):
        self.visible = not self.visible
        self.get_control("").SetVisible(self.visible)
        if self.visible and self.position is not None:
            self.preview.open(self.position)
        else:
            self.preview.close()
        return self.visible

    def select_face(self, face):
        if self.visible and self.position is not None:
            self.selected_face = face
            self.cycle_face(self.position, face)

    def update(self, state):
        position = tuple(state.get("selected", state["position"]))
        moved = self.position != position
        if moved:
            self.selected_face = None
            self.position = position
        self.preview.set_appearance(self.appearance(state))
        if self.visible and moved:
            self.preview.open(position)

        caption = u""
        if self.selected_face:
            mode = io_config.mode_at(state["faces"], self.selected_face)
            caption = NAMES[self.selected_face] + u"  " + MODE_LABELS[mode]
        if self.caption != caption:
            set_label_text(self.get_control("/face_mode").asLabel(), caption)
            self.caption = caption
