from collections import OrderedDict
import random

from EnderIOScripts.conduits.ports import adjacent


FIRE = "minecraft:fire"
AIR = "minecraft:air"
RECIPES = {
    "minecraft:bedrock": (0.8, 3, None),
    "minecraft:deepslate": (0.4, 1, "minecraft:cobblestone"),
}
# The SDK calls ServerSystem.Update 30 times/s; upstream counts 20 ticks/s.
MIN_AGE_FRAMES = 260 * 30 // 20
MAX_FIRES = 500


class FireCrafting(object):
    def __init__(self, server):
        self.server = server
        self.fires = OrderedDict()
        self.frame = 0

    def on_item_used(self, args):
        if args["dimensionId"] != 0:
            return
        item = args["itemDict"]
        if item.get("newItemName", item.get("itemName")) not in (
                "minecraft:flint_and_steel", "minecraft:fire_charge"):
            return
        face = args["face"]
        if face not in range(6):
            return
        pos = adjacent((args["x"], args["y"], args["z"]), face)
        if (self.server.block_at(0, pos) != FIRE or
                self.server.block_at(0, adjacent(pos, 0)) not in RECIPES):
            return
        if pos not in self.fires:
            if len(self.fires) >= MAX_FIRES:
                self.fires.popitem(last=False)
            self.fires[pos] = self.frame

    def on_chunk_unloaded(self, args):
        if args["dimension"] == 0:
            for pos in list(self.fires):
                if (pos[0] >> 4, pos[2] >> 4) == (args["chunkPosX"], args["chunkPosZ"]):
                    del self.fires[pos]

    def update(self):
        self.frame += 1
        spreads = None
        for pos, start in list(self.fires.items()):
            block = self.server.block_at(0, pos)
            base = adjacent(pos, 0)
            recipe = RECIPES.get(self.server.block_at(0, base))
            mature = self.frame - start > MIN_AGE_FRAMES
            if block == FIRE and recipe:
                if mature and self.frame % 30 == 0:
                    if spreads is None:
                        rules = self.server.game.GetGameRulesInfoServer() or {}
                        spreads = rules.get("option_info", {}).get("fire_spreads", True)
                    if not spreads:
                        self.server.blocks.SetBlockNew(pos, {"name": AIR, "aux": 0}, 0, 0)
                continue
            del self.fires[pos]
            if block == AIR and mature and recipe:
                self.drop(pos, base, recipe)

    def drop(self, pos, base, recipe):
        chance, maximum, replacement = recipe
        if random.random() >= chance:
            return
        stack = {"newItemName": "enderio:grains_of_infinity",
                 "count": random.randint(1, maximum), "newAuxValue": 0}
        location = tuple(value + random.uniform(0.25, 0.75) for value in pos)
        entity = self.server.CreateEngineItemEntity(stack, 0, location)
        if not entity or entity == "-1":
            return
        if replacement:
            self.server.blocks.SetBlockNew(base, {"name": replacement, "aux": 0}, 0, 0)
        command = self.server.factory.CreateCommand(self.server.level_id)
        command.SetCommand("/playsound firework.large_blast @a[r=16] ~ ~ ~ 1 %.2f"
                           % random.uniform(0.8, 1.2), entity)
