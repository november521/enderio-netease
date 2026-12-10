from EnderIOScripts.machines import MODEL_REQUEST
from EnderIOScripts.machines.io_config import mode_variables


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
        if block and block[0] is not None:
            if block[0] not in self.supported:
                return
            if all(blocks.SetBlockEntityMolangValue(pos, k, v) for k, v in variables.items()):
                return
        if tries > 1:
            self.pending[key] = (variables, tries - 1)

    def tick(self):
        for key in list(self.pending):
            self.apply(key)
