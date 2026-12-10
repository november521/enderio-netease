# -*- coding: utf-8 -*-
import time

import mod.client.extraClientApi as clientApi

from EnderIOScripts.container_tooltip import ContainerTooltip
from EnderIOScripts.machines.client.ioconfig.overlay import MachineIOOverlay


IO_TIPS = {
    "io": (u"输入/输出配置",),
}


class MachineScreen(object):
    def __init__(self, node, root, request):
        self.node = node
        self.root = root
        self.request = request
        self.state = None
        self.io = None
        self.tip_topic = None
        self.tip_trigger = None
        self.tip_until = None
        self.tip_lines = ()
        self.touch = clientApi.GetPlatform() != 0 or clientApi.IsTouchWithMouse()
        self.tooltip = ContainerTooltip(self.get_control)

    def add_io_config(self, face_texture, appearance, model_name, conduit_at):
        self.io = MachineIOOverlay(lambda path: self.get("/io_overlay" + path),
                                   self.cycle_io, face_texture, appearance, model_name,
                                   lambda: self.get_control("/tooltip_layer").GetSize(), conduit_at)
        self.bind("/panel/io", self.toggle_io, "io")

    def toggle_io(self, args):
        self.get("/inventory").SetVisible(not self.io.toggle())
        self.hide_tip()

    def cycle_io(self, position, face):
        self.request("cycle_io", position=position, face=face)

    def get_control(self, path):
        return self.node.GetBaseUIControl(self.root + path)

    def get(self, path):
        return self.get_control("/panel" + path)

    def bind(self, path, callback, topic=None):
        control = self.get_control(path)
        button = control.asButton()
        button.AddTouchEventParams({"isSwallow": True})
        if callback is None:
            callback = lambda args: self.click_tip(topic, control)
        button.SetButtonTouchUpCallback(callback)
        if topic and not self.touch:
            button.AddHoverEventParams()
            button.SetButtonHoverInCallback(lambda args: self.hover_in(topic, args))
            button.SetButtonHoverOutCallback(lambda args: self.hover_out(topic))

    def draw(self, state):
        previous = self.state
        self.state = state
        self.draw_machine(state, previous)
        if self.io is not None:
            self.io.update(state)
        self.refresh_tip()

    def draw_machine(self, state, previous):
        raise NotImplementedError

    def animate(self, state, clock):
        if self.io and self.io.visible and self.io.position is not None:
            self.io.preview.tick(clock)
        if self.tip_until is not None and time.time() >= self.tip_until:
            self.hide_tip()

    def hover_in(self, topic, args):
        self.show_tip(topic)

    def hover_out(self, topic):
        if self.tip_topic == topic:
            self.hide_tip()

    def click_tip(self, topic, control):
        if self.touch and topic == self.tip_topic:
            self.hide_tip()
        else:
            self.show_tip(topic, control if self.touch else None)

    def show_tip(self, topic, trigger=None):
        self.tip_topic = topic
        self.tip_trigger = trigger
        self.tip_until = time.time() + 1.5 if trigger is not None else None
        self.tip_lines = ()
        self.refresh_tip()

    def hide_tip(self):
        self.tip_topic = self.tip_trigger = self.tip_until = None
        self.tip_lines = ()
        self.tooltip.hide()

    def tip_content(self, topic):
        return IO_TIPS[topic]

    def refresh_tip(self):
        if self.tip_topic is None or self.state is None:
            return
        lines = self.tip_content(self.tip_topic)
        if lines == self.tip_lines:
            return
        self.tip_lines = lines
        if self.tip_trigger is not None:
            self.tooltip.show_notice(lines, self.tip_trigger)
        else:
            self.tooltip.show_hover(lines)
