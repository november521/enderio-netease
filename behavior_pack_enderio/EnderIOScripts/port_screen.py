# -*- coding: utf-8 -*-
import mod.client.extraClientApi as clientApi

from EnderIOScripts.conduits.item_config import (
    CHANNEL_FIELDS, CHANNELS, EXTRACTION_TOGGLES, IO_FIELDS, PRIORITY_STEPS,
)


ScreenNode = clientApi.GetScreenNodeCls()
ViewBinder = clientApi.GetViewBinderCls()
CHANNEL_CAPTIONS = {"insert_channel": "存入频道", "extract_channel": "提取频道"}
ICON_ROOT = "textures/ui/enderio/"


class ConduitPortScreen(ScreenNode):
    def __init__(self, namespace, name, params):
        ScreenNode.__init__(self, namespace, name, params)
        self.state = params
        self.session = params["session"]
        self.client = None
        self.channel_field = None
        self.step_index = 0

    def Create(self):
        self.client = clientApi.GetSystem("enderio", "client")
        self.client.panel = self
        for name in IO_FIELDS + EXTRACTION_TOGGLES:
            self.bind_button("/options/" + name, self.toggle)
        for field in CHANNEL_FIELDS:
            self.bind_button("/options/" + field, self.open_palette)
        for channel in CHANNELS:
            self.bind_button("/palette/" + channel, self.select_channel)
        self.bind_button("/palette/back", self.back)
        self.bind_button("/options/priority_down", self.adjust_priority)
        self.bind_button("/options/priority_up", self.adjust_priority)
        self.bind_button("/options/step", self.cycle_step)
        self.show_page()
        self.set_state(self.state)

    def control(self, path):
        return self.GetBaseUIControl("/panel" + path)

    def bind_button(self, path, callback):
        button = self.control(path).asButton()
        button.AddTouchEventParams({"isSwallow": True})
        button.SetButtonTouchUpCallback(callback)

    def label(self, path, text):
        self.control(path).asLabel().SetText(text)

    def set_state(self, state):
        session_changed = self.state["session"] != state["session"]
        self.state = state
        for field in IO_FIELDS:
            self.control("/options/" + field + "/icon").SetVisible(state[field])
        for field in EXTRACTION_TOGGLES:
            suffix = "_enabled" if state[field] else "_disabled"
            self.set_icon(field, field + suffix)
        for field in CHANNEL_FIELDS:
            self.set_icon(field, "dye_color/" + state[field])
        if session_changed:
            self.channel_field = None
            self.step_index = 0
            self.show_page()
        self.update_priority()

    def set_icon(self, control, asset):
        self.control("/options/" + control + "/icon").asImage().SetSprite(ICON_ROOT + asset)

    def show_page(self):
        picking = self.channel_field is not None
        self.control("/options").SetVisible(not picking)
        self.control("/palette").SetVisible(picking)
        if picking:
            self.label("/palette/title", CHANNEL_CAPTIONS[self.channel_field])

    def request(self, option, value):
        self.client.NotifyToServer("ConduitPortAction", {
            "session": self.session, "option": option, "value": value,
        })

    def toggle(self, args):
        option = args["ButtonPath"].rsplit("/", 1)[-1]
        self.request(option, not self.state[option])

    def open_palette(self, args):
        self.channel_field = args["ButtonPath"].rsplit("/", 1)[-1]
        self.show_page()

    def select_channel(self, args):
        if self.channel_field is not None:
            channel = args["ButtonPath"].rsplit("/", 1)[-1]
            self.request(self.channel_field, channel)
            self.back(args)

    def back(self, args):
        self.channel_field = None
        self.show_page()

    def adjust_priority(self, args):
        direction = 1 if args["ButtonPath"].endswith("/priority_up") else -1
        self.request("priority_step", direction * PRIORITY_STEPS[self.step_index])

    def cycle_step(self, args):
        self.step_index = (self.step_index + 1) % len(PRIORITY_STEPS)
        self.update_priority()

    def update_priority(self):
        text = str(self.state["priority"])
        if self.step_index:
            text += " ×%d" % PRIORITY_STEPS[self.step_index]
        self.label("/options/step/label", text)

    @ViewBinder.binding(ViewBinder.BF_ButtonClickUp, "#enderio_port_close")
    def close(self, args):
        clientApi.PopScreen()

    def Destroy(self):
        if self.client is not None and self.client.panel is self:
            self.client.panel = None
            self.client.NotifyToServer("ConduitPortAction", {"session": self.session, "option": "close"})
