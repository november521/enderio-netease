from functools import partial
import random

import mod.client.extraClientApi as clientApi

from EnderIOScripts.alloy import CAPACITOR_SLOT, INPUT_SLOTS, SCREEN, TITLE
from EnderIOScripts.alloy.native_recipes import NativeRecipes
from EnderIOScripts.alloy.recipes import can_accept
from EnderIOScripts.alloy.screen import AlloyPanel
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.client.view import MachineView


class AlloyView(MachineView):
    title = TITLE

    def __init__(self, system, root):
        panel = partial(AlloyPanel, conduit_at=system.display.preview_conduit)
        super(AlloyView, self).__init__(system, root, SCREEN, "/panel/alloy_marker", panel)
        self.clock = 0
        self.game = None
        factory = clientApi.GetEngineCompFactory()
        level = clientApi.GetLevelId()
        self.recipes = NativeRecipes(factory.CreateRecipe(level), factory.CreateItem(level))

    def accepts(self, slot, stack, adding):
        state = self.state or {}
        if slot == CAPACITOR_SLOT:
            return capacitor_level(stack) and not (adding and state.get("installed"))
        inputs = state.get("inputs")
        return (slot in INPUT_SLOTS and inputs is not None
                and can_accept(inputs, slot, stack, state["mode"], self.recipes.tags_for, self.recipes.furnace))

    def update(self):
        panel = super(AlloyView, self).update()
        if panel is None:
            return
        panel.layout_close_button()
        if self.state.get("installed") is not None:
            self.clock += 1
            if self.clock % 200 == 0:
                self.recipes.refresh()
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
