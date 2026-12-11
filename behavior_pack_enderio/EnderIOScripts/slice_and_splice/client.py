from functools import partial

import mod.client.extraClientApi as clientApi

from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.client.view import ProcessingMachineView
from EnderIOScripts.slice_and_splice import COLLECTION, SCREEN, TITLE
from EnderIOScripts.slice_and_splice.recipes import accepts_slot
from EnderIOScripts.slice_and_splice.screen import SlicerPanel


class SlicerView(ProcessingMachineView):
    collection = COLLECTION
    title = TITLE
    sound = "enderio.slice_and_splice.slice"
    effect_particles = ("minecraft:small_soul_fire_flame",)

    def __init__(self, system, root):
        panel = partial(SlicerPanel, conduit_at=system.display.preview_conduit)
        super(SlicerView, self).__init__(system, root, SCREEN, "/panel/slicer_marker", panel)
        self.items = clientApi.GetEngineCompFactory().CreateItem(clientApi.GetLevelId())
        self.input_rules = ()

    def on_state(self, args):
        super(SlicerView, self).on_state(args)
        if args.get("open") and self.state is args:
            self.input_rules = args.get("input_rules", ())

    def accepts(self, slot, stack, adding):
        # Empty slots and swaps use TryPut. TryAdd would merge into the occupied slot.
        if adding or stack_count(stack) != 1:
            return False
        return accepts_slot(slot, stack, self.input_rules, self.items)
