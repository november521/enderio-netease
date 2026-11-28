import mod.server.extraServerApi as serverApi

from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCK_ID,
    BUNDLE_DATA_KEY,
    new_bundle,
)


ServerSystem = serverApi.GetServerSystemCls()

CONNECTION_OFFSETS = (
    ("enderio:connected_down", (0, -1, 0)),
    ("enderio:connected_up", (0, 1, 0)),
    ("enderio:connected_north", (0, 0, -1)),
    ("enderio:connected_south", (0, 0, 1)),
    ("enderio:connected_west", (-1, 0, 0)),
    ("enderio:connected_east", (1, 0, 0)),
)


class EnderIOServer(ServerSystem):
    def __init__(self, namespace, system_name):
        ServerSystem.__init__(self, namespace, system_name)
        self.engine_namespace = serverApi.GetEngineNamespace()
        self.engine_system = serverApi.GetEngineSystemName()
        factory = serverApi.GetEngineCompFactory()
        level_id = serverApi.GetLevelId()
        self.block_entities = factory.CreateBlockEntityData(level_id)
        self.blocks = factory.CreateBlockInfo(level_id)
        self.block_states = factory.CreateBlockState(level_id)
        self.chunks = factory.CreateChunkSource(level_id)
        self.pending_connections = set()
        self.listeners = (
            ("ServerPlaceBlockEntityEvent", self.on_bundle_placed),
            ("BlockRemoveServerEvent", self.on_bundle_removed),
            ("BlockNeighborChangedServerEvent", self.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self.on_chunk_loaded),
        )
        for event, handler in self.listeners:
            self.ListenForEvent(self.engine_namespace, self.engine_system, event, self, handler)

    def on_bundle_placed(self, args):
        if args["blockName"] == BUNDLE_BLOCK_ID:
            dimension = args["dimension"]
            position = (args["posX"], args["posY"], args["posZ"])
            self.initialize_bundle(dimension, position)
            self.queue_connections(dimension, position)

    def on_bundle_removed(self, args):
        if args["fullName"] == BUNDLE_BLOCK_ID:
            self.queue_connections(args["dimension"], (args["x"], args["y"], args["z"]))

    def on_neighbor_changed(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        # Ignore notifications caused by changing a conduit's state in place.
        was_bundle = args["fromBlockName"] == BUNDLE_BLOCK_ID
        is_bundle = args["toBlockName"] == BUNDLE_BLOCK_ID
        if was_bundle != is_bundle:
            position = (args["posX"], args["posY"], args["posZ"])
            self.pending_connections.add((args["dimensionId"], position))

    def on_chunk_loaded(self, args):
        dimension = args["dimension"]
        for block_entity in args["blockEntities"]:
            if block_entity["blockName"] == BUNDLE_BLOCK_ID:
                position = (block_entity["posX"], block_entity["posY"], block_entity["posZ"])
                self.initialize_bundle(dimension, position)
                self.queue_connections(dimension, position)

    def initialize_bundle(self, dimension, position):
        data = self.block_entities.GetBlockEntityData(dimension, position)
        if data is not None and data[BUNDLE_DATA_KEY] is None:
            data[BUNDLE_DATA_KEY] = new_bundle()

    def queue_connections(self, dimension, position):
        self.pending_connections.add((dimension, position))
        x, y, z = position
        for _, (dx, dy, dz) in CONNECTION_OFFSETS:
            self.pending_connections.add((dimension, (x + dx, y + dy, z + dz)))

    def Update(self):
        if not self.pending_connections:
            return
        # Read the world after placement and removal callbacks have completed.
        pending = self.pending_connections
        self.pending_connections = set()
        for dimension, position in pending:
            self.refresh_connections(dimension, position)

    def refresh_connections(self, dimension, position):
        block = self.blocks.GetBlockNew(position, dimension)
        if not block or block["name"] != BUNDLE_BLOCK_ID:
            return
        states = self.block_states.GetBlockStates(position, dimension)
        if states is None:
            return

        x, y, z = position
        changed = {}
        for state, (dx, dy, dz) in CONNECTION_OFFSETS:
            neighbor_pos = (x + dx, y + dy, z + dz)
            crosses_chunk = (x // 16, z // 16) != (neighbor_pos[0] // 16, neighbor_pos[2] // 16)
            if crosses_chunk and not self.chunks.CheckChunkState(dimension, neighbor_pos):
                continue

            neighbor = self.blocks.GetBlockNew(neighbor_pos, dimension)
            connected = int(bool(neighbor and neighbor["name"] == BUNDLE_BLOCK_ID))
            if states.get(state, 0) != connected:
                changed[state] = connected

        if changed:
            states.update(changed)
            if not self.block_states.SetBlockStates(position, states, dimension):
                print("[EnderIO] SetBlockStates failed at {} in dimension {}".format(position, dimension))

    def Destroy(self):
        for event, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, self, handler)
        self.pending_connections.clear()
