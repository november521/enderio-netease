from functools import partial

import mod.client.extraClientApi as clientApi

from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.client.view import ProcessingMachineView
from EnderIOScripts.sag_mill import BALL_SLOT, CAPACITOR_SLOT, COLLECTION, INPUT_SLOT, SCREEN, TITLE
from EnderIOScripts.sag_mill.recipes import accepts_input
from EnderIOScripts.sag_mill.screen import SagMillPanel


class SagMillView(ProcessingMachineView):
    collection = COLLECTION
    title = TITLE
    sound = "enderio.sag_mill.tumble"
    effect_particles = ("minecraft:dust_plume", "minecraft:falling_dust_gravel_particle")

    def __init__(self, system, root):
        panel = partial(SagMillPanel, conduit_at=system.display.preview_conduit)
        super(SagMillView, self).__init__(system, root, SCREEN, "/panel/sag_marker", panel)
        self.items = clientApi.GetEngineCompFactory().CreateItem(clientApi.GetLevelId())
        self.input_rules = {}
        self.ball_items = set()

    def on_state(self, args):
        super(SagMillView, self).on_state(args)
        if args.get("open") and self.state is args:
            self.input_rules = args.get("input_rules", {})
            self.ball_items = set(args.get("ball_items", ()))

    def accepts(self, slot, stack, adding):
        if slot == CAPACITOR_SLOT:
            return capacitor_level(stack) and not (adding and (self.state or {}).get("installed"))
        if slot == BALL_SLOT:
            return item_name(stack) in self.ball_items
        return slot == INPUT_SLOT and accepts_input(stack, self.input_rules, self.items)
