import random

import mod.server.extraServerApi as serverApi

from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts import redstone_control
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.io_config import IOConfig, can_connect, can_input, can_pull, mode_at
from EnderIOScripts.stirling import BLOCK, CAPACITOR_SLOT, COLLECTION, EFFECT, FUEL_SLOT, SCREEN
from EnderIOScripts.stirling.inventory import FuelPort, Inventory, accepts
from EnderIOScripts.stirling.machine import (
    ACTIVE_KEY, CAPACITY, DATA_KEY, EFFICIENCY, ENERGY_KEY, GENERATION,
    distribute_energy, has_capacitor, read_state, tick,
)


class StirlingGenerator(object):
    screen = SCREEN
    io_config = IOConfig(DATA_KEY)

    def __init__(self, server):
        self.server = server
        self.items = None
        self.block_states = None
        self.clock = 0
        self.audience = []

    def register(self):
        self.items = self.server.factory.CreateItem(self.server.level_id)
        self.block_states = self.server.factory.CreateBlockState(self.server.level_id)
        self.server.iml.register_block(BLOCK, self.energy_port)
        self.server.iml.register_block_capability(BLOCK, "item", self.fuel_port)

    def data_at(self, dimension, position):
        if self.server.block_at(dimension, position) == BLOCK:
            return self.server.block_entities.GetBlockEntityData(dimension, position)
        return None

    def inventory(self, dimension, position):
        return Inventory(self.items, dimension, position)

    @staticmethod
    def stored(data):
        return min(CAPACITY, max(0, data[ENERGY_KEY] or 0))

    def output(self, data, installed):
        capacity = CAPACITY if installed else 0
        return self.server.iml.create_storage(capacity, 0, capacity, data, key=ENERGY_KEY)

    def energy_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None or not can_connect(self.io_config.get_mode(data, face)):
            return None
        installed = has_capacitor(self.inventory(dimension, position).read(CAPACITOR_SLOT))
        return self.output(data, installed)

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
        installed = has_capacitor(inventory.read(CAPACITOR_SLOT))
        enabled = redstone_control.is_active(
            state["redstone"], self.server.has_redstone_signal(dimension, position)
            if redstone_control.is_signal_sensitive(state["redstone"]) else False)
        fuel = inventory.read(FUEL_SLOT)
        energy = self.stored(data)
        produced = tick(state, energy, installed, enabled, fuel,
                        lambda: inventory.consume_fuel(fuel))
        if state != before:
            data[DATA_KEY] = state
        if produced != energy:
            data[ENERGY_KEY] = produced

        phase = (self.clock + position[0] + position[1] + position[2]) % 20
        if enabled and not phase:
            self.pull_fuel(dimension, position, state["faces"], inventory)
        if installed and produced:
            self.push_energy(dimension, position, state["faces"], data)

        active = enabled and state["burn_time"] > 0
        if phase % 4 == 0 or active != (enabled and before.get("burn_time", 0) > 0):
            states = self.block_states.GetBlockStates(position, dimension) or {}
            if ACTIVE_KEY in states and states[ACTIVE_KEY] != active:
                states[ACTIVE_KEY] = active
                self.block_states.SetBlockStates(position, states, dimension)
        if phase % 4 == 0:
            self.server.machine_menus.sync(self, dimension, position, lambda: self.menu_state(
                state, inventory, data, installed, enabled, states))
        if not phase and active:
            self.emit(dimension, position, states)

    def update(self):
        self.clock += 1
        if self.clock % 20 == 0 and self.items is not None:
            factory = self.server.factory
            self.audience = [(player, factory.CreateDimension(player).GetPlayerDimensionId(),
                              factory.CreatePos(player).GetFootPos()) for player in serverApi.GetPlayerList()]

    def emit(self, dimension, position, states):
        audience = [player for player, dim, feet in self.audience if dim == dimension and feet
                    and sum((value - block - 0.5) ** 2 for value, block in zip(feet, position)) < 256]
        if not audience:
            return
        facing = states.get("minecraft:cardinal_direction", "north")
        x, y, z = position
        dx, _, dz = OFFSETS[FACES.index(facing)]
        along = random.uniform(-0.3, 0.3)
        point = (x + 0.5 - dx * 0.52 + along * abs(dz),
                 y + random.random() * 6 / 16,
                 z + 0.5 - dz * 0.52 + along * abs(dx))
        for player in audience:
            self.server.NotifyToClient(player, EFFECT, {"dimension": dimension, "pos": position, "particle": point})

    def push_energy(self, dimension, position, faces, data):
        receivers = []
        for face, name in enumerate(FACES):
            if not can_connect(mode_at(faces, name)):
                continue
            target = adjacent(position, face)
            if self.server.block_at(dimension, target) in (None, BLOCK, "minecraft:air"):
                continue
            output = self.server.iml.get_block_energy(dimension, target, FACES[face ^ 1])
            if output is not None and output.can_receive() and output.receive_energy(CAPACITY, simulate=True):
                receivers.append(output)
        if receivers:
            distribute_energy(self.output(data, True), receivers)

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

    def on_use(self, args):
        if args.get("blockName") != BLOCK or args.get("cancel") or self.items is None:
            return
        player = args["playerId"]
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        player_info = self.server.factory.CreatePlayer(player)
        if player_info.isSneaking() and (args.get("itemDict") or {}).get("count", 0):
            return
        self.server.machine_menus.open(self, player, dimension, position)

    def on_put(self, args):
        location = self.container_location(args)
        if location is None:
            return
        slot = args.get("collectionIndex")
        offered = args.get("itemDict")
        if (not accepts(slot, offered)
                or (slot == CAPACITOR_SLOT and has_capacitor(offered) and self.inventory(*location).read(slot))):
            args["cancel"] = True

    def container_location(self, args):
        if self.items is None or args.get("collectionType") != COLLECTION:
            return None
        player = args.get("playerId")
        position = (args.get("x"), args.get("y"), args.get("z"))
        if player is None or None in position:
            return None
        dimension = self.server.factory.CreateDimension(player).GetPlayerDimensionId()
        if self.server.block_at(dimension, position) == BLOCK:
            return dimension, position
        return None

    @staticmethod
    def on_menu_action(data, option, value):
        if option == "redstone" and value in redstone_control.MODES:
            state = read_state(data)
            state["redstone"] = value
            data[DATA_KEY] = state

    def menu_state(self, state, inventory, data, installed, enabled, states):
        stored = self.stored(data) if installed else 0
        active = enabled and state["burn_time"] > 0
        conditions = [("disabled", "redstone", not enabled), ("error", "capacitor", not installed),
                      ("error", "full", stored == CAPACITY),
                      ("idle", "empty", not active and not inventory.read(FUEL_SLOT)),
                      ("active", "active", active), ("idle", "idle", True)]
        statuses = [(status, reason) for status, reason, applies in conditions if applies]
        return dict(state, installed=installed, energy=stored, active=active,
                    capacity=CAPACITY if installed else 0, status=statuses[0][0],
                    reasons=[reason for _, reason in statuses[:-1]] or ["idle"],
                    facing=states.get("minecraft:cardinal_direction", "north"),
                    generation=GENERATION if installed else 0,
                    efficiency=EFFICIENCY if installed else 0)
