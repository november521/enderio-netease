import json

from EnderIOScripts import redstone_control
from EnderIOScripts.alloy import BLOCK, CAPACITOR_SLOT, COLLECTION, EFFECT, INPUT_SLOTS, SCREEN
from EnderIOScripts.alloy.automation import transfer
from EnderIOScripts.alloy.inventory import SmelterInventory, SmelterPort
from EnderIOScripts.alloy.machine import ACTIVE_KEY, CAPACITY, DATA_KEY, ENERGY_KEY, MODES, advance, read_state, snapshot
from EnderIOScripts.alloy.native_recipes import NativeRecipes
from EnderIOScripts.alloy.recipes import can_accept, find_recipe
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.io_config import IOConfig, can_connect
from EnderIOScripts.machines.native import NativeMachine


RETURNS_KEY = "enderio:alloy_returns"


def read_returns(data):
    value = data[RETURNS_KEY]
    if not value:
        return []
    # The old queue stored [slot, stack] pairs directly in the block entity.
    return value if isinstance(value, list) else json.loads(value)


def write_returns(data, pending):
    # Arbitrary native item metadata can itself contain mixed lists or None.
    encoded = json.dumps(pending, separators=(",", ":"))
    data[RETURNS_KEY] = encoded
    return data[RETURNS_KEY] == encoded


def save_state(data, state):
    # ModSDK can reject an assignment without raising an exception.
    data[DATA_KEY] = state
    return data[DATA_KEY] == state


class AlloySmelter(NativeMachine):
    block = BLOCK
    collection = COLLECTION
    screen = SCREEN
    effect = EFFECT
    particle_height = (10.0 / 16, 13.0 / 16)
    io_config = IOConfig(DATA_KEY)

    def register(self):
        factory = self.server.factory
        self.items = factory.CreateItem(self.server.level_id)
        self.block_states = factory.CreateBlockState(self.server.level_id)
        recipe_factory = getattr(factory, "CreateRecipe", None)
        self.native_recipes = NativeRecipes(recipe_factory(self.server.level_id) if recipe_factory else None, self.items)
        self.server.iml.register_block(BLOCK, self.energy_port)
        self.server.iml.register_block_capability(BLOCK, "item", self.item_port)

    def update(self):
        super(AlloySmelter, self).update()
        if self.items is not None and self.clock % 200 == 0:
            self.native_recipes.refresh()

    def inventory(self, dimension, position):
        return SmelterInventory(self.items, dimension, position)

    def find(self, inputs, mode):
        return find_recipe(inputs, mode, self.native_recipes.tags_for, self.native_recipes.furnace)

    def accepts(self, inputs, slot, stack, mode):
        return can_accept(inputs, slot, stack, mode, self.native_recipes.tags_for, self.native_recipes.furnace)

    def energy_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None or not can_connect(self.io_config.get_mode(data, face)):
            return None
        level = capacitor_level(self.inventory(dimension, position).read(CAPACITOR_SLOT))
        cap = CAPACITY * level * level
        return self.server.iml.create_storage(cap, cap, 0, data, key=ENERGY_KEY)

    def item_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None:
            return None
        mode = self.io_config.get_mode(data, face)
        if can_connect(mode):
            return self.port(self.inventory(dimension, position), read_state(data)["mode"], mode)
        return None

    def port(self, inventory, mode, face_mode):
        return SmelterPort(inventory, face_mode, lambda slots, slot, stack: self.accepts(slots, slot, stack, mode))

    def on_put(self, args):
        location = self.container_location(args)
        stack = args.get("itemDict")
        if location is None or not (stack or {}).get("count") or item_name(stack) == "minecraft:air":
            return
        inventory = self.inventory(*location)
        slot = args.get("collectionIndex")
        if slot == CAPACITOR_SLOT:
            valid = capacitor_level(stack) and not inventory.read(slot)
        else:
            data = self.data_at(*location)
            valid = slot in INPUT_SLOTS and data is not None and self.accepts(
                inventory.inputs(), slot, stack, read_state(data)["mode"])
        if not valid:
            args["cancel"] = True

    @staticmethod
    def on_menu_action(data, option, value):
        state = read_state(data)
        if option == "cycle_mode":
            state["mode"] = MODES[(MODES.index(state["mode"]) + 1) % len(MODES)]
            data[DATA_KEY] = state
        elif ((option == "redstone" and value in redstone_control.MODES)
                or (option == "mode" and value in MODES)):
            state[option] = value
            data[DATA_KEY] = state

    def return_at(self, inventory, slot, stack):
        # A short native write must not discard or duplicate debited items.
        pos = tuple(n + 0.5 for n in inventory.position)
        entity = self.server.CreateEngineItemEntity(stack, inventory.dimension, pos)
        if not entity or entity == "-1":
            data = self.data_at(inventory.dimension, inventory.position)
            write_returns(data, read_returns(data) + [[slot, stack]])

    def retry_returns(self, data, inventory):
        pending = read_returns(data)
        if not pending:
            return
        slot, stack = pending[0]
        expected = inventory.insert(slot, stack, simulate=True)
        if expected == stack:
            return
        # Claim only what fits before touching the native slot.
        tail = pending[1:]
        if write_returns(data, ([[slot, expected]] if expected else []) + tail):
            actual = inventory.insert(slot, stack)
            if actual != expected:
                write_returns(data, ([[slot, actual]] if actual else []) + tail)

    def deliver(self, data, state, inventory, inputs):
        changes = inventory.batch_writes(state["task"], inputs)
        if not changes:
            return False
        task = state.pop("task")
        if not save_state(data, state):
            state["task"] = task
            return False
        if inventory.apply_batch(changes, lambda slot, stack: self.return_at(inventory, slot, stack)):
            return True
        state["task"] = task
        save_state(data, state)
        return False

    def on_tick(self, args):
        if self.items is None or args["blockName"] != BLOCK:
            return
        dim = args["dimension"]
        pos = (args["posX"], args["posY"], args["posZ"])
        data = self.data_at(dim, pos)
        if data is None:
            return
        state = read_state(data)
        previous = state.copy()
        inventory = self.inventory(dim, pos)
        self.retry_returns(data, inventory)
        level = capacitor_level(inventory.read(CAPACITOR_SLOT))
        signal = redstone_control.is_signal_sensitive(state["redstone"]) and self.server.has_redstone_signal(dim, pos)
        enabled = redstone_control.is_active(state["redstone"], signal)
        phase = (self.clock + sum(pos)) % 20
        if enabled and not phase:
            transfer(self, dim, pos, state, inventory)
        stored = max(0, data[ENERGY_KEY] or 0)
        energy = min(stored, CAPACITY * level * level)
        inputs = inventory.inputs()
        remaining, reason = advance(state, energy, level, enabled, inputs, self.find)
        if state != previous and not save_state(data, state):
            return
        if energy != remaining:
            balance = stored - (energy - remaining)
            data[ENERGY_KEY] = balance
            if data[ENERGY_KEY] != balance:
                save_state(data, previous)
                return
        if reason == "ready":
            reason = "active" if self.deliver(data, state, inventory, inputs) else "full"
        active = reason == "active"
        if phase % 4 == 0:
            states = self.block_states.GetBlockStates(pos, dim) or {}
            if ACTIVE_KEY in states and states[ACTIVE_KEY] != active:
                states[ACTIVE_KEY] = active
                self.block_states.SetBlockStates(pos, states, dim)
            self.server.machine_menus.sync(self, dim, pos, lambda: dict(snapshot(
                state, remaining, level, reason, states.get("minecraft:cardinal_direction", "north")),
                inputs=[{"newItemName": item_name(s), "newAuxValue": s.get("newAuxValue", s.get("auxValue", 0)),
                         "count": s["count"]} if s else {} for s in inventory.inputs()]))
            if not phase and active:
                self.emit(dim, pos, states)
