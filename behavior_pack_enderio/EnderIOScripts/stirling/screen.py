# -*- coding: utf-8 -*-
import math

from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.machines.client.powered import PoweredMachinePanel


class StirlingPanel(PoweredMachinePanel):
    textures = face_textures = "textures/ui/enderio/stirling/"
    preview_entity = "enderio:stirling_io_preview"
    model_name = "enderio_stirling_io_preview"

    def draw_machine(self, state, previous):
        super(StirlingPanel, self).draw_machine(state, previous)
        set_label_text(self.get("/generation").asLabel(), u"正在发电%.2f\u00b5I/t" % state["generation"])
        efficiency = self.get("/efficiency")
        efficiency.SetVisible(state["installed"])
        set_label_text(efficiency.asLabel(), u"效率%d\uff05" % state["efficiency"])
        self.clip("/flame", state["burn_time"] / float(state["burn_duration"] or 1))
        self.get("/capacitor_hint").SetVisible(not state["installed"])
        self.get("/capacitor_arrow").SetVisible(not state["installed"])
        self.get("/capacitor_ghost").SetVisible(not state["installed"])

    def animate(self, state, clock):
        super(StirlingPanel, self).animate(state, clock)
        if not state["installed"]:
            self.icon("/capacitor_arrow", "capacitor_arrow_%d" % (clock % 90 // 10))
            self.get("/capacitor_hint").SetPosition((12, 27 + round(math.sin(clock * 0.05) * 12)))
