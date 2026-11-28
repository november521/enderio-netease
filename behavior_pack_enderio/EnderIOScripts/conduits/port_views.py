from collections import defaultdict

from EnderIOScripts.conduits.ports import FACES


APPEARANCE_EVENT = "ConduitPortAppearance"
INTEREST_EVENT = "ConduitPortInterest"
PORT_VARIABLE = "variable.enderio_ports"
REACH = 8


def chunk_key(dimension, position):
    return dimension, position[0] // 16, position[2] // 16


def encode_modes(modes):
    return sum(mode << (face * 2) for face, mode in enumerate(modes))


def face_mode(mask, face):
    return (mask >> (face * 2)) & 3


class PortViews(object):
    def __init__(self, server):
        self.server = server
        self.chunks = defaultdict(dict)
        self.watchers = defaultdict(set)
        self.subscriptions = defaultdict(set)
        self.reported_port = False

    def publish(self, dimension, position, mask):
        chunk = chunk_key(dimension, position)
        current = self.chunks.get(chunk, {}).get(position, 0)
        if mask == current:
            return
        if mask:
            self.chunks[chunk][position] = mask
            if not self.reported_port:
                self.reported_port = True
                print("[EnderIO] item port found: {} {} mask={}".format(chunk, position, mask))
        else:
            del self.chunks[chunk][position]
            if not self.chunks[chunk]:
                del self.chunks[chunk]
        update = {"chunk": list(chunk), "ports": [list(position) + [mask]]}
        for player in self.watchers.get(chunk, ()):
            if self.server.factory.CreateDimension(player).GetPlayerDimensionId() == dimension:
                self.server.NotifyToClient(player, APPEARANCE_EVENT, update)

    def get_mode(self, dimension, position, face):
        if not 0 <= face < len(FACES):
            return 0
        chunk = chunk_key(dimension, position)
        return face_mode(self.chunks.get(chunk, {}).get(position, 0), face)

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
        ports = [list(position) + [mask] for position, mask in self.chunks.get(chunk, {}).items()]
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
