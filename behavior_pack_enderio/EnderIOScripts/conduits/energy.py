"""IML energy proxy for Ender IO's three push-through conduit tiers."""
from collections import deque, namedtuple

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.conduits.bundle import BUNDLE_BLOCKS
from EnderIOScripts.conduits.item_config import CHANNELS, EXTRACT_REDSTONE_CONTROL, IO_FIELDS, item_config_change


RATES = (0, 8000, 48000, 192000)
REDSTONE_CHANNEL = "extract_redstone_channel"
DEFAULT_ENERGY_CONFIG = {
    "insert": True,
    "extract": True,
    "priority": 0,
    EXTRACT_REDSTONE_CONTROL: redstone_control.ALWAYS_ACTIVE,
    REDSTONE_CHANNEL: "red",
}


def energy_config(saved):
    return {key: saved.get(key, default) for key, default in DEFAULT_ENERGY_CONFIG.items()}


def energy_config_change(saved, option, value):
    if option in IO_FIELDS or option in (EXTRACT_REDSTONE_CONTROL, "priority_step"):
        return item_config_change(saved, option, value)
    if option == REDSTONE_CHANNEL and value in CHANNELS:
        return option, value
    return None


_Route = namedtuple("_Route", "target face rate")


class EnergyPort(object):
    """A sided conduit has no buffer. Only energy accepted downstream is charged."""
    def __init__(self, network, dimension, position, face):
        self.network = network
        self.dimension = dimension
        self.position = position
        self.face = face

    def can_receive(self):
        side = self.network.source_config(self.dimension, self.position, self.face)
        return side is not None and side["extract"]

    def receive_energy(self, amount, simulate=False):
        return self.network.receive(self.dimension, self.position, self.face, amount, simulate)

    def can_extract(self):
        # EIO exposes an empty capability on an insert-only face so that
        # adjacent energy blocks can discover the connection.
        side = self.network.source_config(self.dimension, self.position, self.face)
        return side is not None and side["insert"] and not side["extract"]

    def extract_energy(self, amount, simulate=False):
        return 0

    def get_energy_stored(self):
        return 0

    def get_max_energy_stored(self):
        return 0


class EnergyNetwork(object):
    def __init__(self, server):
        self.server = server
        self.routes = {}
        self.in_flight = set()

    def register(self):
        for identifier in BUNDLE_BLOCKS:
            self.server.iml.register_block(identifier, self.port)

    def invalidate(self):
        # Placement, removal, configuration and chunk events can split a path
        # at any intermediate segment. Keep no capability objects in the cache.
        self.routes.clear()

    def source_config(self, dimension, position, face):
        if not self.server.conduits.has_loaded_bundle(dimension, position):
            return None
        sides = self.server.conduits.read_energy_sides(dimension, position)
        return energy_config(sides.get(FACES[face], {})) if sides is not None else None

    def port(self, dimension, position, face):
        index = FACES.index(face)
        config = self.source_config(dimension, position, index)
        if config is not None and (config["insert"] or config["extract"]):
            return EnergyPort(self, dimension, tuple(position), index)
        return None

    def build_routes(self, dimension, start, source_face, source_rate):
        network = self.server.conduits
        origin = adjacent(start, source_face)
        # As in BreadthFirstPathingStrategy, choose a shortest route and
        # aggregate its transfer rate by taking the minimum at every hop.
        queue = deque([(start, 1, source_rate)])
        seen = {start}
        chunks = {}
        destinations = []
        while queue:
            position, length, rate = queue.popleft()
            chunks[(position[0] // 16, position[2] // 16)] = position
            endpoints = network.energy_endpoints.get((dimension, position), 0)
            sides = network.read_energy_sides(dimension, position) if endpoints else {}
            if sides is None:
                continue
            for face, name in enumerate(FACES):
                neighbor = adjacent(position, face)
                if endpoints & (1 << face):
                    side = sides.get(name, {})
                    if neighbor != origin and side.get("insert", True):
                        distance = sum(abs(a - b) for a, b in zip(neighbor, origin))
                        order = (-side.get("priority", 0), length, distance)
                        destinations.append((order, _Route(neighbor, face ^ 1, rate)))
                elif neighbor not in seen and network.has_loaded_bundle(dimension, neighbor):
                    seen.add(neighbor)
                    tier = network.energy_tier(dimension, neighbor)
                    if tier:
                        queue.append((neighbor, length + 1, min(rate, RATES[tier])))
        destinations.sort()
        return [route for _, route in destinations], tuple(chunks.values())

    def receive(self, dimension, position, face, amount, simulate):
        source = dimension, position, face
        if amount <= 0 or source in self.in_flight:
            return 0
        side = self.source_config(dimension, position, face)
        if side is None or not side["extract"]:
            return 0
        control = side[EXTRACT_REDSTONE_CONTROL]
        signal = redstone_control.is_signal_sensitive(control) and self.server.conduits.has_channel_signal(dimension, position, side[REDSTONE_CHANNEL])
        if not redstone_control.is_active(control, signal):
            return 0
        rate = RATES[self.server.conduits.energy_tier(dimension, position)]
        cached = self.routes.get(source)
        if cached is None or not all(self.server.chunks.CheckChunkState(dimension, pos) for pos in cached[1]):
            cached = self.build_routes(dimension, position, face, rate)
            self.routes[source] = cached

        # Third-party energy bridges can call straight back into this proxy.
        # A route already forwarding this transaction must not re-enter itself.
        self.in_flight.add(source)
        try:
            remaining = min(amount, rate)
            accepted = 0
            for route in cached[0]:
                if not remaining:
                    break
                storage = self.server.energy_port(dimension, route.target, route.face)
                if storage is not None and storage.can_receive():
                    sent = storage.receive_energy(min(remaining, route.rate), simulate=simulate)
                    accepted += sent
                    remaining -= sent
            return accepted
        finally:
            self.in_flight.remove(source)
