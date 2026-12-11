from functools import partial

from EnderIOScripts.machines.client.view import LoopingMachineView
from EnderIOScripts.stirling import COLLECTION, SCREEN, TITLE
from EnderIOScripts.stirling.inventory import accepts
from EnderIOScripts.stirling.screen import StirlingPanel


class StirlingView(LoopingMachineView):
    sound = "enderio.stirling_generator.burn"
    effect_particles = ("minecraft:basic_smoke_particle", "minecraft:basic_flame_particle")

    def __init__(self, system, root):
        panel = partial(StirlingPanel, conduit_at=system.display.preview_conduit)
        super(StirlingView, self).__init__(system, root, SCREEN, "/panel/stirling_marker", panel)

    def on_put(self, args, capacitor_installed=False):
        if (self.pushed and args.get("collectionType") == COLLECTION
                and args.get("collectionName") == TITLE
                and not accepts(args.get("collectionIndex"), args.get("itemDict"), capacitor_installed)):
            args["cancel"] = True

    def on_add(self, args):
        self.on_put(args, (self.state or {}).get("installed", False))
