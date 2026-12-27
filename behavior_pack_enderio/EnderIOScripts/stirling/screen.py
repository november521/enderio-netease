# -*- coding: utf-8 -*-
from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.machines.client.powered import CapacitorEnergyWidget, PoweredMachinePanel


class StirlingPanel(CapacitorEnergyWidget, PoweredMachinePanel):
    preview_entity = "enderio:stirling_io_preview"
    model_name = "enderio_stirling_io_preview"

    def draw_machine(self, state, previous):
        super(StirlingPanel, self).draw_machine(state, previous)
        rate = state["generation"] if state["installed"] and state["status"] == "active" else 0
        set_label_text(self.get("/generation").asLabel(), u"发电功率 %d \u00b5I/t" % rate)
        efficiency = self.get("/efficiency")
        efficiency.SetVisible(state["installed"])
        set_label_text(efficiency.asLabel(), u"效率%d\uff05" % state["efficiency"])
        self.clip("/flame", state["burn_time"] / float(state["burn_duration"] or 1))
