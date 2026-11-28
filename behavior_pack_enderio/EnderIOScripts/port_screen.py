# -*- coding: utf-8 -*-
import mod.client.extraClientApi as clientApi


ScreenNode = clientApi.GetScreenNodeCls()
ViewBinder = clientApi.GetViewBinderCls()
FACE_NAMES = {"down": "下", "up": "上", "north": "北", "south": "南", "west": "西", "east": "东"}
OPTION_NAMES = {"insert": "存入", "extract": "提取"}


class ConduitPortScreen(ScreenNode):
    def __init__(self, namespace, name, params):
        ScreenNode.__init__(self, namespace, name, params)
        self.state = params
        self.session = params["session"]
        self.client = None

    def Create(self):
        self.client = clientApi.GetSystem("enderio", "client")
        self.client.panel = self
        for name, callback in (("insert", self.toggle_insert), ("extract", self.toggle_extract),
                               ("close", self.close)):
            button = self.GetBaseUIControl("/panel/" + name).asButton()
            button.AddTouchEventParams({"isSwallow": True})
            button.SetButtonTouchUpCallback(callback)
        self.set_state(self.state)

    def set_state(self, state):
        self.state = state
        self.GetBaseUIControl("/panel/title").asLabel().SetText("物品导管 · %s侧端口" % FACE_NAMES[state["face"]])
        for option, caption in OPTION_NAMES.items():
            label = self.GetBaseUIControl("/panel/" + option + "/label").asLabel()
            label.SetText("%s：%s" % (caption, "开启" if state[option] else "关闭"))

    def request(self, option):
        self.client.NotifyToServer("ConduitPortAction", {
            "session": self.session, "option": option, "enabled": not self.state[option],
        })

    def toggle_insert(self, args):
        self.request("insert")

    def toggle_extract(self, args):
        self.request("extract")

    @ViewBinder.binding(ViewBinder.BF_ButtonClickUp, "#enderio_port_close")
    def close(self, args):
        clientApi.PopScreen()

    def Destroy(self):
        if self.client is not None and self.client.panel is self:
            self.client.panel = None
            self.client.NotifyToServer("ConduitPortAction", {"session": self.session, "option": "close"})
