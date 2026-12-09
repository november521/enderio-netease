from math import floor, sqrt

import mod.client.extraClientApi as clientApi

from EnderIOScripts.conduits.bundle import BUNDLE_BLOCK_ID
from EnderIOScripts.conduits.client.actors import PortActors
from EnderIOScripts.conduits.picking import pick_port
from EnderIOScripts.conduits.port_views import (
    ARMS_VARIABLE, EMPTY_APPEARANCE, EXTRACT_COLOR_VARIABLE, INSERT_COLOR_VARIABLE, INTEREST_EVENT, PORT_VARIABLE,
    PORT_ACTOR_ID, PORT_RENDER_VARIABLES, REACH, chunk_key,
)


class PortDisplay(object):
    def __init__(self, client, factory, level):
        self.client = client
        self.factory = factory
        self.camera = factory.CreateCamera(level)
        self.blocks = factory.CreateBlockInfo(level)
        self.game = factory.CreateGame(level)
        self.actors = PortActors(client, factory, level)
        self.chunks = {}
        self.interest = set()
        self.rendered = set()
        self.pending = {}
        self.fallback = set()
        self.retry_ticks = 0
        self.world_ready = False
        self.reported = set()

    def on_world_ready(self, args):
        self.actors.start()
        self.world_ready = True

    def preview_entity(self, identifier, position):
        if identifier != BUNDLE_BLOCK_ID:
            return None
        chunk = chunk_key(self.game.GetCurrentDimension(), position)
        appearance = self.chunks.get(chunk, {}).get(position, EMPTY_APPEARANCE)
        variables = dict(zip(PORT_RENDER_VARIABLES, map(float, appearance)))
        variables["variable.enderio_preview"] = 1.0
        return {"entity_identifier": PORT_ACTOR_ID, "molang_dict": variables}

    def on_model_loaded(self, args):
        if args["blockName"] != BUNDLE_BLOCK_ID:
            return
        position = (args["posX"], args["posY"], args["posZ"])
        dimension = args["dimensionId"]
        chunk = chunk_key(dimension, position)
        if chunk not in self.chunks:
            self.chunks[chunk] = {}
            self.interest.add(chunk)
        appearance = self.chunks[chunk].get(position)
        if appearance is not None and ((chunk, position) not in self.rendered or (chunk, position) in self.fallback):
            self.apply(chunk, position, appearance)

    def on_chunk_unloaded(self, args):
        self.drop_chunk((args["dimension"], args["chunkPosX"], args["chunkPosZ"]))

    def on_dimension_changed(self, args):
        if args["playerId"] == clientApi.GetLocalPlayerId():
            for chunk in list(self.chunks):
                if chunk[0] == args["fromDimensionId"]:
                    self.drop_chunk(chunk)

    def drop_chunk(self, key):
        cells = self.chunks.pop(key, None)
        if cells is not None:
            subscribed = key not in self.interest
            self.interest.discard(key)
            for position in cells:
                entry = (key, position)
                self.actors.remove(entry)
                self.rendered.discard(entry)
                self.fallback.discard(entry)
            for entry in list(self.pending):
                if entry[0] == key:
                    self.fallback.discard(entry)
                    del self.pending[entry]
            if subscribed:
                self.client.NotifyToServer(INTEREST_EVENT, {"chunk": list(key), "leave": True})

    def on_appearance(self, args):
        chunk = tuple(args["chunk"])
        cells = self.chunks.get(chunk)
        if cells is None:
            return
        received = {tuple(row[:3]): tuple(row[3:]) + EMPTY_APPEARANCE[len(row) - 3:] for row in args["ports"]}
        if args.get("snapshot"):
            for old in set(cells) - set(received):
                received[old] = EMPTY_APPEARANCE
        for position, appearance in received.items():
            if appearance[0] or appearance[3]:
                cells[position] = appearance
            else:
                cells.pop(position, None)
            self.apply(chunk, position, appearance)

    def apply(self, chunk, position, appearance, retries=5):
        entry = (chunk, position)
        self.rendered.discard(entry)
        if chunk[0] != self.game.GetCurrentDimension():
            return
        mask, insert_colors, extract_colors, arms = appearance
        visible = mask or arms
        if visible and entry not in self.fallback and self.actors.enabled:
            if self.actors.update(entry, appearance):
                self.rendered.add(entry)
                self.pending.pop(entry, None)
                self.report("client actor ready", chunk, position, mask)
                return
            if retries:
                self.pending[entry] = (appearance, retries)
                return
            self.report("client actor unavailable; using block renderer", chunk, position, mask)
            retries = 5

        self.actors.remove(entry)
        if visible or entry in self.fallback:
            variables = ((INSERT_COLOR_VARIABLE, insert_colors), (EXTRACT_COLOR_VARIABLE, extract_colors),
                         (PORT_VARIABLE, mask), (ARMS_VARIABLE, arms))
            self.fallback.add(entry)
            if not all(self.blocks.SetBlockEntityMolangValue(position, variable, float(value))
                       for variable, value in variables):
                if retries:
                    self.pending[entry] = (appearance, retries)
                else:
                    self.pending.pop(entry, None)
                    self.report("render setup failed", chunk, position, mask)
                return
            if visible:
                self.rendered.add(entry)
                self.report("block renderer ready", chunk, position, mask)
            else:
                self.fallback.discard(entry)
        self.pending.pop(entry, None)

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
                for (chunk, position), (appearance, retries) in list(self.pending.items()):
                    if chunk[0] == dimension:
                        self.apply(chunk, position, appearance, retries - 1)

    def can_pick(self, args):
        return not args.get("cancel") and self.client.ready and self.client.panel is None

    def on_right_click(self, args):
        if not self.can_pick(args):
            return
        origin, forward = self.camera.GetPosition(), self.camera.GetForward()
        if origin is None or forward is None:
            return
        length = sqrt(sum(value * value for value in forward))
        if not length:
            return
        direction = tuple(value / length for value in forward)
        hit = self.camera.PickFacing() or {}
        point = None
        if hit.get("type") in ("Block", "Entity"):
            point = tuple(hit.get("hitPos" + axis) for axis in "XYZ")
            if None in point:
                point = None
        self.open_port_on_ray(args, origin, direction, point)

    def on_tap(self, args):
        if not self.can_pick(args) or not self.rendered:
            return
        get_ray = getattr(self.camera, "GetWorldRayFromScreenPoint", None)
        touch = clientApi.GetTouchPos()
        if get_ray is None or touch is None:
            return
        ray = get_ray(*touch)
        if not ray:
            return
        origin, direction = ray["origin"], ray["direction"]
        filter_type = clientApi.GetMinecraftEnum().RayFilterType.BothEntitiesAndBlock
        hits = clientApi.getEntitiesOrBlockFromRay(origin, direction, REACH, True, filter_type) or ()
        player = clientApi.GetLocalPlayerId()
        # Ignore the local player and decorative actors when finding the first obstruction.
        point = next((hit.get("hitPos") for hit in hits
                      if hit.get("entityId") != player and hit.get("identifier") != PORT_ACTOR_ID), None)
        self.open_port_on_ray(args, origin, direction, point)

    def open_port_on_ray(self, args, origin, direction, obstruction):
        limit = REACH
        if obstruction is not None:
            limit = min(limit, sqrt(sum((a - b) ** 2 for a, b in zip(origin, obstruction))))
        dimension = self.game.GetCurrentDimension()
        x0, z0 = int(floor(origin[0] - limit)) // 16, int(floor(origin[2] - limit)) // 16
        x1, z1 = int(floor(origin[0] + limit)) // 16, int(floor(origin[2] + limit)) // 16
        cells = ((position, appearance[0]) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)
                 for position, appearance in self.chunks.get((dimension, x, z), {}).items()
                 if appearance[0] and ((dimension, x, z), position) in self.rendered)
        picked = pick_port(origin, direction, cells, limit)
        if picked is None:
            return
        player = clientApi.GetLocalPlayerId()
        held = self.factory.CreateItem(player).GetCarriedItem() or {}
        if (held.get("newItemName", held.get("itemName", "minecraft:air")) != "minecraft:air"
                and self.factory.CreatePlayer(player).isSneaking()):
            return
        position, face = picked
        args["cancel"] = True
        self.client.NotifyToServer("ConduitPortAction", {"option": "open", "position": list(position), "face": face})
