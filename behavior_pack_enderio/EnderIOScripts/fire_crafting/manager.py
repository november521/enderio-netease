from collections import OrderedDict
import random

from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.fire_crafting.recipe import RECIPES_BY_BASE
from EnderIOScripts.fluids import FLUIDS


FIRE = "minecraft:fire"
AIR = "minecraft:air"
# The SDK calls ServerSystem.Update 30 times/s; upstream counts 20 ticks/s.
FRAMES_PER_SECOND = 30
MIN_AGE_FRAMES = 260 * FRAMES_PER_SECOND // 20
MAX_FIRES = 500
SOURCE = FLUIDS["enderio:fire_water_bucket"]
FIRE_WATER = (SOURCE, SOURCE.replace(":", ":flowing_"))


class FireCraftingManager(object):
    def __init__(self, server):
        self.server = server
        self.fires = OrderedDict()
        self.frame = 0

    def on_item_used(self, args):
        item = args["itemDict"] or {}
        if item.get("newItemName", item.get("itemName")) not in (
                "minecraft:flint_and_steel", "minecraft:fire_charge"):
            return
        face = args["face"]
        if face not in range(len(FACES)):
            return
        dimension = args["dimensionId"]
        pos = adjacent((args["x"], args["y"], args["z"]), face)
        if (self.server.block_at(dimension, pos) != FIRE or
                self.recipe_at(dimension, adjacent(pos, 0)) is None):
            return
        key = dimension, pos
        if key not in self.fires:
            if len(self.fires) >= MAX_FIRES:
                self.fires.popitem(last=False)
            self.fires[key] = self.frame

    def recipe_at(self, dimension, base):
        return RECIPES_BY_BASE.get((dimension, self.server.block_at(dimension, base)))

    def on_fire_water(self, args):
        name = args.get("fullName") or args.get("blockName")
        if name not in FIRE_WATER:
            return
        dim = args["dimensionId"]
        pos = (args["posX"], args["posY"], args["posZ"])
        if self.server.block_at(dim, pos) != name:
            return
        base = adjacent(pos, 0)
        recipe = self.recipe_at(dim, base)
        if recipe:
            self.spawn_results(dim, pos, base, recipe)

    def on_chunk_unloaded(self, args):
        chunk = (args["dimension"], args["chunkPosX"], args["chunkPosZ"])
        for dimension, pos in list(self.fires):
            if (dimension, pos[0] >> 4, pos[2] >> 4) == chunk:
                del self.fires[dimension, pos]

    def update(self):
        if not self.fires:
            return
        self.frame += 1
        spreads = None
        for (dimension, pos), start in list(self.fires.items()):
            block = self.server.block_at(dimension, pos)
            base = adjacent(pos, 0)
            recipe = self.recipe_at(dimension, base)
            mature = self.frame - start > MIN_AGE_FRAMES
            if block == FIRE and recipe:
                if mature and self.frame % FRAMES_PER_SECOND == 0:
                    if spreads is None:
                        rules = self.server.game.GetGameRulesInfoServer() or {}
                        spreads = rules.get("option_info", {}).get("fire_spreads", True)
                    if not spreads:
                        self.server.blocks.SetBlockNew(pos, {"name": AIR, "aux": 0}, 0, dimension)
                continue
            del self.fires[dimension, pos]
            if block == AIR and mature and recipe:
                self.spawn_results(dimension, pos, base, recipe)

    def spawn_results(self, dimension, pos, base, recipe):
        # Each output rolls independently. A failed output never skips later ones.
        sound_source = None
        for result in recipe.results:
            if random.random() >= result.chance:
                continue
            stack = {"newItemName": result.item,
                     "count": random.randint(result.min_count, result.max_count),
                     "newAuxValue": 0}
            location = tuple(value + random.uniform(0.25, 0.75) for value in pos)
            entity = self.server.CreateEngineItemEntity(stack, dimension, location)
            if entity and entity != "-1":
                sound_source = entity

        if sound_source is None:
            return
        if recipe.block_after_burning:
            replacement = {"name": recipe.block_after_burning, "aux": 0}
            self.server.blocks.SetBlockNew(base, replacement, 0, dimension)
        command = self.server.factory.CreateCommand(self.server.level_id)
        command.SetCommand("/playsound firework.large_blast @a[r=16] ~ ~ ~ 1 %.2f"
                           % random.uniform(0.8, 1.2), sound_source)
