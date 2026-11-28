import mod.server.extraServerApi as serverApi
from collections import defaultdict

from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCK_ID,
    BUNDLE_DATA_KEY,
    new_bundle,
)
from EnderIOScripts.conduits.item_transfer import (
    TRANSFER_INTERVAL_SECONDS, ItemRecovery, collect_endpoints, connected_bundles,
)
from EnderIOScripts.conduits.port_views import INTEREST_EVENT, PortViews, chunk_key, encode_modes
from EnderIOScripts.conduits.ports import (
    CONDUIT, EXTRACT, FACES, STATE_KEYS, VANILLA_PORT_USE_BLOCKS, adjacent, change_side, item_sides, port_mode,
)
from EnderIOScripts.port_menu import PortMenu


ServerSystem = serverApi.GetServerSystemCls()
NON_ENDPOINT_BLOCKS = frozenset((None, "minecraft:air", BUNDLE_BLOCK_ID))

class EnderIOServer(ServerSystem):
    def __init__(self, namespace, system_name):
        ServerSystem.__init__(self, namespace, system_name)
        self.engine_namespace = serverApi.GetEngineNamespace()
        self.engine_system = serverApi.GetEngineSystemName()
        factory = serverApi.GetEngineCompFactory()
        level_id = serverApi.GetLevelId()
        self.factory = factory
        self.level_id = level_id
        self.game = factory.CreateGame(level_id)
        self.block_entities = factory.CreateBlockEntityData(level_id)
        self.blocks = factory.CreateBlockInfo(level_id)
        self.block_states = factory.CreateBlockState(level_id)
        self.chunks = factory.CreateChunkSource(level_id)
        self.pending_connections = set()
        self.loaded_bundles = defaultdict(set)
        self.sources = set()
        self.iml = None
        self.transfer_timer = None
        self.menu = PortMenu(self)
        self.port_views = PortViews(self)
        self.listeners = (
            ("ServerPlaceBlockEntityEvent", self, self.on_bundle_placed),
            ("BlockRemoveServerEvent", self, self.on_bundle_removed),
            ("BlockNeighborChangedServerEvent", self, self.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self, self.on_chunk_loaded),
            ("ChunkAcquireDiscardedServerEvent", self, self.on_chunk_unloaded),
            ("LoadServerAddonScriptsAfter", self, self.on_addons_loaded),
            ("ServerBlockUseEvent", self.menu, self.menu.on_use),
            ("DelServerPlayerEvent", self, self.on_player_left),
        )
        for event, receiver, handler in self.listeners:
            self.ListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.ListenForEvent("enderio", "client", "ConduitPortAction", self.menu, self.menu.on_action)
        self.ListenForEvent("enderio", "client", INTEREST_EVENT, self.port_views, self.port_views.on_interest)

    def on_player_left(self, args):
        self.menu.on_leave(args)
        self.port_views.on_leave(args)

    def on_addons_loaded(self, args):
        if self.iml is not None:
            return
        iml = serverApi.GetSystem("fe", "energy")
        if getattr(iml, "api_version", None) != 1:
            print("[EnderIO] IML API v1 unavailable")
            return
        self.iml = iml
        whitelist = self.factory.CreateBlockUseEventWhiteList(self.level_id)
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")
        self.recovery = ItemRecovery(self.factory.CreateExtraData(self.level_id))
        self.transfer_timer = self.game.AddRepeatedTimer(TRANSFER_INTERVAL_SECONDS, self.transfer_items)
        for (dimension, _, _), positions in self.loaded_bundles.items():
            self.pending_connections.update((dimension, pos) for pos in positions)

    def block_at(self, dimension, position):
        if self.chunks.CheckChunkState(dimension, position):
            return (self.blocks.GetBlockNew(position, dimension) or {}).get("name")
        return None

    def item_port(self, dimension, position, face, block_name=None):
        if self.iml is None:
            return None
        if block_name is None:
            block_name = self.block_at(dimension, position)
        if block_name in NON_ENDPOINT_BLOCKS:
            return None
        return self.iml.get_block_capability(dimension, position, FACES[face], "item")

    def read_item_sides(self, dimension, position):
        if self.block_at(dimension, position) != BUNDLE_BLOCK_ID:
            return None
        data = self.block_entities.GetBlockEntityData(dimension, position)
        return item_sides(data[BUNDLE_DATA_KEY]) if data is not None else None

    def set_port_option(self, dimension, position, face, option, enabled):
        data = self.block_entities.GetBlockEntityData(dimension, position)
        bundle = data[BUNDLE_DATA_KEY]
        updated = change_side(bundle, face, option, enabled)
        data[BUNDLE_DATA_KEY] = updated
        self.refresh_connections(dimension, position)
        return item_sides(updated)

    def transfer_items(self):
        if not self.sources:
            return
        visited = {}
        for dimension, position in sorted(self.sources):
            region = visited.setdefault(dimension, set())
            if position in region:
                continue
            if self.read_item_sides(dimension, position) is None:
                self.sources.discard((dimension, position))
                continue
            bundles = connected_bundles(position, lambda pos: self.read_item_sides(dimension, pos), region)
            endpoints = collect_endpoints(bundles, lambda pos, face: self.item_port(dimension, pos, face))
            self.recovery.run_component(dimension, endpoints)

    def on_bundle_placed(self, args):
        if args["blockName"] == BUNDLE_BLOCK_ID:
            dimension = args["dimension"]
            position = (args["posX"], args["posY"], args["posZ"])
            self.initialize_bundle(dimension, position)
            self.queue_connections(dimension, position)

    def on_bundle_removed(self, args):
        if args["fullName"] == BUNDLE_BLOCK_ID:
            position = (args["x"], args["y"], args["z"])
            dimension = args["dimension"]
            chunk = chunk_key(dimension, position)
            positions = self.loaded_bundles.get(chunk)
            if positions is not None:
                positions.discard(position)
                if not positions:
                    del self.loaded_bundles[chunk]
            self.sources.discard((dimension, position))
            self.port_views.publish(dimension, position, 0)
            self.menu.invalidate(dimension, position)
            self.queue_connections(dimension, position)

    def on_neighbor_changed(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        before, after = args["fromBlockName"], args["toBlockName"]
        # Ignore our own state changes on neighboring conduits.
        if before == after and before in NON_ENDPOINT_BLOCKS:
            return
        position = (args["posX"], args["posY"], args["posZ"])
        self.pending_connections.add((args["dimensionId"], position))

    def on_chunk_loaded(self, args):
        dimension = args["dimension"]
        for block_entity in args.get("blockEntities") or ():
            if block_entity["blockName"] == BUNDLE_BLOCK_ID:
                position = (block_entity["posX"], block_entity["posY"], block_entity["posZ"])
                self.initialize_bundle(dimension, position)
                self.queue_connections(dimension, position)
        x, z = args["chunkPosX"], args["chunkPosZ"]
        for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            for position in self.loaded_bundles.get((dimension, x + dx, z + dz), ()):
                px, _, pz = position
                if (px - dx) // 16 == x and (pz - dz) // 16 == z:
                    self.pending_connections.add((dimension, position))

    def on_chunk_unloaded(self, args):
        dimension = args["dimension"]
        for position in self.loaded_bundles.pop((dimension, args["chunkPosX"], args["chunkPosZ"]), ()):
            self.sources.discard((dimension, position))
            self.port_views.publish(dimension, position, 0)
            self.menu.invalidate(dimension, position)

    def initialize_bundle(self, dimension, position):
        self.loaded_bundles[chunk_key(dimension, position)].add(position)
        data = self.block_entities.GetBlockEntityData(dimension, position)
        if data is not None and data[BUNDLE_DATA_KEY] is None:
            data[BUNDLE_DATA_KEY] = new_bundle()

    def queue_connections(self, dimension, position):
        self.pending_connections.add((dimension, position))
        for face in range(len(FACES)):
            self.pending_connections.add((dimension, adjacent(position, face)))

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
        sides = self.read_item_sides(dimension, position)
        x, y, z = position
        changed = {}
        modes = [0] * len(FACES)
        extracting = False
        for face, state in enumerate(STATE_KEYS):
            neighbor_pos = adjacent(position, face)
            crosses_chunk = (x // 16, z // 16) != (neighbor_pos[0] // 16, neighbor_pos[2] // 16)
            if crosses_chunk and not self.chunks.CheckChunkState(dimension, neighbor_pos):
                continue

            neighbor = self.blocks.GetBlockNew(neighbor_pos, dimension)
            name = (neighbor or {}).get("name")
            connected = CONDUIT if name == BUNDLE_BLOCK_ID else 0
            if (sides is not None and name not in NON_ENDPOINT_BLOCKS
                    and self.item_port(dimension, neighbor_pos, face ^ 1, name) is not None):
                mode = port_mode(sides, face)
                modes[face] = mode
                extracting = extracting or bool(mode & EXTRACT)
            if states is not None and states.get(state, 0) != connected:
                changed[state] = connected

        if extracting:
            self.sources.add((dimension, position))
        else:
            self.sources.discard((dimension, position))
        if changed:
            states.update(changed)
            if not self.block_states.SetBlockStates(position, states, dimension):
                print("[EnderIO] SetBlockStates failed at {} in dimension {}".format(position, dimension))
        self.port_views.publish(dimension, position, encode_modes(modes))

    def Destroy(self):
        if self.transfer_timer is not None:
            self.game.CancelTimer(self.transfer_timer)
            self.transfer_timer = None
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.UnListenForEvent("enderio", "client", "ConduitPortAction", self.menu, self.menu.on_action)
        self.UnListenForEvent("enderio", "client", INTEREST_EVENT, self.port_views, self.port_views.on_interest)
        self.pending_connections.clear()
