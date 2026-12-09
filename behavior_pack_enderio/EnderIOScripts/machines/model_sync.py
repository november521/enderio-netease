from EnderIOScripts.machines import MODEL_REQUEST, MODEL_STATE
from EnderIOScripts.machines.io_config import mode_variables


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
                faces = (data[machine.io_config.state_key] or {}).get("faces", {})
                self.send(player, dimension, pos, faces)

    def publish(self, dimension, pos, faces):
        for player in self.players():
            if self.server.factory.CreateDimension(player).GetPlayerDimensionId() == dimension:
                self.send(player, dimension, pos, faces)

    def send(self, player, dimension, position, faces):
        self.server.NotifyToClient(player, MODEL_STATE, {"dimension": dimension, "position": position, "faces": faces})


class MachineModelDisplay(object):
    def __init__(self, client, api, supported_blocks):
        self.client = client
        self.api = api
        self.supported = supported_blocks
        self.pending = {}

    def on_load(self, args):
        if args["blockName"] in self.supported:
            pos = (args["posX"], args["posY"], args["posZ"])
            self.pending.pop((args["dimensionId"], pos), None)
            self.client.NotifyToServer(MODEL_REQUEST, {"dimension": args["dimensionId"], "position": pos})

    def on_state(self, args):
        key = (args["dimension"], tuple(args["position"]))
        self.pending[key] = (mode_variables(args["faces"]), 5)
        self.apply(key)

    def apply(self, key):
        variables, tries = self.pending.pop(key)
        dimension, pos = key
        factory = self.api.GetEngineCompFactory()
        level = self.api.GetLevelId()
        if factory.CreateGame(level).GetCurrentDimension() != dimension:
            return
        blocks = factory.CreateBlockInfo(level)
        block = blocks.GetBlock(pos)
        if block and block[0] in self.supported:
            if not all(blocks.SetBlockEntityMolangValue(pos, k, v) for k, v in variables.items()) and tries > 1:
                self.pending[key] = (variables, tries - 1)

    def tick(self):
        for key in list(self.pending):
            self.apply(key)
