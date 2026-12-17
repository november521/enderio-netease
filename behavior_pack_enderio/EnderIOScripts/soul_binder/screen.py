# -*- coding: utf-8 -*-
from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.machines.client.powered import CapacitorEnergyWidget
from EnderIOScripts.machines.client.progress import AnimatedProgressPanel


class SoulBinderPanel(CapacitorEnergyWidget, AnimatedProgressPanel):
    sync_ticks = 4
    panel_height = 166
    compact_close_x = -25
    preview_entity = "enderio:soul_binder_io_preview"
    model_name = "enderio_soul_binder_io_preview"
    status_labels = dict(AnimatedProgressPanel.status_labels, experience=u"经验液不足，点击经验条可注入经验",
                         empty=u"放入匹配的灵魂瓶和待绑定物品")

    def __init__(self, node, root, request, conduit_at):
        super(SoulBinderPanel, self).__init__(node, root, request, conduit_at)
        self.bind("/panel/xp_hit", self.deposit, "xp")
        if not self.touch:
            self.get_control("/compact_close_area").SetVisible(False)

    def layout_close_button(self):
        if self.touch:
            super(SoulBinderPanel, self).layout_close_button()

    def deposit(self, args):
        self.request("deposit_xp")
        if self.touch and self.state is not None:
            self.show_tip("xp", self.get("/xp_hit"))

    def draw_machine(self, state, previous):
        super(SoulBinderPanel, self).draw_machine(state, previous)
        if previous is None or previous["required_level"] != state["required_level"]:
            label = u"%d" % state["required_level"]
            for path in ("/xp_left", "/xp_right", "/xp_up", "/xp_down", "/xp_level"):
                set_label_text(self.get(path).asLabel(), label)
        # ExperienceCraftingWidget leaves the last pixel of the HUD border intact.
        cost = state["cost"]
        pixels = min(64, max(0, state["xp"] * 65 // cost - 1)) if cost else 1
        self.clip("/xp_bar", pixels / 65.0)

    def tip_content(self, topic):
        if topic == "xp":
            xp, cost = self.state["xp"], self.state["cost"]
            lines = (u"经验液 %d / %d mB" % (xp, cost),)
            if xp < cost:
                return lines + (u"点击补充所缺经验",)
            return lines
        return super(SoulBinderPanel, self).tip_content(topic)
