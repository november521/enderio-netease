from collections import defaultdict, OrderedDict
from copy import deepcopy

from EnderIOScripts.conduits.bundle import (
    BUNDLE_BLOCKS, BUNDLE_DATA_KEY, CONTENT_STATE, CONTENT_PAGE, ENERGY_PARTS, FAMILIES, FLUID_PARTS,
    family_part, fluid_part, redstone_part, energy_part, new_bundle, upgrade_item_defaults,
)
from EnderIOScripts.conduits.bundle_interaction import BundleInteraction
from EnderIOScripts.conduits.fluid import FluidNetwork, fluid_config
from EnderIOScripts.conduits.redstone import RedstoneNetwork, redstone_config
from EnderIOScripts.conduits.energy import EnergyNetwork, energy_config
from EnderIOScripts.conduits.energy_connections import CapabilityConnections
from EnderIOScripts.conduits.item_config import CHANNEL_FIELDS, IO_FIELDS, read_item_config
from EnderIOScripts.conduits.item_filter import FILTER_FIELDS
from EnderIOScripts.conduits.item_routing import collect_endpoints, connected_bundles
from EnderIOScripts.conduits.item_transfer import transfer_component
from EnderIOScripts.conduits.menu import PortMenu
from EnderIOScripts.conduits.port_views import PortViews, chunk_key, encode_channels, encode_modes
from EnderIOScripts.conduits.ports import (
    EXTRACT, FACES, INSERT, NON_ENDPOINT_BLOCKS, adjacent, change_item_side, item_sides, port_mode,
)


# IML v1 has no event for a machine changing its port availability in place.
PORT_PROBES_PER_CYCLE = 8


class ConduitNetwork(object):
    def __init__(self, server):
        self.server = server
        self.energy = EnergyNetwork(server)
        self.parts = BundleInteraction(self)
        self.energy_connections = CapabilityConnections(self, server.energy_port, self.energy.invalidate)
        self.energy_endpoints = self.energy_connections.endpoints
        self.fluid_connections = CapabilityConnections(self, server.fluid_port)
        self.fluid_endpoints = self.fluid_connections.endpoints
        self.fluid = FluidNetwork(self)
        self.redstone = RedstoneNetwork(self)
        self.redstone_endpoints = self.redstone.endpoints
        self.fast_segments = set()
        self.item_tiers = {}
        self.menu = PortMenu(server, self)
        self.views = PortViews(server)
        self.pending_ports = set()
        self.pending_data = set()
        self.changing_content = set()
        self.loaded_bundles = defaultdict(set)
        self.installed_filters = {}
        self.port_candidates = OrderedDict()
        self.available_port_faces = {}
        self.sources = set()
        self.rotation = {}

    def refresh_loaded_ports(self):
        for (dimension, _, _), positions in self.loaded_bundles.items():
            self.pending_ports.update((dimension, pos) for pos in positions)

    def read_bundle(self, dimension, position):
        if self.server.block_at(dimension, position) not in BUNDLE_BLOCKS:
            return None
        data = self.server.block_entities.GetBlockEntityData(dimension, position)
        return data[BUNDLE_DATA_KEY] if data is not None else None

    def read_item_sides(self, dimension, position):
        return item_sides(self.read_bundle(dimension, position))

    def read_energy_sides(self, dimension, position):
        bundle = self.read_bundle(dimension, position)
        part = energy_part(bundle)
        return bundle["parts"][part]["sides"] if part else None

    def energy_tier(self, dimension, position):
        part = energy_part(self.read_bundle(dimension, position))
        return ENERGY_PARTS.index(part) + 1 if part else 0

    def read_part_sides(self, dimension, position, part):
        bundle = self.read_bundle(dimension, position)
        part = family_part(bundle, part) if part in FAMILIES else part
        return bundle["parts"][part]["sides"] if bundle and part in bundle["parts"] else None

    def part_tier(self, dimension, position, part):
        bundle = self.read_bundle(dimension, position)
        family = part if part in FAMILIES else next((k for k in FAMILIES if part in FAMILIES[k]), None)
        current = family_part(bundle, family) if family else None
        return FAMILIES[family].index(current) + 1 if current else 0

    def has_channel_signal(self, dimension, position, channel):
        if redstone_part(self.read_bundle(dimension, position)):
            return self.redstone.has_external_signal(dimension, position) or self.redstone.signal(dimension, position, channel) > 0
        return self.server.has_redstone_signal(dimension, position)

    def set_energy_port_field(self, dimension, position, face, field, value):
        return self.set_part_port_field(dimension, position, face, "energy", field, value)

    def set_part_port_field(self, dimension, position, face, part, field, value):
        bundle = self.read_bundle(dimension, position)
        part = family_part(bundle, part) if part in FAMILIES else part
        if not bundle or part not in bundle["parts"]:
            return None
        if part in FAMILIES["item"]:
            return self.set_item_port_field(dimension, position, face, field, value)
        updated = deepcopy(bundle)
        sides = updated["parts"][part]["sides"]
        sides.setdefault(FACES[face], {})[field] = value
        self.server.block_entities.GetBlockEntityData(dimension, position)[BUNDLE_DATA_KEY] = updated
        if part in ENERGY_PARTS:
            self.energy.invalidate()
        self.refresh_ports(dimension, position)
        return sides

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

    def drop_items(self, dimension, position, stacks):
        x, y, z = position
        for stack in stacks:
            self.server.CreateEngineItemEntity(stack, dimension, (x + 0.5, y + 0.5, z + 0.5))

    def set_item_port_field(self, dimension, position, face, field, value):
        data = self.server.block_entities.GetBlockEntityData(dimension, position)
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

    def transfer_items(self, recovery, fast_only=False):
        # Reuse these live endpoints and their settings only within this timer callback.
        if fast_only and not self.fast_segments:
            return
        if not fast_only:
            self.energy_connections.probe(PORT_PROBES_PER_CYCLE)
            self.fluid_connections.probe(PORT_PROBES_PER_CYCLE)
        probed = {} if fast_only else self.probe_ports()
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
                lambda pos: self.server.has_redstone_signal(dimension, pos),
                lambda pos, color: self.has_channel_signal(dimension, pos, color))
            transfer_component(recovery, self.rotation, dimension, bundles, sources, targets,
                               tier_at=lambda pos: self.item_tiers.get((dimension, pos), 0), fast_only=fast_only)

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
                port = self.server.item_port(dimension, adjacent(position, face), face ^ 1, block_name)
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
        self.energy_connections.forget(location)
        self.fluid_connections.forget(location)
        self.redstone.forget(location)
        self.fast_segments.discard(location)
        self.item_tiers.pop(location, None)
        self.pending_data.discard(location)
        self.views.publish(dimension, position, 0)

    def on_bundle_placed(self, args):
        if args["blockName"] in BUNDLE_BLOCKS:
            dimension = args["dimension"]
            position = (args["posX"], args["posY"], args["posZ"])
            self.initialize_bundle(dimension, position)
            self.queue_port_refresh(dimension, position)

    def on_block_removed(self, args):
        position = (args["x"], args["y"], args["z"])
        dimension = args["dimension"]
        if args["fullName"] in BUNDLE_BLOCKS and (dimension, position) not in self.changing_content:
            self.energy.invalidate()
            chunk = chunk_key(dimension, position)
            positions = self.loaded_bundles.get(chunk)
            if positions is not None:
                positions.discard(position)
                if not positions:
                    del self.loaded_bundles[chunk]
            self.forget_ports(dimension, position)
            filters = self.installed_filters.pop((dimension, position), {})
            self.menu.invalidate(dimension, position, filters)
            self.drop_items(dimension, position, filters.values())
            self.queue_port_refresh(dimension, position)

    def on_neighbor_changed(self, args):
        if args["blockName"] not in BUNDLE_BLOCKS:
            return
        before, after = args["fromBlockName"], args["toBlockName"]
        # Air and unloaded cells never contribute a connection or an item port.
        if before in (None, "minecraft:air") and after in (None, "minecraft:air"):
            return
        position = (args["posX"], args["posY"], args["posZ"])
        self.energy.invalidate()
        self.pending_ports.add((args["dimensionId"], position))

    def on_chunk_loaded(self, args):
        dimension = args["dimension"]
        for block_entity in args.get("blockEntities") or ():
            if block_entity["blockName"] in BUNDLE_BLOCKS:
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
        self.energy.invalidate()
        dimension = args["dimension"]
        for position in self.loaded_bundles.pop((dimension, args["chunkPosX"], args["chunkPosZ"]), ()):
            self.installed_filters.pop((dimension, position), None)
            self.forget_ports(dimension, position)
            self.menu.invalidate(dimension, position)
        self.queue_chunk_border_refresh(dimension, args["chunkPosX"], args["chunkPosZ"])

    def initialize_bundle(self, dimension, position):
        self.loaded_bundles[chunk_key(dimension, position)].add(position)
        self.energy.invalidate()
        self.get_or_create_bundle(dimension, position)

    def get_or_create_bundle(self, dimension, position):
        data = self.server.block_entities.GetBlockEntityData(dimension, position)
        if data is None:
            return None
        bundle = data[BUNDLE_DATA_KEY]
        if bundle is None:
            block = self.server.block_at(dimension, position)
            if block not in BUNDLE_BLOCKS:
                return None
            state_api = self.server.factory.CreateBlockState(self.server.level_id)
            states = state_api.GetBlockStates(position, dimension) or {}
            bundle = new_bundle(block, states.get(CONTENT_STATE, 0) + 16 * states.get(CONTENT_PAGE, 0))
            data[BUNDLE_DATA_KEY] = bundle
        else:
            upgraded = upgrade_item_defaults(bundle)
            if upgraded is not bundle:
                bundle = upgraded
                data[BUNDLE_DATA_KEY] = bundle
        location = dimension, position
        item = family_part(bundle, "item")
        if item:
            self.item_tiers[location] = FAMILIES["item"].index(item) + 1
        else:
            self.item_tiers.pop(location, None)
        if item == "enderio:ender_item":
            self.fast_segments.add(location)
        else:
            self.fast_segments.discard(location)
        self.remember_filters(dimension, position, item_sides(bundle))
        return bundle

    def queue_port_refresh(self, dimension, position):
        self.pending_ports.add((dimension, position))
        for face in range(len(FACES)):
            self.pending_ports.add((dimension, adjacent(position, face)))

    def update(self):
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
        if self.server.block_at(dimension, position) not in BUNDLE_BLOCKS:
            self.forget_ports(dimension, position)
            return
        bundle = self.get_or_create_bundle(dimension, position)
        if bundle is None:
            # An SDK load event can arrive before the matching block entity data.
            self.forget_ports(dimension, position)
            self.port_candidates[location] = None
            self.pending_data.add(location)
            return
        if location in self.pending_data:
            self.pending_data.discard(location)
            self.energy.invalidate()
            self.queue_port_refresh(dimension, position)
        sides = item_sides(bundle)
        neighbors = [self.server.block_at(dimension, adjacent(position, face)) for face in range(len(FACES))]
        if energy_part(bundle):
            self.energy_connections.refresh(location, neighbors)
        else:
            self.energy_connections.forget(location)
        if fluid_part(bundle):
            self.fluid_connections.refresh(location, neighbors)
        else:
            self.fluid_connections.forget(location)
        self.redstone.refresh(location, bundle, neighbors)
        faces = tuple(face for face, name in enumerate(neighbors) if sides is not None
                      and name not in NON_ENDPOINT_BLOCKS and port_mode(sides, face))
        if faces:
            self.port_candidates[location] = faces
        else:
            self.port_candidates.pop(location, None)
        ports = self.resolve_ports(dimension, position, sides, faces, neighbors)
        self.sync_ports(dimension, position, sides, ports, arms=self.arm_masks(dimension, position, bundle))
        return sides, ports

    def arm_masks(self, dimension, position, bundle):
        families = [name for name in FAMILIES if family_part(bundle, name)]
        masks = dict((family, 0) for family in FAMILIES)
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            if self.has_loaded_bundle(dimension, neighbor):
                other = self.read_bundle(dimension, neighbor)
                for family in families:
                    if family_part(other, family):
                        masks[family] |= 1 << face
        return masks

    def publish_appearance(self, dimension, position, sides, ports, arms):
        bundle = self.read_bundle(dimension, position)
        part = energy_part(bundle)
        arms = arms if arms is not None else self.arm_masks(dimension, position, bundle)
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
        energy_modes = [0] * len(FACES)
        if part:
            physical = self.energy_endpoints.get((dimension, position), 0)
            energy_sides = bundle["parts"][part]["sides"]
            for face, name in enumerate(FACES):
                if physical & (1 << face):
                    saved = energy_config(energy_sides.get(name, {}))
                    energy_modes[face] = (INSERT if saved["insert"] else 0) | (EXTRACT if saved["extract"] else 0)
        extra = ()
        if fluid_part(bundle) or redstone_part(bundle):
            details = []
            colors = []
            for family, endpoints, config in (("fluid", self.fluid_endpoints, fluid_config),
                                              ("redstone", self.redstone_endpoints, redstone_config)):
                insert_tints, extract_tints = [None] * 6, [None] * 6
                current = family_part(bundle, family)
                port_mask = tier = 0
                if current:
                    tier = FAMILIES[family].index(current) + 1
                    mask = endpoints.get((dimension, position), 0)
                    for face, name in enumerate(FACES):
                        if mask & (1 << face):
                            saved = config(bundle["parts"][current]["sides"].get(name, {}))
                            insert_tints[face] = saved.get("insert_channel", "green")
                            extract_tints[face] = saved.get("extract_channel", "green")
                            mode = int(bool(saved["insert"])) | (int(bool(saved["extract"])) << 1)
                            port_mask |= mode << (2 * face)
                details.extend((port_mask, arms[family], tier))
                colors.extend((encode_channels(insert_tints), encode_channels(extract_tints)))
            extra = tuple(details) + (int(self.redstone.active(dimension, position)) if details[5] else 0,) + tuple(colors)
        self.views.publish(dimension, position, encode_modes(modes), encode_channels(insert_channels),
                           encode_channels(extract_channels), arms["item"], encode_modes(energy_modes), arms["energy"],
                           ENERGY_PARTS.index(part) + 1 if part else 0, sides is not None, *extra)

    def close(self):
        for player in list(self.menu.sessions):
            self.menu.clear_session(player)
        self.pending_ports.clear()
