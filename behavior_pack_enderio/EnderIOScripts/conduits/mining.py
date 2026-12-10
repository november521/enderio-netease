"""Short-lived touch rays for the native mixed-bundle break event."""
from math import sqrt

from EnderIOScripts.conduits.bundle import BUNDLE_BLOCKS, ENERGY_PARTS, ITEM_PART, energy_part
from EnderIOScripts.conduits.layout import ray_distance
from EnderIOScripts.conduits.port_views import REACH


MINING_EVENT = "ConduitMiningRay"
HINT_TICKS = 60


def local_ray(origin, direction, position):
    """Clip a screen-space ray to the target cell, independent of camera mode."""
    length = sqrt(sum(v * v for v in direction))
    if not length:
        return None
    unit = tuple(v / length for v in direction)
    local = tuple(a - b for a, b in zip(origin, position))
    distance = ray_distance(local, unit, (0, 0, 0), (1, 1, 1), REACH)
    if distance is None:
        return None
    return tuple(max(0.0, min(1.0, p + v * distance)) for p, v in zip(local, unit)), unit


def vector_in(value, low, high):
    return (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(v) in (int, float) and low <= v <= high for v in value))


class MiningHints(object):
    def __init__(self, network):
        self.network = network
        self.entries = {}
        self.clock = 0

    def update(self):
        self.clock += 1
        if self.entries and self.clock % 20 == 0:
            self.entries = {player: hint for player, hint in self.entries.items() if hint[0] >= self.clock}

    def forget(self, player):
        self.entries.pop(player, None)

    def on_hint(self, args):
        player = args.get("__id__")
        position = args.get("position")
        entry, direction = args.get("entry"), args.get("direction")
        block, tier = args.get("block"), args.get("tier")
        if (not player or block not in tuple(BUNDLE_BLOCKS)
                or type(tier) != int or not 1 <= tier <= len(ENERGY_PARTS)
                or not isinstance(position, (list, tuple)) or len(position) != 3
                or not all(type(v) == int for v in position)
                or not vector_in(entry, 0, 1) or not any(min(v, 1 - v) < 1e-5 for v in entry)
                or not vector_in(direction, -1, 1)
                or abs(sum(v * v for v in direction) - 1) > 0.001):
            return
        server = self.network.server
        dimension = server.factory.CreateDimension(player).GetPlayerDimensionId()
        position = tuple(position)
        feet = server.factory.CreatePos(player).GetFootPos()
        if (dimension != args.get("dimension") or not feet
                or sum((p - b - 0.5) ** 2 for p, b in zip(feet, position)) > (REACH + 1) ** 2
                or server.block_at(dimension, position) != block):
            return
        bundle = self.network.read_bundle(dimension, position)
        part = ENERGY_PARTS[tier - 1]
        if bundle and ITEM_PART in bundle["parts"] and energy_part(bundle) == part:
            origin = tuple(p + e for p, e in zip(position, entry))
            self.entries[player] = (self.clock + HINT_TICKS, dimension, position, block, part, origin, tuple(direction))

    def take(self, player, dimension, position, block, bundle):
        hint = self.entries.pop(player, None)
        if (hint and hint[0] >= self.clock and hint[1:5] == (dimension, position, block, energy_part(bundle))
                and ITEM_PART in bundle["parts"]):
            return hint[5:]
        return None
