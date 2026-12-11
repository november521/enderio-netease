from collections import defaultdict

from EnderIOScripts.conduits.layout import EXTRA_FIELDS
from EnderIOScripts.conduits.item_config import CHANNELS
from EnderIOScripts.conduits.ports import FACES


APPEARANCE_EVENT = "ConduitPortAppearance"
INTEREST_EVENT = "ConduitPortInterest"
# The order is also the wire format used by chunk appearance rows.
PORT_RENDER_FIELDS = ("ports", "insert_colors", "extract_colors", "arms") + EXTRA_FIELDS
PORT_RENDER_VARIABLES = tuple("variable.enderio_" + name for name in PORT_RENDER_FIELDS)
PORT_VARIABLE, INSERT_COLOR_VARIABLE, EXTRACT_COLOR_VARIABLE, ARMS_VARIABLE = PORT_RENDER_VARIABLES[:4]
PORT_ACTOR_QUERIES = tuple(name.replace("variable.", "query.mod.") for name in PORT_RENDER_VARIABLES)
PORT_ACTOR_ID = "enderio:conduit_port_visual"
EMPTY_APPEARANCE = (0, 0, 0, 0)
CHANNEL_IDS = {channel: index for index, channel in enumerate(CHANNELS)}
REACH = 8


def chunk_key(dimension, position):
    return dimension, position[0] // 16, position[2] // 16


def encode_modes(modes):
    return sum(mode << (face * 2) for face, mode in enumerate(modes))


def encode_channels(channels):
    # Six 4-bit values fit exactly in a single Molang float.
    return sum(CHANNEL_IDS[channel] << (face * 4) for face, channel in enumerate(channels) if channel is not None)


def appearance_row(position, appearance):
    if len(appearance) > 4 or appearance[3]:
        return list(position) + list(appearance)
    return list(position) + list(appearance[:3] if any(appearance[1:3]) else appearance[:1])


def face_mode(mask, face):
    return (mask >> (face * 2)) & 3


class PortViews(object):
    def __init__(self, server):
        self.server = server
        self.chunks = defaultdict(dict)
        self.watchers = defaultdict(set)
        self.subscriptions = defaultdict(set)
        self.reported_port = False

    def publish(self, dimension, position, mask, insert_colors=0, extract_colors=0, arms=0,
                energy_ports=0, energy_arms=0, tier=0, has_item=0, *extra):
        chunk = chunk_key(dimension, position)
        appearance = (mask, insert_colors, extract_colors, arms)
        if tier or extra:
            appearance += (energy_ports, energy_arms, tier, int(bool(has_item))) + extra
        current = self.chunks.get(chunk, {}).get(position, EMPTY_APPEARANCE)
        if appearance == current:
            return
        if mask or arms or tier or extra:
            self.chunks[chunk][position] = appearance
            if mask and not self.reported_port:
                self.reported_port = True
                print("[EnderIO] item port found: {} {} mask={}".format(chunk, position, mask))
        else:
            del self.chunks[chunk][position]
            if not self.chunks[chunk]:
                del self.chunks[chunk]
        update = {"chunk": list(chunk), "ports": [appearance_row(position, appearance)]}
        for player in self.watchers.get(chunk, ()):
            if self.server.factory.CreateDimension(player).GetPlayerDimensionId() == dimension:
                self.server.NotifyToClient(player, APPEARANCE_EVENT, update)

    def get_mode(self, dimension, position, face):
        if not 0 <= face < len(FACES):
            return 0
        chunk = chunk_key(dimension, position)
        appearance = self.chunks.get(chunk, {}).get(position, EMPTY_APPEARANCE)
        return face_mode(appearance[0], face)

    def on_interest(self, args):
        player = args.get("__id__")
        value = args.get("chunk")
        if not player or not isinstance(value, list) or len(value) != 3 or any(type(x) is not int for x in value):
            return
        chunk = tuple(value)
        if args.get("leave"):
            self.unsubscribe(player, chunk)
            return
        dimension, x, z = chunk
        factory = self.server.factory
        if factory.CreateDimension(player).GetPlayerDimensionId() != dimension:
            return
        feet = factory.CreatePos(player).GetFootPos()
        if feet is None:
            return
        player_x, player_z = feet[0] // 16, feet[2] // 16
        if max(abs(player_x - x), abs(player_z - z)) > 16:
            return
        for old in list(self.subscriptions.get(player, ())):
            dim, old_x, old_z = old
            if dim != dimension or max(abs(player_x - old_x), abs(player_z - old_z)) > 16:
                self.unsubscribe(player, old)
        self.subscriptions[player].add(chunk)
        self.watchers[chunk].add(player)
        ports = [appearance_row(position, appearance) for position, appearance in self.chunks.get(chunk, {}).items()]
        self.server.NotifyToClient(player, APPEARANCE_EVENT, {"chunk": list(chunk), "ports": ports, "snapshot": True})

    def unsubscribe(self, player, chunk):
        subscriptions = self.subscriptions.get(player)
        if subscriptions is None or chunk not in subscriptions:
            return
        subscriptions.remove(chunk)
        if not subscriptions:
            del self.subscriptions[player]
        watchers = self.watchers[chunk]
        watchers.remove(player)
        if not watchers:
            del self.watchers[chunk]

    def on_leave(self, args):
        player = args["id"]
        for chunk in list(self.subscriptions.get(player, ())):
            self.unsubscribe(player, chunk)
