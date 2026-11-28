from math import floor, sqrt

import mod.client.extraClientApi as clientApi

from EnderIOScripts.conduits.bundle import BUNDLE_BLOCK_ID
from EnderIOScripts.conduits.picking import pick_port
from EnderIOScripts.conduits.port_views import INTEREST_EVENT, PORT_VARIABLE, REACH, chunk_key


class PortDisplay(object):
    def __init__(self, client, factory, level):
        self.client = client
        self.factory = factory
        self.camera = factory.CreateCamera(level)
        self.blocks = factory.CreateBlockInfo(level)
        self.game = factory.CreateGame(level)
        self.chunks = {}
        self.interest = set()
        self.rendered = set()
        self.pending = {}
        self.retry_ticks = 0
        self.world_ready = False
        self.reported = set()

    def on_world_ready(self, args):
        self.world_ready = True

    def on_model_loaded(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        position = (args["posX"], args["posY"], args["posZ"])
        dimension = args["dimensionId"]
        chunk = chunk_key(dimension, position)
        if chunk not in self.chunks:
            self.chunks[chunk] = {}
            self.interest.add(chunk)
        self.rendered.discard((chunk, position))
        mask = self.chunks[chunk].get(position, 0)
        if mask:
            self.apply(chunk, position, mask)

    def on_chunk_unloaded(self, args):
        key = (args["dimension"], args["chunkPosX"], args["chunkPosZ"])
        cells = self.chunks.pop(key, None)
        if cells is not None:
            subscribed = key not in self.interest
            self.interest.discard(key)
            for position in cells:
                self.rendered.discard((key, position))
            for entry in list(self.pending):
                if entry[0] == key:
                    del self.pending[entry]
            if subscribed:
                self.client.NotifyToServer(INTEREST_EVENT, {"chunk": list(key), "leave": True})

    def on_appearance(self, args):
        chunk = tuple(args["chunk"])
        cells = self.chunks.get(chunk)
        if cells is None:
            return
        received = {tuple(row[:3]): row[3] for row in args["ports"]}
        if args.get("snapshot"):
            for old in set(cells) - set(received):
                received[old] = 0
        for position, mask in received.items():
            if mask:
                cells[position] = mask
            else:
                cells.pop(position, None)
            self.apply(chunk, position, mask)

    def apply(self, chunk, position, mask, retries=5):
        entry = (chunk, position)
        if not mask:
            self.rendered.discard(entry)
        if chunk[0] == self.game.GetCurrentDimension() and self.blocks.SetBlockEntityMolangValue(
                position, PORT_VARIABLE, float(mask)):
            self.pending.pop(entry, None)
            if mask:
                self.rendered.add(entry)
                self.report("Molang set", chunk, position, mask)
        elif retries:
            self.pending[entry] = (mask, retries)
        else:
            self.pending.pop(entry, None)
            if mask:
                self.report("render setup failed", chunk, position, mask)

    def report(self, stage, chunk, position, mask):
        if stage not in self.reported:
            self.reported.add(stage)
            print("[EnderIO] port {}: {} {} mask={}".format(stage, chunk, position, mask))

    def on_tick(self):
        if self.interest and self.world_ready:
            dimension = self.game.GetCurrentDimension()
            chunks = [key for key in self.interest if key[0] == dimension]
            for chunk in chunks:
                self.interest.remove(chunk)
                self.client.NotifyToServer(INTEREST_EVENT, {"chunk": list(chunk)})
        if self.pending:
            self.retry_ticks = (self.retry_ticks + 1) % 5
            if not self.retry_ticks:
                dimension = self.game.GetCurrentDimension()
                for (chunk, position), (mask, retries) in list(self.pending.items()):
                    if chunk[0] == dimension:
                        self.apply(chunk, position, mask, retries - 1)

    def on_right_click(self, args):
        if args.get("cancel") or not self.client.ready or self.client.panel is not None:
            return
        player = clientApi.GetLocalPlayerId()
        held = self.factory.CreateItem(player).GetCarriedItem() or {}
        if held.get("newItemName", held.get("itemName", "minecraft:air")) != "minecraft:air":
            return
        origin, forward = self.camera.GetPosition(), self.camera.GetForward()
        if origin is None or forward is None:
            return
        length = sqrt(sum(value * value for value in forward))
        if not length:
            return
        direction = tuple(value / length for value in forward)
        hit = self.camera.PickFacing() or {}
        limit = REACH
        if hit.get("type") in ("Block", "Entity"):
            # The camera ray also respects nearer vanilla blocks.
            point = [hit.get("hitPos" + axis) for axis in "XYZ"]
            if all(value is not None for value in point):
                limit = min(limit, sqrt(sum((a - b) ** 2 for a, b in zip(origin, point))))
        dimension = self.game.GetCurrentDimension()
        x0, z0 = int(floor(origin[0] - limit)) // 16, int(floor(origin[2] - limit)) // 16
        x1, z1 = int(floor(origin[0] + limit)) // 16, int(floor(origin[2] + limit)) // 16
        cells = (entry for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)
                 for entry in self.chunks.get((dimension, x, z), {}).items()
                 if ((dimension, x, z), entry[0]) in self.rendered)
        picked = pick_port(origin, direction, cells, limit)
        if picked is not None:
            position, face = picked
            args["cancel"] = True
            self.client.NotifyToServer("ConduitPortAction", {"option": "open", "position": list(position), "face": face})
