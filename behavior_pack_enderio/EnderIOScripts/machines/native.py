import random

import mod.server.extraServerApi as serverApi

from EnderIOScripts.block_faces import FACES, OFFSETS


class NativeMachine(object):
    """Resolve native block inventories and open authenticated machine menus."""
    particle_spread = 0.3
    quick_slots = ()

    def can_insert(self, data, inventory, slot, stack):
        return self.accepts(slot, stack)

    def __init__(self, server):
        self.server = server
        self.items = None
        self.block_states = None
        self.clock = 0
        self.audience = []

    def data_at(self, dimension, position):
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

    def container_location(self, args):
        if self.items is None or args.get("collectionType") != self.collection:
            return None
        player = args.get("playerId")
        position = (args.get("x"), args.get("y"), args.get("z"))
        if player is None or None in position:
            return None
        dimension = self.server.factory.CreateDimension(player).GetPlayerDimensionId()
        if self.server.block_at(dimension, position) == self.block:
            return dimension, position
        return None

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
        along = random.uniform(-self.particle_spread, self.particle_spread)
        point = (x + 0.5 - dx * 0.52 + along * abs(dz),
                 y + random.uniform(*self.particle_height),
                 z + 0.5 - dz * 0.52 + along * abs(dx))
        for player in audience:
            self.server.NotifyToClient(player, self.effect, {"dimension": dimension, "pos": position, "particle": point})
