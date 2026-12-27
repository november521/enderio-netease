# -*- coding: utf-8 -*-
from functools import partial

from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.fluids import SCREEN, accepts_item, liquid_name, tank_visual
from EnderIOScripts.machines.client.view import LoopingMachineView
from EnderIOScripts.power.client import LiquidPanel


class TankPanel(LiquidPanel):
    preview_entity = "enderio:fluid_tank_io_preview"
    model_name = "enderio_fluid_tank_io_preview"
    tanks = ("input",)
    has_energy = False
    status_labels = dict(LiquidPanel.status_labels, pending=u"等待完成装卸", empty_tank=u"储罐为空",
                         stored=u"已储存流体")

    def preview_appearance(self, state):
        preview = super(TankPanel, self).preview_appearance(state)
        texture, fill = tank_visual(state, state["capacity"])
        preview["molang_dict"].update({"variable.eio_fluid": float(texture), "variable.eio_fill": fill})
        return preview

    def draw_machine(self, state, previous):
        self.limit = state["capacity"]
        self.preview_entity = state["block"] + "_io_preview"
        super(TankPanel, self).draw_machine(state, previous)
        name = liquid_name(state["input"]) if state["input_mb"] else u"储罐为空"
        set_label_text(self.get("/fluid_name").asLabel(), name if len(name) <= 13 else name[:12] + u"…")
        set_label_text(self.get("/amount").asLabel(), u"%d / %d mB" % (state["input_mb"], self.limit))


class TankView(LoopingMachineView):
    title = "EnderIO Fluid Tank"

    def __init__(self, system, root):
        panel = partial(TankPanel, conduit_at=system.display.preview_conduit)
        super(TankView, self).__init__(system, root, SCREEN, "/panel/tank_marker", panel)

    def accepts(self, slot, stack, adding):
        return accepts_item(slot, stack)
