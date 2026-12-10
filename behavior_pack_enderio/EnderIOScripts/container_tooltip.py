# -*- coding: utf-8 -*-
LAYER_PATH = "/tooltip_layer"
HOVER_PATH = LAYER_PATH + "/hover"
NOTICE_PATH = LAYER_PATH + "/notice"
GAP = 4
EDGE = 2


def ui_text(text):
    return text.encode("utf-8") if isinstance("", bytes) else text


def set_label_text(label, text):
    label.SetText(ui_text(text))


class ContainerTooltip(object):
    """Feed mod text to the vanilla container tooltip controls."""

    def __init__(self, get_control):
        self.get_control = get_control

    def hide(self):
        self.get_control(HOVER_PATH).SetVisible(False)
        self.get_control(NOTICE_PATH).SetVisible(False)

    def show_hover(self, lines):
        hover = self.get_control(HOVER_PATH)
        hover.SetPropertyBag({"#hover_text": ui_text(u"\n".join(lines))})
        hover.SetVisible(True)

    def show_notice(self, lines, trigger, placement="side"):
        notice = self.get_control(NOTICE_PATH)
        label = self.get_control(NOTICE_PATH + "/text")
        label.asLabel().SetText(ui_text(u"\n".join(lines)), True)
        text_width, text_height = label.GetSize()
        # common.item_panel_image sizes itself to the text plus eight UI units.
        width, height = text_width + 8, text_height + 8

        layer = self.get_control(LAYER_PATH)
        origin_x, origin_y = layer.GetGlobalPosition()
        view_width, view_height = layer.GetSize()
        x, y = trigger.GetGlobalPosition()
        x, y = x - origin_x, y - origin_y
        trigger_width, trigger_height = trigger.GetSize()
        if placement == "side":
            left = x + trigger_width + GAP
            if left + width + EDGE > view_width:
                left = x - GAP - width
            top = y + (trigger_height - height) / 2.0
        else:
            left = x
            top = y - GAP - height if placement == "above" else y + trigger_height + GAP

        left = max(EDGE, min(left, view_width - width - EDGE))
        top = max(EDGE, min(top, view_height - height - EDGE))
        notice.SetPosition((left, top))
        notice.SetVisible(True)
