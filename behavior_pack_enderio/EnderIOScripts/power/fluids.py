"""IML port shared by bidirectional storage, the input-only engine and the two-tank vat."""
from EnderIOScripts.fluids import CAPACITIES, change, components_of
from EnderIOScripts.machines.io_config import can_connect, can_input, mode_at, NONE, BOTH, PUSH
from EnderIOScripts.power import VAT


class TankPort(object):
    def __init__(self, machine, dim, pos, face):
        self.machine, self.dim, self.pos, self.face = machine, dim, pos, face
        self.stack = machine.server.iml.create_fluid_stack
        self.storage = machine.block in CAPACITIES

    def get_tanks(self):
        return 2 if self.machine.block == VAT else 1

    def get_tank_capacity(self, tank):
        if not 0 <= tank < self.get_tanks():
            raise IndexError(tank)
        return self.machine.tank_capacity

    def read(self):
        data = self.machine.data_at(self.dim, self.pos)
        if data is None:
            return None, {}, None
        state = self.machine.state_store.read(data)
        mode = mode_at(state["faces"], self.face)
        return (data, state, mode) if can_connect(mode) else (None, {}, None)

    def contents(self, state, key):
        amount = state.get(key + "_mb", 0)
        return self.stack(state[key], amount, components_of(state)) if amount else self.stack()

    def get_fluid_in_tank(self, tank):
        self.get_tank_capacity(tank)
        return self.contents(self.read()[1], "output" if tank else "input")

    def accepts(self, state, stack):
        return bool(stack.amount and (self.storage or not stack.components)
                    and self.machine.valid_input(state, stack.fluid_id))

    def is_fluid_valid(self, tank, stack):
        self.get_tank_capacity(tank)
        data, state, _ = self.read()
        return data is not None and tank == 0 and self.accepts(state, stack)

    def fill(self, stack, simulate=False):
        data, state, mode = self.read()
        if data is None or not can_input(mode) or "delivery" in state or not self.accepts(state, stack):
            return 0
        stored = self.contents(state, "input")
        if stored.amount and not stored.same_fluid_and_components(stack):
            return 0
        amount = min(self.machine.tank_capacity - stored.amount, stack.amount)
        if amount <= 0:
            return 0
        if not simulate:
            updated = change(state, stack.fluid_id, stored.amount + amount, stack.components)
            if not self.machine.state_store.save(data, updated):
                return 0
        return amount

    def drain(self, request, simulate=False):
        data, state, mode = self.read()
        if data is None or mode not in (NONE, BOTH, PUSH) or "delivery" in state:
            return self.stack()
        stored = self.contents(state, "input" if self.storage else "output")
        if not stored.amount:
            return self.stack()
        if hasattr(request, "fluid_id"):
            if not stored.same_fluid_and_components(request):
                return self.stack()
            request = request.amount
        # IML validates whole nonnegative mB before the capacity clamp and debit.
        drained = stored.copy_with_amount(request)
        if drained.amount > stored.amount:
            drained = stored
        if not simulate and drained.amount:
            left = stored.amount - drained.amount
            updated = (change(state, stored.fluid_id, left, stored.components) if self.storage
                       else dict(state, output_mb=left))
            if not self.machine.state_store.save(data, updated):
                return self.stack()
        return drained
