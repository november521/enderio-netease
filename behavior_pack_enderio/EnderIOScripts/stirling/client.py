from functools import partial

from EnderIOScripts.machines.client.view import LoopingMachineView
from EnderIOScripts.stirling import SCREEN, TITLE
from EnderIOScripts.stirling.inventory import accepts
from EnderIOScripts.stirling.screen import StirlingPanel


class StirlingView(LoopingMachineView):
    title = TITLE
    sound = "enderio.stirling_generator.burn"
    effect_particles = ("minecraft:basic_smoke_particle", "minecraft:basic_flame_particle")

    def __init__(self, system, root):
        panel = partial(StirlingPanel, conduit_at=system.display.preview_conduit)
        super(StirlingView, self).__init__(system, root, SCREEN, "/panel/stirling_marker", panel)

    def accepts(self, slot, stack, adding):
        return accepts(slot, stack, adding and (self.state or {}).get("installed"))
