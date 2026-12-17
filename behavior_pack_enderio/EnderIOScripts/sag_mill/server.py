import mod.server.extraServerApi as serverApi

from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.io_config import IOConfig
from EnderIOScripts.machines.powered_processor import PoweredProcessor
from EnderIOScripts.sag_mill import BALL_SLOT, BLOCK, CAPACITOR_SLOT, COLLECTION, EFFECT, INPUT_SLOT, MENU_SYNC_TICKS, OUTPUT_SLOTS, SCREEN
from EnderIOScripts.sag_mill.grinding_balls import CONFIG_PATH
from EnderIOScripts.sag_mill.inventory import MillInventory
from EnderIOScripts.sag_mill.machine import CAPACITY, DATA_KEY, STATE, advance, snapshot
from EnderIOScripts.sag_mill.recipes import SagRecipes


INPUTS = (INPUT_SLOT, BALL_SLOT, CAPACITOR_SLOT)


class SagMill(PoweredProcessor):
    quick_slots = (CAPACITOR_SLOT, INPUT_SLOT, BALL_SLOT)
    block = BLOCK
    collection = COLLECTION
    screen = SCREEN
    effect = EFFECT
    particle_height = (0.0, 1.0)
    returns_key = "enderio:sag_returns"
    io_config = IOConfig(DATA_KEY)

    state_store = STATE
    capacity = CAPACITY
    sync_interval = MENU_SYNC_TICKS
    capacitor_slot = CAPACITOR_SLOT
    inputs = INPUTS
    outputs = OUTPUT_SLOTS
    inventory_type = MillInventory
    snapshot = staticmethod(snapshot)

    def load_recipes(self):
        self.recipes = SagRecipes.from_api(serverApi, self.items)
        self.balls = serverApi.GetModConfigJson(CONFIG_PATH)["values"]

    def opening_state(self):
        return {"open": True, "input_rules": self.recipes.input_rules(), "ball_items": sorted(self.balls)}

    def accepts(self, slot, stack):
        if slot == CAPACITOR_SLOT:
            return capacitor_level(dict(stack, count=1)) > 0
        if slot == BALL_SLOT:
            return item_name(stack) in self.balls
        return slot == INPUT_SLOT and self.recipes.find(stack) is not None

    def on_put(self, args):
        location = self.container_location(args)
        if location is None:
            return
        data = self.data_at(*location)
        if data is None or (data[DATA_KEY] or {}).get("delivery"):
            args["cancel"] = True
            return
        stack = args.get("itemDict")
        if not stack_count(stack) or item_name(stack) == "minecraft:air":
            return
        slot = args.get("collectionIndex")
        if slot == CAPACITOR_SLOT:
            valid = capacitor_level(stack) and not self.inventory(*location).read(slot)
        else:
            valid = self.accepts(slot, stack)
        if not valid:
            args["cancel"] = True

    def plan_delivery(self, inventory, state):
        return inventory.delivery(state, self.balls)

    def finish_delivery(self, state, journal):
        if journal["active"]:
            state["active"] = journal["active"]
        else:
            state.pop("active", None)

    def advance(self, state, level, enabled, inventory):
        return advance(state, level, enabled, inventory.read(INPUT_SLOT), self.recipes.find)
