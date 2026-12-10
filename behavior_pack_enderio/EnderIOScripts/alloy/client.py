from functools import partial
import random

import mod.client.extraClientApi as clientApi

from EnderIOScripts.alloy import CAPACITOR_SLOT, COLLECTION, INPUT_SLOTS, SCREEN, TITLE
from EnderIOScripts.alloy.native_recipes import NativeRecipes
from EnderIOScripts.alloy.recipes import can_accept
from EnderIOScripts.alloy.screen import AlloyPanel
from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.client.view import MachineView


class AlloyView(MachineView):
    def __init__(self, system, root):
        panel = partial(AlloyPanel, conduit_at=system.display.preview_conduit)
        super(AlloyView, self).__init__(system, root, SCREEN, "/panel/alloy_marker", panel)
        self.clock = 0
        self.game = None
        factory = clientApi.GetEngineCompFactory()
        level = clientApi.GetLevelId()
        self.recipes = NativeRecipes(factory.CreateRecipe(level), factory.CreateItem(level))

    def on_put(self, args):
        if not (self.pushed and args.get("collectionType") == COLLECTION and args.get("collectionName") == TITLE):
            return
        stack = args.get("itemDict")
        if not stack_count(stack) or item_name(stack) == "minecraft:air":
            return  # An empty cursor can take from any slot, including the output.
        slot = args.get("collectionIndex")
        if slot == CAPACITOR_SLOT:
            if not capacitor_level(stack):
                args["cancel"] = True
        elif slot in INPUT_SLOTS:
            state = self.state or {}
            slots = state.get("inputs")
            if slots is None or not can_accept(slots, slot, stack, state["mode"],
                                                self.recipes.tags_for, self.recipes.furnace):
                args["cancel"] = True
        else:
            args["cancel"] = True

    def on_add(self, args):
        self.on_put(args)
        if (args.get("itemDict") and stack_count(args["itemDict"]) and item_name(args["itemDict"]) != "minecraft:air"
                and self.pushed and self.state and self.state.get("installed")
                and args.get("collectionType") == COLLECTION and args.get("collectionName") == TITLE
                and args.get("collectionIndex") == CAPACITOR_SLOT):
            args["cancel"] = True

    def update(self):
        panel = super(AlloyView, self).update()
        if panel is None:
            return
        panel.layout_close_button()
        if self.clock % 200 == 0:
            self.recipes.refresh()
        if self.state.get("installed") is not None:
            self.clock += 1
            panel.animate(self.state, self.clock)

    def on_effect(self, args):
        if self.game is None:
            factory = clientApi.GetEngineCompFactory()
            level = clientApi.GetLevelId()
            self.game = factory.CreateGame(level)
            self.particles = factory.CreateParticleSystem(level)
            self.audio = factory.CreateCustomAudio(level)
        if args["dimension"] == self.game.GetCurrentDimension():
            point = tuple(args["particle"])
            self.particles.Create("minecraft:basic_smoke_particle", point)
            self.particles.Create("minecraft:basic_flame_particle", point)
            if random.random() < 0.1:
                self.audio.PlayCustomMusic("block.furnace.lit", point, 1.0, 1.0, False)
