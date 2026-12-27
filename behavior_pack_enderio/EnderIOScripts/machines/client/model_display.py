from EnderIOScripts.machines import MODEL_REQUEST
from EnderIOScripts.machines.io_config import mode_variables
from EnderIOScripts.power import BANKS
from EnderIOScripts.power.bank_display import BankBoards, bank_variables


class MachineModelDisplay(object):
    def __init__(self, client, api, supported_blocks):
        self.client = client
        self.api = api
        self.supported = supported_blocks
        self.pending = {}
        self.boards = BankBoards(api)

    def clear(self, chunk=None):
        for key in set(self.pending).union(self.boards.visible):
            dim, (x, _, z) = key
            if chunk is None or chunk == (dim, x // 16, z // 16):
                self.pending.pop(key, None)
                self.boards.update(key, {})

    def on_load(self, args):
        if args["blockName"] in self.supported:
            pos = (args["posX"], args["posY"], args["posZ"])
            self.pending.pop((args["dimensionId"], pos), None)
            self.boards.update((args["dimensionId"], pos), {})
            self.client.NotifyToServer(MODEL_REQUEST, {"dimension": args["dimensionId"], "position": pos})

    def on_state(self, args):
        key = (args["dimension"], tuple(args["position"]))
        variables, _, panels = self.pending.get(key, ({}, 0, None))
        variables.update(mode_variables(args["faces"]))
        if "liquid" in args:
            texture, level = args["liquid"]
            variables["variable.eio_fluid"] = float(texture)
            variables["variable.eio_fill"] = float(level)
        if "bank" in args:
            panels = args["bank"]
            variables.update(bank_variables(panels))
        self.pending[key] = (variables, 5, panels)
        self.apply(key)

    def apply(self, key):
        variables, tries, panels = self.pending.pop(key)
        dimension, pos = key
        factory = self.api.GetEngineCompFactory()
        level = self.api.GetLevelId()
        if factory.CreateGame(level).GetCurrentDimension() != dimension:
            return
        blocks = factory.CreateBlockInfo(level)
        block = blocks.GetBlock(pos)
        if block and block[0] is not None:
            if block[0] not in self.supported or (panels is not None and block[0] not in BANKS):
                self.boards.update(key, {})
                return
            if all(blocks.SetBlockEntityMolangValue(pos, k, v) for k, v in variables.items()):
                if panels is not None:
                    self.boards.update(key, panels)
                return
        if tries > 1:
            self.pending[key] = (variables, tries - 1, panels)

    def tick(self):
        self.boards.tick()
        for key in list(self.pending):
            self.apply(key)
