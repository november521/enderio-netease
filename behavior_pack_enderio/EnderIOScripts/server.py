import mod.server.extraServerApi as serverApi
from collections import defaultdict, OrderedDict

from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCK_ID,
    BUNDLE_DATA_KEY,
    new_bundle,
)
from EnderIOScripts.conduits.item_config import CHANNEL_FIELDS, IO_FIELDS, read_item_config
from EnderIOScripts.conduits.item_filter import FILTER_FIELDS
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
from EnderIOScripts.fire_crafting import FireCrafting


ServerSystem = serverApi.GetServerSystemCls()
NON_ENDPOINT_BLOCKS = frozenset((None, "minecraft:air", BUNDLE_BLOCK_ID))
# IML v1 has no event for a machine changing its port availability in place.
PORT_PROBES_PER_CYCLE = 8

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
        self.redstone = factory.CreateRedStone(level_id)
        self.chunks = factory.CreateChunkSource(level_id)
        self.pending_ports = set()
        self.loaded_bundles = defaultdict(set)
        self.installed_filters = {}
        self.port_candidates = OrderedDict()
        self.available_port_faces = {}
        self.sources = set()
        self.rotation = {}
        self.iml = None
        self.recovery = None
        self.transfer_timer = None
        self.menu = PortMenu(self)
        self.port_views = PortViews(self)
        self.fire_crafting = FireCrafting(self)
        self.listeners = (
            ("ItemUseOnAfterServerEvent", self.fire_crafting, self.fire_crafting.on_item_used),
            ("ServerPlaceBlockEntityEvent", self, self.on_bundle_placed),
            ("BlockRemoveServerEvent", self, self.on_bundle_removed),
            ("BlockNeighborChangedServerEvent", self, self.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self, self.on_chunk_loaded),
            ("ChunkAcquireDiscardedServerEvent", self, self.on_chunk_unloaded),
            ("LoadServerAddonScriptsAfter", self, self.on_addons_loaded),
            ("ServerBlockUseEvent", self.menu, self.menu.on_use),
            ("PlayerTryPutCustomContainerItemServerEvent", self.menu, self.menu.on_try_put),
            ("PlayerTryAddCustomContainerItemServerEvent", self.menu, self.menu.on_try_put),
            ("PlayerTryRemoveCustomContainerItemServerEvent", self.menu, self.menu.on_try_remove),
            ("PlayerAddCustomContainerItemServerEvent", self.menu, self.menu.on_slot_changed),
            ("PlayerRemoveCustomContainerItemServerEvent", self.menu, self.menu.on_slot_changed),
            ("AddServerPlayerEvent", self.menu, self.menu.on_join),
            ("PlayerIntendLeaveServerEvent", self.menu, self.menu.on_intend_leave),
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

    def has_loaded_bundle(self, dimension, position):
        return position in self.loaded_bundles.get(chunk_key(dimension, position), ())

    def remember_filters(self, dimension, position, sides):
        location = (dimension, position)
        filters = {(face, field): saved[field] for face, saved in (sides or {}).items()
                   for field in FILTER_FIELDS if saved.get(field)}
        if filters:
            self.installed_filters[location] = filters
        else:
            self.installed_filters.pop(location, None)

    def drop_filters(self, dimension, position, filters):
        x, y, z = position
        for stack in filters:
            self.CreateEngineItemEntity(stack, dimension, (x + 0.5, y + 0.5, z + 0.5))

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
        if field in FILTER_FIELDS:
            self.remember_filters(dimension, position, item_sides(updated))
        location = (dimension, position)
        if field in ("extract", "extract_channel", "round_robin") and location in self.rotation:
            self.rotation[location].pop(face ^ 1, None)
            if not self.rotation[location]:
                del self.rotation[location]
        if field in IO_FIELDS + CHANNEL_FIELDS:
            self.refresh_ports(dimension, position)
        return item_sides(updated)

    def transfer_items(self):
        if self.recovery is None:
            return
        self.recovery.update(self.item_port)
        # Reuse these live endpoints and their settings only within this timer callback.
        probed = self.probe_ports()
        visited = defaultdict(set)
        for dimension, position in sorted(self.sources):
            region = visited[dimension]
            if position in region:
                continue
            bundles = connected_bundles(position, lambda pos: self.read_routing_sides(dimension, pos, probed), region)
            if not bundles:
                self.refresh_ports(dimension, position)
                continue
            sources, targets = collect_endpoints(
                bundles, lambda pos, sides: self.routing_ports(dimension, pos, sides, probed),
                lambda pos: self.has_redstone_signal(dimension, pos))
            transfer_component(self.recovery, self.rotation, dimension, bundles, sources, targets)

    def read_routing_sides(self, dimension, position, probed):
        location = (dimension, position)
        if location in probed:
            return probed[location][0]
        if self.has_loaded_bundle(dimension, position):
            return self.read_item_sides(dimension, position)
        return None

    def probe_ports(self):
        probed = {}
        # Rotate even when a capability is absent. Ordinary blocks and idle machines
        # cannot make the periodic work grow with the loaded world.
        for _ in range(min(PORT_PROBES_PER_CYCLE, len(self.port_candidates))):
            (dimension, position), faces = self.port_candidates.popitem(last=False)
            sides = self.read_item_sides(dimension, position) if faces is not None else None
            if sides is None:
                refreshed = self.refresh_ports(dimension, position)
                if refreshed is not None:
                    probed[dimension, position] = refreshed
                continue
            self.port_candidates[dimension, position] = faces
            ports = self.resolve_ports(dimension, position, sides, faces)
            self.sync_ports(dimension, position, sides, ports)
            probed[dimension, position] = sides, ports
        return probed

    def routing_ports(self, dimension, position, sides, probed):
        location = (dimension, position)
        if location in probed:
            return probed[location][1]
        faces = self.available_port_faces.get(location)
        if not faces:
            return ()
        ports = self.resolve_ports(dimension, position, sides, faces)
        self.sync_ports(dimension, position, sides, ports)
        return ports

    def resolve_ports(self, dimension, position, sides, faces, names=None):
        ports = []
        for face in faces:
            mode = port_mode(sides, face)
            if mode:
                block_name = names[face] if names is not None else None
                port = self.item_port(dimension, adjacent(position, face), face ^ 1, block_name)
                if port is not None:
                    ports.append((face, mode, port))
        return ports

    def sync_ports(self, dimension, position, sides, ports, arms=None):
        location = (dimension, position)
        faces = tuple(face for face, _, _ in ports)
        if arms is None and faces == self.available_port_faces.get(location, ()):
            return
        if faces:
            self.available_port_faces[location] = faces
        else:
            self.available_port_faces.pop(location, None)
        if any(mode & EXTRACT for _, mode, _ in ports):
            self.sources.add(location)
        else:
            self.sources.discard(location)
        self.publish_appearance(dimension, position, sides, ports, arms)

    def forget_ports(self, dimension, position):
        location = (dimension, position)
        self.port_candidates.pop(location, None)
        self.available_port_faces.pop(location, None)
        self.sources.discard(location)
        self.rotation.pop(location, None)
        self.port_views.publish(dimension, position, 0)

    def has_redstone_signal(self, dimension, position):
        return ((self.redstone.GetStrength(position, dimension) or 0) > 0
                or (self.redstone.GetBlockPoweredState(position, dimension) or 0) > 0)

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
            self.forget_ports(dimension, position)
            filters = self.installed_filters.pop((dimension, position), {})
            self.menu.invalidate(dimension, position, filters)
            self.drop_filters(dimension, position, filters.values())
            self.queue_port_refresh(dimension, position)

    def on_neighbor_changed(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        before, after = args["fromBlockName"], args["toBlockName"]
        # Air and unloaded cells never contribute a connection or an item port.
        if before in (None, "minecraft:air") and after in (None, "minecraft:air"):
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
        self.queue_chunk_border_refresh(dimension, args["chunkPosX"], args["chunkPosZ"])

    def queue_chunk_border_refresh(self, dimension, x, z):
        for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            for position in self.loaded_bundles.get((dimension, x + dx, z + dz), ()):
                px, _, pz = position
                if (px - dx) // 16 == x and (pz - dz) // 16 == z:
                    self.pending_ports.add((dimension, position))

    def on_chunk_unloaded(self, args):
        self.fire_crafting.on_chunk_unloaded(args)
        dimension = args["dimension"]
        for position in self.loaded_bundles.pop((dimension, args["chunkPosX"], args["chunkPosZ"]), ()):
            self.installed_filters.pop((dimension, position), None)
            self.forget_ports(dimension, position)
            self.menu.invalidate(dimension, position)
        self.queue_chunk_border_refresh(dimension, args["chunkPosX"], args["chunkPosZ"])

    def initialize_bundle(self, dimension, position):
        self.loaded_bundles[chunk_key(dimension, position)].add(position)
        self.get_or_create_bundle(dimension, position)

    def get_or_create_bundle(self, dimension, position):
        data = self.block_entities.GetBlockEntityData(dimension, position)
        if data is None:
            return None
        bundle = data[BUNDLE_DATA_KEY]
        if bundle is None:
            bundle = new_bundle()
            data[BUNDLE_DATA_KEY] = bundle
        self.remember_filters(dimension, position, item_sides(bundle))
        return bundle

    def queue_port_refresh(self, dimension, position):
        self.pending_ports.add((dimension, position))
        for face in range(len(FACES)):
            self.pending_ports.add((dimension, adjacent(position, face)))

    def Update(self):
        if self.fire_crafting.fires:
            self.fire_crafting.update()
        if not self.pending_ports:
            return
        # Read the world after placement and removal callbacks have completed.
        pending = self.pending_ports
        self.pending_ports = set()
        for dimension, position in pending:
            self.refresh_ports(dimension, position)

    def refresh_ports(self, dimension, position):
        location = (dimension, position)
        if not self.has_loaded_bundle(dimension, position):
            return
        if self.block_at(dimension, position) != BUNDLE_BLOCK_ID:
            self.forget_ports(dimension, position)
            return
        bundle = self.get_or_create_bundle(dimension, position)
        if bundle is None:
            # An SDK load event can arrive before the matching block entity data.
            self.forget_ports(dimension, position)
            self.port_candidates[location] = None
            return
        sides = item_sides(bundle)
        if sides is None:
            self.forget_ports(dimension, position)
            return
        names = {}
        arms = 0
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            name = self.block_at(dimension, neighbor)
            if name == BUNDLE_BLOCK_ID and self.has_loaded_bundle(dimension, neighbor):
                arms |= 1 << face
            elif name not in NON_ENDPOINT_BLOCKS and port_mode(sides, face):
                names[face] = name
        faces = tuple(sorted(names))
        if faces:
            self.port_candidates[location] = faces
        else:
            self.port_candidates.pop(location, None)
        ports = self.resolve_ports(dimension, position, sides, faces, names)
        self.sync_ports(dimension, position, sides, ports, arms=arms)
        return sides, ports

    def publish_appearance(self, dimension, position, sides, ports, arms):
        if arms is None:
            arms = 0
            for face in range(len(FACES)):
                neighbor = adjacent(position, face)
                if self.has_loaded_bundle(dimension, neighbor) and self.block_at(dimension, neighbor) == BUNDLE_BLOCK_ID:
                    arms |= 1 << face
        modes = [0] * len(FACES)
        insert_channels = [None] * len(FACES)
        extract_channels = [None] * len(FACES)
        for face, mode, _ in ports:
            modes[face] = mode
            config = read_item_config(sides.get(FACES[face], {}))
            if mode & INSERT:
                insert_channels[face] = config["insert_channel"]
            if mode & EXTRACT:
                extract_channels[face] = config["extract_channel"]
        self.port_views.publish(dimension, position, encode_modes(modes),
                                encode_channels(insert_channels), encode_channels(extract_channels), arms)

    def Destroy(self):
        for player in list(self.menu.sessions):
            self.menu.clear_session(player)
        if self.transfer_timer is not None:
            self.game.CancelTimer(self.transfer_timer)
            self.transfer_timer = None
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.UnListenForEvent("enderio", "client", "ConduitPortAction", self.menu, self.menu.on_action)
        self.UnListenForEvent("enderio", "client", INTEREST_EVENT, self.port_views, self.port_views.on_interest)
        self.pending_ports.clear()
