# -*- coding: utf-8 -*-
import time

from EnderIOScripts.conduits.item_filter import FILTER_FIELDS, FILTER_MODE_LABELS, SAMPLE_COUNT


BUTTON_TIPS = {
    "insert_config": u"配置存入过滤器",
    "extract_config": u"配置提取过滤器",
    "back": u"返回导管",
}


class PortInventoryScreen(object):
    def __init__(self, screen):
        self.screen = screen
        self.filters = {}
        self.editing = None
        self.clearing = False
        self.pending = None

    def create(self):
        for field in FILTER_FIELDS:
            self.bind("/filter_slots/" + field.replace("_filter", "_config"), self.open_editor, tooltip=True)
        self.bind("/filter_editor/mode", self.change_mode, tooltip=True)
        self.bind("/filter_editor/back", self.close_editor, tooltip=True)
        self.bind("/filter_editor/clear", self.toggle_clear, tooltip=True)
        for index in range(SAMPLE_COUNT):
            self.bind("/filter_editor/samples/sample_{}/clear_hit".format(index), self.clear_sample)

    def bind(self, path, callback, tooltip=False):
        self.screen.bind_button("/panel" + path, callback, tooltip=tooltip)

    @staticmethod
    def button_name(args):
        return args["ButtonPath"].rsplit("/", 1)[-1]

    def draw_item(self, path, sample):
        control = self.screen.control(path + "/item")
        control.SetVisible(sample is not None)
        if sample is not None:
            control.asItemRenderer().SetUiItem(sample[0], sample[1], False, {})

    def open_editor(self, args):
        name = self.button_name(args)
        self.request("filter_editor", name.replace("_config", "_filter"), "/filter_slots/" + name)

    def close_editor(self, args):
        self.request("filter_editor", None, "/filter_editor/back")

    def show_editor(self, field):
        self.editing = field
        self.clearing = False
        self.screen.back(None)
        main = field is None
        for path in ("/background", "/tab", "/tab_join", "/tab_icon", "/options", "/filter_slots", "/close"):
            self.screen.control(path).SetVisible(main)
        self.screen.control("/filter_editor").SetVisible(not main)
        self.screen.control("/inventory").SetPosition((22, 112) if main else (22, 87))
        if not main:
            self.update_clear_mode()

    def draw_editor(self, settings, previous):
        if previous is None or settings["deny"] != previous["deny"]:
            self.screen.control("/filter_editor/mode/allow").SetVisible(not settings["deny"])
            self.screen.control("/filter_editor/mode/deny").SetVisible(settings["deny"])
        for index, sample in enumerate(settings["samples"]):
            if previous is None or sample != previous["samples"][index]:
                self.draw_item("/filter_editor/samples/sample_{}".format(index), sample)

    def change_mode(self, args):
        if self.editing:
            self.request("filter_mode", {"field": self.editing, "deny": not self.filters[self.editing]["deny"]},
                         "/filter_editor/mode")

    def toggle_clear(self, args):
        self.clearing = not self.clearing
        self.update_clear_mode()

    def update_clear_mode(self):
        for index in range(SAMPLE_COUNT):
            self.screen.control("/filter_editor/samples/sample_{}/clear_hit".format(index)).SetVisible(self.clearing)
        self.screen.control("/filter_editor/sample_targets").SetVisible(not self.clearing)
        self.screen.control("/filter_editor/clear/active").SetVisible(self.clearing)
        self.screen.touch_label("/filter_editor/hint", u"点样本格清除" if self.clearing else u"物品栏")
        if self.screen.hovered is not None:
            self.screen.update_tooltip()

    def clear_sample(self, args):
        if self.editing and self.clearing:
            path = args["ButtonPath"].rsplit("/", 2)[-2]
            index = int(path.split("_")[-1])
            self.request("filter_clear", {"field": self.editing, "sample": index}, "/filter_editor/clear")

    def request(self, action, value, trigger):
        if self.pending is None:
            request_id = self.screen.next_request_id()
            self.pending = request_id, action, trigger, time.time() + 3.0
            self.screen.request(action, value, request_id)

    def update(self):
        if self.pending is not None and time.time() >= self.pending[3]:
            _, _, trigger, _ = self.pending
            self.pending = None
            self.notice(u"操作未确认，请重试", trigger)

    def notice(self, text, trigger):
        self.screen.hide_tooltip()
        self.screen.show_notice(text, trigger)

    def tooltip(self, button):
        if button in BUTTON_TIPS:
            return (BUTTON_TIPS[button],)
        if button == "clear":
            return (u"完成清除" if self.clearing else u"清除样本",)
        if button == "mode" and self.editing:
            return (FILTER_MODE_LABELS[self.filters[self.editing]["deny"]],)
        return ()

    def set_state(self, state, session_changed):
        if session_changed:
            self.pending = None
        before, self.filters = self.filters, state.get("filters") or {}
        for field in FILTER_FIELDS:
            active = self.filters.get(field) is not None
            if session_changed or active != (before.get(field) is not None):
                self.screen.control("/filter_slots/" + field.replace("_filter", "_config")).SetVisible(active)

        editing = state.get("filter_editor")
        changed_editor = self.editing != editing
        if changed_editor or session_changed:
            self.show_editor(editing)
        if editing is not None:
            self.draw_editor(self.filters[editing], None if changed_editor else before.get(editing))
        if self.pending is not None and self.pending[0] == state.get("request_id"):
            _, action, trigger, _ = self.pending
            self.pending = None
            if state.get("rejected"):
                self.notice(u"请检查过滤器是否仍在槽内", trigger)
            elif self.screen.touch_mode and action == "filter_mode" and self.editing:
                self.notice(FILTER_MODE_LABELS[self.filters[self.editing]["deny"]], trigger)
