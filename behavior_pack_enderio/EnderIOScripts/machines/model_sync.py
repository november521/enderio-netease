from EnderIOScripts.machines import MODEL_STATE


class MachineModelSync(object):
    """Send only the six public face modes on a client chunk load or a successful edit."""

    def __init__(self, server, machines, players):
        self.server = server
        self.machines = machines
        self.players = players

    def on_request(self, args):
        player = args.get("__id__")
        pos = args.get("position")
        if not player or not isinstance(pos, (list, tuple)) or len(pos) != 3 or any(type(v) is not int for v in pos):
            return
        dimension = self.server.factory.CreateDimension(player).GetPlayerDimensionId()
        if dimension != args.get("dimension"):
            return
        pos = tuple(pos)
        feet = self.server.factory.CreatePos(player).GetFootPos()
        if not feet or max(abs(feet[i] - pos[i]) for i in (0, 2)) > 512:
            return
        machine = self.machines.get(self.server.block_at(dimension, pos))
        if machine:
            data = machine.data_at(dimension, pos)
            if data is not None:
                self.send(player, dimension, pos, machine.io_config.get_modes(data))

    def publish(self, dimension, pos, faces):
        for player in self.players():
            if self.server.factory.CreateDimension(player).GetPlayerDimensionId() == dimension:
                self.send(player, dimension, pos, faces)

    def send(self, player, dimension, position, faces):
        self.server.NotifyToClient(player, MODEL_STATE, {"dimension": dimension, "position": position, "faces": faces})
