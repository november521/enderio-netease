from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import adjacent, FACES
from EnderIOScripts.fluids import CAPACITIES
from EnderIOScripts.machines import CRAFT_SYNC_TICKS
from EnderIOScripts.machines.automation import transfer
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.inventory import NativeInventory
from EnderIOScripts.machines.io_config import IOConfig, can_connect, mode_at, can_pull, BOTH, PUSH
from EnderIOScripts.machines.powered_processor import BatchProcessor
from EnderIOScripts.machines.process_state import ProcessState, crafting_progress
from EnderIOScripts.power import ENGINE, ENGINE_SCREEN, VAT, VAT_SCREEN
from EnderIOScripts.power.buckets import exchange
from EnderIOScripts.power.energy import GeneratorPort
from EnderIOScripts.power.fluids import TankPort
from EnderIOScripts.power.recipes import Fermentation, generate


class LiquidMachine(BatchProcessor):
    inputs = ()
    outputs = ()

    def register(self):
        super(LiquidMachine, self).register()
        register = getattr(self.server.iml, "register_block_fluid_handler", None)
        if register:
            register(self.block, self.fluid_port)

    def on_use(self, args):
        if not args.get("cancel") and self.items is not None and exchange(self, args):
            args["cancel"] = True
            return
        super(LiquidMachine, self).on_use(args)

    def fluid_port(self, dim, pos, face):
        data = self.data_at(dim, pos)
        if data is not None and can_connect(self.io_config.get_mode(data, face)):
            return TankPort(self, dim, pos, face)

    def on_tick(self, args):
        if self.items is None:
            return
        dim, pos = args["dimension"], (args["posX"], args["posY"], args["posZ"])
        data = self.data_at(dim, pos)
        if data is None:
            return
        state = self.state_store.read(data)
        inv = self.inventory(dim, pos)
        phase = (self.server.machine_clock + sum(pos)) % 20
        mode = state["redstone"]
        enabled = redstone_control.is_active(mode, redstone_control.is_signal_sensitive(mode)
                                             and self.server.has_redstone_signal(dim, pos))
        if not phase and enabled and not state.get("delivery"):
            if self.inputs:
                transfer(self, dim, pos, state["faces"], inv, lambda m: self.port(inv, m), self.inputs, ())
            if hasattr(self.server.iml, "try_fluid_transfer"):
                self.transfer_fluids(dim, pos, state["faces"])
                state = self.state_store.read(data)
        level = capacitor_level(inv.read(0)) if self.block == ENGINE else 0
        if "delivery" in state:
            state, reason = self.deliver(data, state, inv)
        else:
            updated, reason = self.advance(state, inv, level, enabled)
            if updated != state and not self.state_store.save(data, updated):
                return
            state = updated
            if reason == "ready":
                state, reason = self.deliver(data, state, inv)
        if level and state["energy"]:
            self.output(data, level).push(self.server, dim, [(pos, range(6))], state["faces"])
        active = reason == "active"
        regular_update = phase % CRAFT_SYNC_TICKS == 0
        completed = self.block == VAT and active and "task" not in state
        if regular_update or completed:
            states = self.block_states.GetBlockStates(pos, dim) or {}
            if regular_update and "enderio:active" in states and states["enderio:active"] != active:
                states["enderio:active"] = active
                self.server.power_placement.set_states(self.block_states, dim, pos, self.block, states)
                data = self.data_at(dim, pos)
                if data is None:
                    return
            self.server.machine_menus.sync(self, dim, pos, lambda: self.snapshot(
                self.state_store.read(data), level, reason, states.get("minecraft:cardinal_direction", "north"), completed))
            if active and not phase and self.block == ENGINE:
                self.emit(dim, pos, states)
        elif active and self.block == VAT:
            self.server.machine_menus.sync_progress(self, dim, pos, phase, state)

    def transfer_fluids(self, dim, pos, faces):
        for i, face in enumerate(FACES):
            mode = mode_at(faces, face)
            if not can_pull(mode) and mode != PUSH:
                continue
            target = adjacent(pos, i)
            other = self.server.fluid_port(dim, target, i ^ 1)
            if not other:
                continue
            port = self.fluid_port(dim, pos, face)
            if port is None:
                continue
            if (self.block == VAT or self.block in CAPACITIES) and mode in (PUSH, BOTH):
                moved = self.move_fluid(port, other, dim, pos, i, target)
                if moved and self.block in CAPACITIES:
                    continue
            if can_pull(mode):
                self.move_fluid(other, port, dim, target, i ^ 1, pos)

    def move_fluid(self, source, target, dim, start, face, end):
        # The conduit recovery queue persists any remainder refused by both ends.
        network = self.server.conduits.fluid
        if network.returns is None or network.returns.blocks(dim, start, face):
            return
        for index in range(source.get_tanks()):
            stack = source.get_fluid_in_tank(index)
            if not stack.amount:
                continue
            request = stack if self.block in CAPACITIES else stack.copy_with_amount(min(1000, stack.amount))
            result = self.server.iml.try_fluid_transfer(source, target, request)
            if result.remainder.amount:
                from EnderIOScripts.conduits.fluid import Endpoint
                network.returns.stash(dim, Endpoint(start, face, {}), Endpoint(end, face ^ 1, {}), result.remainder)
                return True
            if result.moved.amount:
                return True

    def snapshot(self, state, level, reason, facing, completed=False):
        status = {"active": "active", "redstone": "disabled", "empty": "idle"}.get(reason, "error")
        task = state.get("task") or {}
        recipe = task.get("recipe", {})
        fuel = self.fuels.get(state.get("soul"), {}).get("fluid", "").lstrip("#") if self.block == ENGINE else ""
        return dict(fuel=fuel, facing=facing, active=reason == "active", reasons=[reason], status=status,
                    installed=bool(level), capacity=100000 * level * level, energy=state["energy"],
                    delivering="delivery" in state, faces=state["faces"], redstone=state["redstone"],
                    soul=state.get("soul"), input=state.get("input"), input_mb=state.get("input_mb", 0),
                    output=state.get("output"), output_mb=state.get("output_mb", 0),
                    progress=crafting_progress(state, completed), progress_input=recipe.get("product", ""),
                    completed=completed)


class EngineInventory(NativeInventory):
    single_slots = (0,)


class SoulEngine(LiquidMachine):
    block, screen = ENGINE, ENGINE_SCREEN
    state_store = ProcessState(ENGINE)
    io_config = IOConfig(ENGINE)
    tank_capacity = 2000
    inventory_type = EngineInventory
    quick_slots = (0,)
    particle_height = (0.0, 6.0 / 16)
    effect = "SoulEngineEffect"

    def __init__(self, server, config):
        super(SoulEngine, self).__init__(server)
        self.fuels = config["fuels"]

    def valid_input(self, state, fluid):
        row = self.fuels.get(state.get("soul"))
        return bool(row and fluid == row["fluid"].lstrip("#"))

    def advance(self, state, inventory, level, enabled):
        return generate(state, level, enabled, self.fuels)

    def accepts(self, slot, stack):
        return slot == 0 and bool(capacitor_level(stack))

    def output(self, data, level):
        return GeneratorPort([(data, ENGINE, 100000 * level * level)])

    def energy_port(self, dim, pos, face):
        data = self.data_at(dim, pos)
        if data is not None and can_connect(self.io_config.get_mode(data, face)):
            return self.output(data, capacitor_level(self.inventory(dim, pos).read(0)))

    def item_port(self, dim, pos, face):
        return None


class Vat(LiquidMachine):
    block, screen = VAT, VAT_SCREEN
    state_store = ProcessState(VAT)
    io_config = IOConfig(VAT)
    tank_capacity = 8000
    inventory_type = NativeInventory
    quick_slots = inputs = (0, 1)

    def __init__(self, server, config):
        super(Vat, self).__init__(server)
        self.config = config
        self.products = set(row["output"]["id"] for row in config["fermenting"])

    def load_recipes(self):
        self.ferment = Fermentation(self.config, self.items)

    def energy_port(self, dim, pos, face):
        return None

    def accepts(self, slot, stack):
        return slot in self.inputs and bool(self.ferment.groups(stack))

    def valid_input(self, state, fluid):
        return fluid in self.ferment.inputs

    def advance(self, state, inventory, level, enabled):
        return self.ferment.advance(state, inventory, enabled)

    def plan_delivery(self, inventory, state):
        return self.ferment.delivery(inventory, state)

    def finish_delivery(self, state, journal):
        row = journal["recipe"]
        state["input_mb"] -= row["cost"]
        state["output"] = row["product"]
        state["output_mb"] = state.get("output_mb", 0) + row["amount"]
