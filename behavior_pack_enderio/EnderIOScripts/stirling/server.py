from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts import redstone_control
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.io_config import IOConfig, can_connect, can_input, can_pull, mode_at
from EnderIOScripts.machines.native import NativeMachine
from EnderIOScripts.stirling import BLOCK, CAPACITOR_SLOT, COLLECTION, EFFECT, FUEL_SLOT, SCREEN
from EnderIOScripts.stirling.inventory import FuelPort, Inventory, accepts
from EnderIOScripts.stirling.machine import (
    ACTIVE_KEY, DATA_KEY, ENERGY_KEY, distribute_energy, energy_capacity, fuel_efficiency,
    generation_rate, read_state, tick,
)


class OutputBalance(object):
    """IML debits the visible (capacity-limited) charge. Keep any excess from a downgrade."""

    def __init__(self, data, capacity):
        self.data = data
        self.capacity = capacity

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        excess = max(0, (self.data[key] or 0) - self.capacity)
        self.data[key] = excess + value


class StirlingGenerator(NativeMachine):
    block = BLOCK
    collection = COLLECTION
    screen = SCREEN
    effect = EFFECT
    particle_height = (0.0, 6.0 / 16)
    io_config = IOConfig(DATA_KEY)

    def register(self):
        self.items = self.server.factory.CreateItem(self.server.level_id)
        self.block_states = self.server.factory.CreateBlockState(self.server.level_id)
        self.server.iml.register_block(BLOCK, self.energy_port)
        self.server.iml.register_block_capability(BLOCK, "item", self.fuel_port)

    def inventory(self, dimension, position):
        return Inventory(self.items, dimension, position)

    @staticmethod
    def stored(data):
        return max(0, data[ENERGY_KEY] or 0)

    def output(self, data, level):
        capacity = energy_capacity(level)
        return self.server.iml.create_storage(capacity, 0, capacity, OutputBalance(data, capacity), key=ENERGY_KEY)

    def energy_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None or not can_connect(self.io_config.get_mode(data, face)):
            return None
        level = capacitor_level(self.inventory(dimension, position).read(CAPACITOR_SLOT))
        return self.output(data, level)

    def fuel_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None or not can_input(self.io_config.get_mode(data, face)):
            return None
        return FuelPort(self.inventory(dimension, position))

    def on_tick(self, args):
        if args["blockName"] != BLOCK or self.items is None:
            return
        dimension = args["dimension"]
        position = (args["posX"], args["posY"], args["posZ"])
        data = self.data_at(dimension, position)
        if data is None:
            return

        state = read_state(data)
        before = dict(state)
        inventory = self.inventory(dimension, position)
        level = capacitor_level(inventory.read(CAPACITOR_SLOT))
        enabled = redstone_control.is_active(
            state["redstone"], self.server.has_redstone_signal(dimension, position)
            if redstone_control.is_signal_sensitive(state["redstone"]) else False)
        fuel = inventory.read(FUEL_SLOT)
        energy = self.stored(data)
        produced = tick(state, energy, level, enabled, fuel,
                        lambda: inventory.consume_fuel(fuel))
        if state != before:
            data[DATA_KEY] = state
        if produced != energy:
            data[ENERGY_KEY] = produced

        phase = (self.clock + position[0] + position[1] + position[2]) % 20
        if enabled and not phase:
            self.pull_fuel(dimension, position, state["faces"], inventory)
        if level and produced:
            self.push_energy(dimension, position, state["faces"], self.output(data, level))

        can_work = enabled and bool(level)
        active = can_work and state["burn_time"] > 0
        if phase % 4 == 0 or active != (can_work and before.get("burn_time", 0) > 0):
            states = self.block_states.GetBlockStates(position, dimension) or {}
            if ACTIVE_KEY in states and states[ACTIVE_KEY] != active:
                states[ACTIVE_KEY] = active
                self.block_states.SetBlockStates(position, states, dimension)
        if phase % 4 == 0:
            self.server.machine_menus.sync(self, dimension, position, lambda: self.menu_state(
                state, inventory, data, level, enabled, active, states))
        if not phase and active:
            self.emit(dimension, position, states)

    def push_energy(self, dimension, position, faces, storage):
        available = storage.get_energy_stored()
        receivers = []
        for face, name in enumerate(FACES):
            if not can_connect(mode_at(faces, name)):
                continue
            target = adjacent(position, face)
            if self.server.block_at(dimension, target) in (None, BLOCK, "minecraft:air"):
                continue
            output = self.server.iml.get_block_energy(dimension, target, FACES[face ^ 1])
            if output is not None and output.can_receive() and output.receive_energy(available, simulate=True):
                receivers.append(output)
        if receivers:
            distribute_energy(storage, receivers)

    def pull_fuel(self, dimension, position, faces, inventory):
        target = FuelPort(inventory)
        for face, name in enumerate(FACES):
            if not can_pull(mode_at(faces, name)):
                continue
            source_position = adjacent(position, face)
            location = dimension, source_position
            recovery = self.server.recovery
            if recovery is None or not recovery.can_transfer(location):
                continue
            source = self.server.item_port(dimension, source_position, face ^ 1)
            if source is None:
                continue
            for slot in source.get_slots():
                offered = source.extract(slot, 64, simulate=True)
                if not offered:
                    continue
                accepted = offered["count"] - stack_count(target.insert(FUEL_SLOT, offered, simulate=True))
                if accepted <= 0:
                    continue
                extracted = source.extract(slot, accepted)
                if not extracted:
                    continue
                rejected = target.insert(FUEL_SLOT, extracted)
                if rejected:
                    rejected = source.insert(slot, rejected)
                    if rejected:
                        recovery.stash(location, source, face ^ 1, slot, rejected)
                    break

    def on_put(self, args):
        location = self.container_location(args)
        if location is None:
            return
        slot = args.get("collectionIndex")
        occupied = slot == CAPACITOR_SLOT and self.inventory(*location).read(slot) is not None
        if not accepts(slot, args.get("itemDict"), occupied):
            args["cancel"] = True

    @staticmethod
    def on_menu_action(data, option, value):
        if option == "redstone" and value in redstone_control.MODES:
            state = read_state(data)
            state["redstone"] = value
            data[DATA_KEY] = state

    def menu_state(self, state, inventory, data, level, enabled, active, states):
        installed = bool(level)
        capacity = energy_capacity(level)
        stored = min(self.stored(data), capacity)
        conditions = [("disabled", "redstone", not enabled), ("error", "capacitor", not installed),
                      ("error", "full", installed and stored == capacity),
                      ("idle", "empty", not active and not inventory.read(FUEL_SLOT)),
                      ("active", "active", active), ("idle", "idle", True)]
        statuses = [(status, reason) for status, reason, applies in conditions if applies]
        return dict(state, installed=installed, energy=stored, active=active,
                    capacity=capacity, status=statuses[0][0],
                    reasons=[reason for _, reason in statuses[:-1]] or ["idle"],
                    facing=states.get("minecraft:cardinal_direction", "north"),
                    generation=generation_rate(level),
                    efficiency=fuel_efficiency(level) if installed else 0)
