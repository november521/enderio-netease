from collections import deque, namedtuple

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.conduits.bundle import FLUID_PARTS, fluid_part
from EnderIOScripts.conduits.fluid_returns import FluidReturns
from EnderIOScripts.conduits.item_config import (
    CHANNEL_FIELDS, EXTRACT_REDSTONE_CONTROL, IO_FIELDS, REDSTONE_CHANNEL, can_extract, item_config_change,
)


FLUID_TICKS = 5
FLUID_INTERVAL_SECONDS = FLUID_TICKS / 20.0
RATES = dict(zip(FLUID_PARTS, (200, 1000, 8000)))
DEFAULT_FLUID_CONFIG = {
    "insert": False, "extract": True, "insert_channel": "green", "extract_channel": "green",
    "priority": 0, EXTRACT_REDSTONE_CONTROL: redstone_control.NEVER_ACTIVE, REDSTONE_CHANNEL: "red",
}


def fluid_config(saved):
    return {key: saved.get(key, default) for key, default in DEFAULT_FLUID_CONFIG.items()}


def fluid_config_change(saved, option, value):
    if option in IO_FIELDS + CHANNEL_FIELDS + (EXTRACT_REDSTONE_CONTROL, REDSTONE_CHANNEL, "priority_step"):
        return item_config_change(saved, option, value)
    return None


Endpoint = namedtuple("Endpoint", "position face config")


class FluidNetwork(object):
    def __init__(self, network):
        self.network = network
        self.server = network.server
        self.returns = None

    def tick(self):
        if self.returns is None:
            self.returns = FluidReturns(self.server.factory.CreateExtraData(self.server.level_id))
        self.returns.retry(self.server.fluid_port, self.server.iml)
        segments = {}
        sources = []
        targets = {}
        for dimension, position in sorted(self.network.fluid_endpoints):
            segment = self.segment(segments, dimension, position)
            if segment is None:
                continue
            rate, sides = segment
            mask = self.network.fluid_endpoints[dimension, position]
            for face, name in enumerate(FACES):
                if not mask & (1 << face):
                    continue
                config = fluid_config(sides.get(name, {}))
                endpoint = Endpoint(adjacent(position, face), face ^ 1, config)
                if config["insert"]:
                    targets.setdefault((dimension, config["insert_channel"]), {}).setdefault(
                        position, []).append(endpoint)
                if can_extract(config, lambda: self.network.has_channel_signal(
                        dimension, position, config[REDSTONE_CHANNEL])):
                    sources.append((dimension, position, rate, endpoint))

        for dimension, position, rate, origin in sources:
            endpoints = targets.get((dimension, origin.config["extract_channel"]))
            if not endpoints or self.returns.blocks(dimension, origin.position, origin.face):
                continue
            source = self.server.fluid_port(dimension, origin.position, origin.face)
            if source is not None and any(source.get_fluid_in_tank(i).amount for i in range(source.get_tanks())):
                routes = self.routes(segments, dimension, position, rate, origin, endpoints)
                self.transfer(dimension, origin, source, routes, rate * FLUID_TICKS)

    def segment(self, cache, dimension, position):
        key = dimension, position
        if key not in cache:
            bundle = self.network.read_bundle(dimension, position) if self.network.has_loaded_bundle(
                dimension, position) else None
            part = fluid_part(bundle)
            cache[key] = (RATES[part], bundle["parts"][part]["sides"]) if part else None
        return cache[key]

    def routes(self, segments, dimension, position, rate, origin, endpoints):
        queue = deque([(position, 1, rate)])
        seen = {position}
        destinations = []
        while queue:
            position, length, rate = queue.popleft()
            for target in endpoints.get(position, ()):
                if target.position != origin.position:
                    distance = sum(abs(a - b) for a, b in zip(target.position, origin.position))
                    order = (-target.config["priority"], length, distance, target.position, target.face)
                    destinations.append((order, target, rate))
            for face in range(len(FACES)):
                neighbor = adjacent(position, face)
                if neighbor in seen:
                    continue
                seen.add(neighbor)
                segment = self.segment(segments, dimension, neighbor)
                if segment:
                    queue.append((neighbor, length + 1, min(rate, segment[0])))
        return sorted(destinations, key=lambda entry: entry[0])

    def transfer(self, dimension, origin, source, routes, budget):
        # FluidConduitTicker iterates tanks first. All tanks drawing on the
        # same path share one allowance for the entire transfer cycle.
        remaining = [rate for _, _, rate in routes]
        for index in range(source.get_tanks()):
            stack = source.get_fluid_in_tank(index)
            if not stack.amount:
                continue
            available = min(stack.amount, budget)
            for path, (_, endpoint, _) in enumerate(routes):
                if not remaining[path]:
                    continue
                target = self.server.fluid_port(dimension, endpoint.position, endpoint.face)
                if target is None:
                    continue
                request = stack.copy_with_amount(min(available, remaining[path]))
                result = self.server.iml.try_fluid_transfer(source, target, request)
                if result.remainder.amount:
                    self.returns.stash(dimension, origin, endpoint, result.remainder)
                    return
                budget -= result.moved.amount
                remaining[path] -= result.moved.amount
                available -= result.moved.amount
                if not budget:
                    return
                if not available:
                    break
