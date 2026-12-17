from functools import partial

import mod.client.extraClientApi as clientApi

from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.client.view import ProcessingMachineView
from EnderIOScripts.soul_binder import COLLECTION, SCREEN, TITLE
from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes
from EnderIOScripts.soul_binder.screen import SoulBinderPanel


class SoulBinderView(ProcessingMachineView):
    collection = COLLECTION
    title = TITLE
    sound = "enderio.soul_binder.grind"
    effect_particles = ("enderio:machine_soul_flame",)

    def __init__(self, system, root):
        panel = partial(SoulBinderPanel, conduit_at=system.display.preview_conduit)
        super(SoulBinderView, self).__init__(system, root, SCREEN, "/panel/binder_marker", panel)
        self.items = clientApi.GetEngineCompFactory().CreateItem(clientApi.GetLevelId())
        self.recipes = None

    def on_state(self, args):
        super(SoulBinderView, self).on_state(args)
        if args.get("open") and self.state is args:
            self.recipes = SoulBindingRecipes(args["recipes"], self.items)

    def accepts(self, slot, stack, adding):
        return not adding and stack_count(stack) == 1 and self.recipes and self.recipes.accepts(slot, stack)
