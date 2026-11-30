import mod.server.extraServerApi as serverApi
from collections import defaultdict

from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCK_ID,
    BUNDLE_DATA_KEY,
    new_bundle,
)
from EnderIOScripts.conduits.item_config import CHANNEL_FIELDS, IO_FIELDS, read_item_config
from EnderIOScripts.conduits.item_routing import collect_endpoints, connected_bundles
from EnderIOScripts.conduits.item_transfer import (
    TRANSFER_INTERVAL_SECONDS, ItemRecovery, transfer_component,
)
from EnderIOScripts.conduits.port_views import INTEREST_EVENT, PortViews, chunk_key, encode_channels, encode_modes
from EnderIOScripts.conduits.ports import (
    EXTRACT, FACES, INSERT, VANILLA_PORT_USE_BLOCKS,
    adjacent, change_item_side, item_sides, port_mode,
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
        self.chunks = factory.CreateChunkSource(level_id)
        self.pending_ports = set()
        self.loaded_bundles = defaultdict(set)
        self.sources = set()
        self.rotation = {}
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
            self.pending_ports.update((dimension, pos) for pos in positions)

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

    def set_item_port_field(self, dimension, position, face, field, value):
        data = self.block_entities.GetBlockEntityData(dimension, position)
        bundle = data[BUNDLE_DATA_KEY] if data is not None else None
        sides = item_sides(bundle)
        if sides is None:
            return None
        if sides.get(FACES[face], {}).get(field) == value:
            return sides
        updated = change_item_side(bundle, face, field, value)
        data[BUNDLE_DATA_KEY] = updated
        location = (dimension, position)
        if field in ("extract", "extract_channel", "round_robin") and location in self.rotation:
            self.rotation[location].pop(face ^ 1, None)
            if not self.rotation[location]:
                del self.rotation[location]
        if field in IO_FIELDS + CHANNEL_FIELDS:
            self.refresh_ports(dimension, position)
        return item_sides(updated)

    def transfer_items(self):
        if not self.sources:
            return
        visited = {}
        for dimension, position in sorted(self.sources):
            region = visited.setdefault(dimension, set())
            if position in region:
                continue
            bundles = connected_bundles(position, lambda pos: self.read_item_sides(dimension, pos), region)
            if not bundles:
                self.sources.discard((dimension, position))
                self.rotation.pop((dimension, position), None)
                continue
            sources, targets = collect_endpoints(bundles, lambda pos, face: self.item_port(dimension, pos, face))
            transfer_component(self.recovery, self.rotation, dimension, bundles, sources, targets)

    def on_bundle_placed(self, args):
        if args["blockName"] == BUNDLE_BLOCK_ID:
            dimension = args["dimension"]
            position = (args["posX"], args["posY"], args["posZ"])
            self.initialize_bundle(dimension, position)
            self.queue_port_refresh(dimension, position)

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
            self.rotation.pop((dimension, position), None)
            self.port_views.publish(dimension, position, 0)
            self.menu.invalidate(dimension, position)
            self.queue_port_refresh(dimension, position)

    def on_neighbor_changed(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        before, after = args["fromBlockName"], args["toBlockName"]
        # The native model updates pipe arms. Only neighboring item ports affect these views.
        if before in NON_ENDPOINT_BLOCKS and after in NON_ENDPOINT_BLOCKS:
            return
        position = (args["posX"], args["posY"], args["posZ"])
        self.pending_ports.add((args["dimensionId"], position))

    def on_chunk_loaded(self, args):
        dimension = args["dimension"]
        for block_entity in args.get("blockEntities") or ():
            if block_entity["blockName"] == BUNDLE_BLOCK_ID:
                position = (block_entity["posX"], block_entity["posY"], block_entity["posZ"])
                self.initialize_bundle(dimension, position)
                self.queue_port_refresh(dimension, position)
        x, z = args["chunkPosX"], args["chunkPosZ"]
        for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            for position in self.loaded_bundles.get((dimension, x + dx, z + dz), ()):
                px, _, pz = position
                if (px - dx) // 16 == x and (pz - dz) // 16 == z:
                    self.pending_ports.add((dimension, position))

    def on_chunk_unloaded(self, args):
        dimension = args["dimension"]
        for position in self.loaded_bundles.pop((dimension, args["chunkPosX"], args["chunkPosZ"]), ()):
            self.sources.discard((dimension, position))
            self.rotation.pop((dimension, position), None)
            self.port_views.publish(dimension, position, 0)
            self.menu.invalidate(dimension, position)

    def initialize_bundle(self, dimension, position):
        self.loaded_bundles[chunk_key(dimension, position)].add(position)
        data = self.block_entities.GetBlockEntityData(dimension, position)
        if data is not None and data[BUNDLE_DATA_KEY] is None:
            data[BUNDLE_DATA_KEY] = new_bundle()

    def queue_port_refresh(self, dimension, position):
        self.pending_ports.add((dimension, position))
        for face in range(len(FACES)):
            self.pending_ports.add((dimension, adjacent(position, face)))

    def Update(self):
        if not self.pending_ports:
            return
        # Read the world after placement and removal callbacks have completed.
        pending = self.pending_ports
        self.pending_ports = set()
        for dimension, position in pending:
            self.refresh_ports(dimension, position)

    def refresh_ports(self, dimension, position):
        sides = self.read_item_sides(dimension, position)
        if sides is None:
            self.sources.discard((dimension, position))
            self.port_views.publish(dimension, position, 0)
            return
        x, y, z = position
        modes = [0] * len(FACES)
        insert_channels = [None] * len(FACES)
        extract_channels = [None] * len(FACES)
        extracting = False
        for face, side in enumerate(FACES):
            mode = port_mode(sides, face)
            if not mode:
                continue
            neighbor_pos = adjacent(position, face)
            crosses_chunk = (x // 16, z // 16) != (neighbor_pos[0] // 16, neighbor_pos[2] // 16)
            if crosses_chunk and not self.chunks.CheckChunkState(dimension, neighbor_pos):
                continue

            neighbor = self.blocks.GetBlockNew(neighbor_pos, dimension)
            name = (neighbor or {}).get("name")
            if name in NON_ENDPOINT_BLOCKS or self.item_port(dimension, neighbor_pos, face ^ 1, name) is None:
                continue
            modes[face] = mode
            config = read_item_config(sides.get(side, {}))
            if mode & INSERT:
                insert_channels[face] = config["insert_channel"]
            if mode & EXTRACT:
                extract_channels[face] = config["extract_channel"]
                extracting = True

        if extracting:
            self.sources.add((dimension, position))
        else:
            self.sources.discard((dimension, position))
        self.port_views.publish(dimension, position, encode_modes(modes),
                                encode_channels(insert_channels), encode_channels(extract_channels))

    def Destroy(self):
        if self.transfer_timer is not None:
            self.game.CancelTimer(self.transfer_timer)
            self.transfer_timer = None
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.UnListenForEvent("enderio", "client", "ConduitPortAction", self.menu, self.menu.on_action)
        self.UnListenForEvent("enderio", "client", INTEREST_EVENT, self.port_views, self.port_views.on_interest)
        self.pending_ports.clear()
