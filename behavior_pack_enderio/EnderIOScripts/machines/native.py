import random

import mod.server.extraServerApi as serverApi

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import FACES, OFFSETS
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines import COLLECTION


class NativeMachine(object):
    """Resolve native block inventories and open authenticated machine menus."""
    collection = COLLECTION
    particle_spread = 0.3
    quick_slots = ()
    inventory_type = None

    def __init__(self, server):
        self.server = server
        self.items = None
        self.block_states = None

    def register(self):
        self.items = self.server.factory.CreateItem(self.server.level_id)
        self.block_states = self.server.factory.CreateBlockState(self.server.level_id)
        self.load_recipes()
        self.server.iml.register_block(self.block, self.energy_port)
        if self.inventory_type is not None:
            self.server.iml.register_block_capability(self.block, "item", self.item_port)

    def load_recipes(self):
        """Machines with recipes load them before exposing their ports."""

    def data_at(self, dimension, position):
        # A carried machine has no live ports until the saved state is restored.
        if (dimension, tuple(position)) in self.server.power_placement.retry:
            return None
        if self.server.block_at(dimension, position) == self.block:
            return self.server.block_entities.GetBlockEntityData(dimension, position)
        return None

    def on_use(self, args):
        if args.get("blockName") != self.block or args.get("cancel") or self.items is None:
            return
        player = args["playerId"]
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        player_info = self.server.factory.CreatePlayer(player)
        if player_info.isSneaking() and (args.get("itemDict") or {}).get("count", 0):
            return
        self.server.machine_menus.open(self, player, dimension, position)

    def inventory(self, dimension, position):
        return self.inventory_type(self.items, dimension, position)

    def on_menu_action(self, data, option, value):
        if option == "redstone" and value in redstone_control.MODES:
            state = self.state_store.read(data)
            state["redstone"] = value
            self.state_store.save(data, state)

    def can_insert(self, data, inventory, slot, stack, adding=False):
        if slot in inventory.single_slots and (stack_count(stack) != 1 or inventory.read(slot)):
            return False
        return self.accepts(slot, stack)

    def emit(self, dimension, position, states):
        # One shared sample per second, taken only when a machine needs it.
        if self.server.machine_audience is None:
            factory = self.server.factory
            self.server.machine_audience = [(player, factory.CreateDimension(player).GetPlayerDimensionId(),
                                             factory.CreatePos(player).GetFootPos()) for player in serverApi.GetPlayerList()]
        audience = [player for player, dim, feet in self.server.machine_audience if dim == dimension and feet
                    and sum((value - block - 0.5) ** 2 for value, block in zip(feet, position)) < 256]
        if not audience:
            return
        facing = states.get("minecraft:cardinal_direction", "north")
        x, y, z = position
        dx, _, dz = OFFSETS[FACES.index(facing)]
        along = random.uniform(-self.particle_spread, self.particle_spread)
        point = (x + 0.5 - dx * 0.52 + along * abs(dz),
                 y + random.uniform(*self.particle_height),
                 z + 0.5 - dz * 0.52 + along * abs(dx))
        for player in audience:
            self.server.NotifyToClient(player, self.effect, {"dimension": dimension, "pos": position, "particle": point})
