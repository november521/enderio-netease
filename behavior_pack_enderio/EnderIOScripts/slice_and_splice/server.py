import mod.server.extraServerApi as serverApi

from EnderIOScripts.machines.io_config import IOConfig
from EnderIOScripts.machines.powered_processor import SingleInputProcessor
from EnderIOScripts.slice_and_splice import (
    AXE_SLOT, BLOCK, CAPACITOR_SLOT, COLLECTION, EFFECT, INPUT_SLOTS, MENU_SYNC_TICKS,
    OUTPUT_SLOT, SCREEN, SHEARS_SLOT, SINGLE_SLOTS,
)
from EnderIOScripts.slice_and_splice.inventory import SlicerInventory
from EnderIOScripts.slice_and_splice.machine import CAPACITY, STATE, advance, snapshot
from EnderIOScripts.slice_and_splice.recipes import SlicingRecipes, accepts_slot


class SliceAndSplice(SingleInputProcessor):
    quick_slots = (CAPACITOR_SLOT, AXE_SLOT, SHEARS_SLOT) + INPUT_SLOTS
    block = BLOCK
    collection = COLLECTION
    screen = SCREEN
    effect = EFFECT
    particle_height = (7.0 / 16, 13.0 / 16)
    particle_spread = 0.4
    returns_key = "enderio:slicer_returns"
    io_config = IOConfig(BLOCK)
    state_store = STATE
    capacity = CAPACITY
    capacitor_slot = CAPACITOR_SLOT
    sync_interval = MENU_SYNC_TICKS
    inputs = SINGLE_SLOTS
    outputs = (OUTPUT_SLOT,)
    inventory_type = SlicerInventory
    snapshot = staticmethod(snapshot)

    def load_recipes(self):
        self.recipes = SlicingRecipes.from_api(serverApi, self.items)

    def opening_state(self):
        return {"open": True, "input_rules": self.recipes.rules}

    def accepts(self, slot, stack):
        return accepts_slot(slot, stack, self.recipes.rules, self.items)

    def advance(self, state, level, enabled, inventory):
        inputs = [inventory.read(i) for i in INPUT_SLOTS]
        recipe = self.recipes.find(inputs)
        tools_ready = recipe and all(self.accepts(i, inventory.read(i)) for i in (AXE_SLOT, SHEARS_SLOT))
        return advance(state, level, enabled, recipe, tools_ready)

    def plan_delivery(self, inventory, state):
        return inventory.delivery(state["task"])
