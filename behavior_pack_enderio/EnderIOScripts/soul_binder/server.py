from EnderIOScripts.machines.io_config import IOConfig, can_input
from EnderIOScripts.machines.powered_processor import SingleInputProcessor
from EnderIOScripts.soul_binder import BLOCK, CAPACITOR, EFFECT, INPUTS, MATERIAL, OUTPUTS, SCREEN, VIAL
from EnderIOScripts.soul_binder.experience import ExperienceTank
from EnderIOScripts.soul_binder.inventory import BinderInventory
from EnderIOScripts.soul_binder.machine import CAPACITY, MB_PER_POINT, STATE, TANK, advance, experience_cost, snapshot
from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes


class SoulBinder(SingleInputProcessor):
    quick_slots = (CAPACITOR, VIAL, MATERIAL)
    block = BLOCK
    screen = SCREEN
    effect = EFFECT
    particle_height = (7.0 / 16, 13.0 / 16)
    particle_spread = 0.4
    returns_key = "enderio:binder_returns"
    io_config = IOConfig(BLOCK)
    state_store = STATE
    capacity = CAPACITY
    capacitor_slot = CAPACITOR
    sync_interval = 4
    inputs = INPUTS
    outputs = OUTPUTS
    inventory_type = BinderInventory
    snapshot = staticmethod(snapshot)

    def load_recipes(self):
        self.config = self.server.soul_config
        self.recipes = SoulBindingRecipes(self.config, self.items, self.server.souls)

    def register(self):
        super(SoulBinder, self).register()
        register = getattr(self.server.iml, "register_block_fluid_handler", None)
        if register:
            register(BLOCK, self.fluid_port)

    def fluid_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is not None and can_input(self.io_config.get_mode(data, face)):
            return ExperienceTank(self, dimension, position, face)

    def opening_state(self):
        return {"open": True, "recipes": self.config}

    def accepts(self, slot, stack):
        return self.recipes.accepts(slot, stack)

    def deposit_xp(self, data, player, dimension, position):
        state = STATE.read(data)
        stored = state.get("xp", 0)
        inv = self.inventory(dimension, position)
        key = self.recipes.find(inv.read(VIAL), inv.read(MATERIAL))
        if key is None:
            return
        missing = experience_cost(self.recipes.records[key]["experience"]) - stored
        if missing <= 0 or "delivery" in state:
            return
        exp = self.server.factory.CreateExp(player)
        before = exp.GetPlayerTotalExp()
        if before is None or before <= 0:
            return
        points = min(before, (missing + MB_PER_POINT - 1) // MB_PER_POINT, (TANK - stored) // MB_PER_POINT)
        if points > 0 and exp.SetPlayerTotalExp(before - points):
            if not STATE.save(data, dict(state, xp=stored + points * MB_PER_POINT)):
                exp.SetPlayerTotalExp(before)

    def advance(self, state, level, enabled, inventory):
        vial = inventory.read(VIAL)
        soul = self.server.souls.get_vial_soul(vial)
        key = self.recipes.match(soul, inventory.read(MATERIAL))
        vial_key = soul.entity_type if soul else None
        return advance(state, level, enabled, key, self.recipes.records.get(key), vial_key)

    def plan_delivery(self, inventory, state):
        recipe = self.recipes.records[state["task"]["recipe"]]
        product = self.recipes.product(recipe, inventory.read(VIAL), inventory.read(MATERIAL))
        if not product:
            return None
        return inventory.delivery(product, experience_cost(recipe["experience"]))

    def finish_delivery(self, state, journal):
        state["xp"] = state.get("xp", 0) - journal["experience"]
