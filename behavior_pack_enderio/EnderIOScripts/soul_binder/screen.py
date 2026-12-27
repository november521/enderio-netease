# -*- coding: utf-8 -*-
from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.machines.client.powered import CapacitorEnergyWidget
from EnderIOScripts.machines.client.progress import AnimatedProgressPanel
from EnderIOScripts.soul_binder.machine import TANK


class SoulBinderPanel(CapacitorEnergyWidget, AnimatedProgressPanel):
    panel_height = 166
    close_switch_height = 0
    preview_entity = "enderio:soul_binder_io_preview"
    model_name = "enderio_soul_binder_io_preview"
    status_labels = dict(AnimatedProgressPanel.status_labels, experience=u"经验液不足，点击经验条可注入经验",
                         empty=u"放入匹配的灵魂瓶和待绑定物品")

    def __init__(self, node, root, request, conduit_at):
        super(SoulBinderPanel, self).__init__(node, root, request, conduit_at)
        self.bind("/panel/xp_hit", self.deposit, "xp")

    def deposit(self, args):
        self.request("deposit_xp")
        if self.touch and self.state is not None:
            self.show_tip("xp", self.get("/xp_hit"))

    def draw_machine(self, state, previous):
        super(SoulBinderPanel, self).draw_machine(state, previous)
        if previous is None or previous["required_level"] != state["required_level"]:
            set_label_text(self.get("/xp_level").asLabel(), u"%d" % state["required_level"])
        # The vanilla HUD draws both end caps. Only the recipe fraction is needed.
        if previous is None or previous["xp"] != state["xp"] or previous["cost"] != state["cost"]:
            cost = state["cost"]
            self.clip("/xp_bar", state["xp"] / float(cost) if cost else 0)

    def tip_content(self, topic):
        if topic == "xp":
            xp, cost = self.state["xp"], self.state["cost"]
            lines = (u"经验液储量 %d / %d mB" % (xp, TANK),)
            if cost:
                lines += (u"配方需求 %d 级（%d mB）" % (self.state["required_level"], cost),)
            if xp < cost:
                lines += (u"还差 %d mB，点击补充" % (cost - xp),)
            return lines
        return super(SoulBinderPanel, self).tip_content(topic)
