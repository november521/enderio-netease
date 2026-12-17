from EnderIOScripts.machines.io_config import can_input
from EnderIOScripts.soul_binder.machine import STATE, TANK

XP_FLUID = "enderio:fluid_xp_juice_still"


class ExperienceTank(object):
    """One fill-only IML tank backed by the same state as the crafting task."""
    def __init__(self, machine, dimension, position, face):
        self.machine = machine
        self.dimension = dimension
        self.position = position
        self.face = face

    def get_tanks(self):
        return 1

    def get_tank_capacity(self, tank):
        if tank != 0:
            raise IndexError(tank)
        return TANK

    def get_fluid_in_tank(self, tank):
        self.get_tank_capacity(tank)
        data = self.machine.data_at(self.dimension, self.position)
        amount = STATE.read(data).get("xp", 0) if data is not None else 0
        return self.machine.server.iml.create_fluid_stack(XP_FLUID, amount)

    def is_fluid_valid(self, tank, stack):
        self.get_tank_capacity(tank)
        return stack.fluid_id == XP_FLUID and not stack.components

    def fill(self, stack, simulate=False):
        if not self.is_fluid_valid(0, stack):
            return 0
        data = self.machine.data_at(self.dimension, self.position)
        if data is None or not can_input(self.machine.io_config.get_mode(data, self.face)):
            return 0
        state = STATE.read(data)
        amount = min(TANK - state.get("xp", 0), stack.amount)
        if amount and not simulate:
            if not STATE.save(data, dict(state, xp=state.get("xp", 0) + amount)):
                return 0
        return amount

    def drain(self, request, simulate=False):
        return self.machine.server.iml.create_fluid_stack()
