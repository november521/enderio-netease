from EnderIOScripts.conduits.bundle import BUNDLE_BLOCK_ID
from EnderIOScripts.conduits.item_config import item_config_change, read_item_config
from EnderIOScripts.conduits.ports import FACES, adjacent, choose_port, is_plate_hit, port_mode


class PortMenu(object):
    def __init__(self, server):
        self.server = server
        self.sessions = {}
        self.serial = 0

    def on_use(self, args):
        block = args["blockName"]
        if args.get("cancel"):
            return
        face = args["face"]
        if face not in range(len(FACES)):
            return
        item = args.get("itemDict") or {}
        holding_item = item.get("newItemName", item.get("itemName", "minecraft:air")) != "minecraft:air"
        if holding_item and block == BUNDLE_BLOCK_ID:
            # The nearest-side shortcut is for empty-hand access to hidden ports.
            return
        player = args["playerId"]
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        point = (args["clickX"], args["clickY"], args["clickZ"])
        if block != BUNDLE_BLOCK_ID:
            if not is_plate_hit(face, point):
                return
            position, face = adjacent(position, face), face ^ 1
            sides = self.server.read_item_sides(dimension, position)
            if sides is None or not port_mode(sides, face):
                return
        else:
            sides = self.server.read_item_sides(dimension, position)
            if sides is None:
                return
            candidates = [side for side in range(len(FACES)) if self.server.item_port(
                dimension, adjacent(position, side), side ^ 1) is not None]
            if not candidates:
                return
            face = choose_port(candidates, face, point)

        if not self.can_edit(player, dimension, position, face):
            return
        if holding_item and self.server.factory.CreatePlayer(player).isSneaking():
            return
        args["cancel"] = True
        self.open(player, dimension, position, face, sides)

    def open(self, player, dimension, position, face, sides):
        previous = self.sessions.get(player)
        if previous is None or previous[1:] != (dimension, position, face):
            self.serial += 1
            self.sessions[player] = (self.serial, dimension, position, face)
        self.send_state(player, sides, open_screen=True)

    def can_edit(self, player, dimension, position, face):
        factory = self.server.factory
        if factory.CreateDimension(player).GetPlayerDimensionId() != dimension:
            return False
        feet = factory.CreatePos(player).GetFootPos()
        if not feet or sum((value - block - 0.5) ** 2 for value, block in zip(feet, position)) > 64:
            return False
        abilities = factory.CreatePlayer(player).GetPlayerAbilities() or {}
        return abilities.get("opencontainers", False) and self.server.item_port(
            dimension, adjacent(position, face), face ^ 1) is not None

    def send_state(self, player, sides, open_screen=False, request_id=None, rejected=False):
        serial, _, _, face = self.sessions[player]
        state = read_item_config(sides.get(FACES[face], {}))
        state.update(session=serial, face=FACES[face], open=open_screen)
        if request_id is not None:
            state["request_id"] = request_id
            if rejected:
                state["rejected"] = True
        self.server.NotifyToClient(player, "ConduitPortState", state)

    def on_action(self, args):
        player = args.get("__id__")
        option = args.get("option")
        if player and option == "open":
            self.open_hit_port(player, args)
            return
        session = self.sessions.get(player)
        if session is None or args.get("session") != session[0]:
            return
        if option == "close":
            self.sessions.pop(player, None)
            return
        _, dimension, position, face = session
        sides = self.server.read_item_sides(dimension, position)
        if sides is None or not self.can_edit(player, dimension, position, face):
            self.close(player)
            return
        request_id = args.get("request_id")
        if type(request_id) is not int or request_id <= 0:
            request_id = None
        value = args.get("value", args.get("enabled"))
        config = read_item_config(sides.get(FACES[face], {}))
        change = item_config_change(config, option, value)
        if change is None:
            if request_id is not None:
                self.send_state(player, sides, request_id=request_id, rejected=True)
            return
        field, updated = change
        if config[field] == updated:
            self.send_state(player, sides, request_id=request_id)
            return
        sides = self.server.set_item_port_field(dimension, position, face, field, updated)
        if sides is None:
            self.close(player)
            return
        for viewer, other in self.sessions.items():
            if other[1:] == session[1:]:
                self.send_state(viewer, sides, request_id=request_id if viewer == player else None)

    def open_hit_port(self, player, args):
        position, face = args.get("position"), args.get("face")
        if (not isinstance(position, list) or len(position) != 3
                or any(type(value) is not int for value in position)
                or type(face) is not int or not 0 <= face < len(FACES)):
            return
        position = tuple(position)
        dimension = self.server.factory.CreateDimension(player).GetPlayerDimensionId()
        if not self.can_edit(player, dimension, position, face):
            return
        sides = self.server.read_item_sides(dimension, position)
        if sides is not None and port_mode(sides, face):
            self.open(player, dimension, position, face, sides)

    def close(self, player):
        session = self.sessions.pop(player, None)
        if session is not None:
            self.server.NotifyToClient(player, "ConduitPortState", {"session": session[0], "closed": True})

    def invalidate(self, dimension, position):
        for player, session in list(self.sessions.items()):
            if session[1:3] == (dimension, position):
                self.close(player)

    def on_leave(self, args):
        self.sessions.pop(args["id"], None)
