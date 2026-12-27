from EnderIOScripts.machines import MODEL_STATE
from EnderIOScripts.fluids import CAPACITIES, tank_visual
from EnderIOScripts.power import BANKS


class MachineModelSync(object):
    """Sync face modes and public gauges, never contents of item slots."""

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
        block = self.server.block_at(dimension, pos)
        machine = self.machines.get(block)
        if machine and machine.items is not None:
            data = machine.data_at(dimension, pos)
            if data is not None:
                visual = {}
                if block in CAPACITIES:
                    visual["liquid"] = list(tank_visual(data[block] or {}, CAPACITIES[block]))
                elif block in BANKS:
                    visual["bank"] = machine.visual(dimension, pos, data)
                self.send(player, dimension, pos, machine.io_config.get_modes(data), visual)

    def publish(self, dimension, pos, faces, **visual):
        for player in self.players():
            if self.server.factory.CreateDimension(player).GetPlayerDimensionId() == dimension:
                if visual:
                    feet = self.server.factory.CreatePos(player).GetFootPos()
                    if not feet or max(abs(feet[i] - pos[i]) for i in (0, 2)) > 512:
                        continue
                self.send(player, dimension, pos, faces, visual)

    def send(self, player, dimension, position, faces, visual):
        payload = dict(visual, dimension=dimension, position=position, faces=faces)
        self.server.NotifyToClient(player, MODEL_STATE, payload)
