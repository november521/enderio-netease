# -*- coding: utf-8 -*-
import time

import mod.client.extraClientApi as clientApi

from EnderIOScripts.container_tooltip import ContainerTooltip
from EnderIOScripts.machines import MENU_ACTION
from EnderIOScripts.machines.ioconfig.overlay import MachineIOOverlay


IO_TIPS = {
    "io": (u"输入/输出配置",),
}


class MachineView(object):
    """Attach a controller after NetEase opens the native block container."""

    def __init__(self, system, root, screen, marker, create_panel):
        self.system = system
        self.root = root
        self.screen = screen
        self.screen_name = screen.split(".")[-1]
        self.marker = marker
        self.create_panel = create_panel
        self.state = None
        self.pushed = False
        self.closing = False
        self.panel = None

    def is_screen(self, args):
        return args.get("screenDef") == self.screen or args.get("screenName") in (self.screen, self.screen_name)

    def on_push(self, args):
        if self.is_screen(args):
            self.pushed = True
            self.closing = False
        elif self.panel and self.panel.io and self.panel.io.visible:
            self.panel.io.preview.drag.leave()

    def on_pop(self, args):
        if self.is_screen(args):
            overlay = self.panel.io if self.panel else None
            print("[EnderIO][IOPreview] screen.pop io_open={}".format(bool(overlay and overlay.visible)))
            if overlay:
                overlay.preview.close()
            self.request("close")
            self.pushed = False
            self.state = self.panel = None

    def on_state(self, args):
        if args.get("open"):
            if self.state is None or self.state["session"] != args["session"]:
                if self.panel and self.panel.io:
                    self.panel.io.preview.close()
                self.panel = None
            self.state = args
        elif self.state is not None and args["session"] == self.state["session"]:
            self.state = args
            if self.panel and not args.get("closed"):
                self.panel.draw(args)

    def request(self, option, **fields):
        if self.state is not None:
            self.system.NotifyToServer(MENU_ACTION, dict(fields, session=self.state["session"], option=option))

    def update(self):
        if not self.pushed or self.closing or self.state is None:
            return
        node = clientApi.GetTopUINode()
        if node is None or not node.GetBaseUIControl(self.root + self.marker):
            return
        if self.state.get("closed"):
            self.closing = True
            print("[EnderIO][IOPreview] server requested screen.pop")
            clientApi.PopTopUI()
            return
        if self.panel is None:
            self.panel = self.create_panel(node, self.root, self.request)
            self.request("ready")
        return self.panel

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
