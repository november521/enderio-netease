import random

import mod.server.extraServerApi as serverApi

from EnderIOScripts.item_stack import item_name


SWORD = "enderio:dark_steel_sword"
HEADS = {
    "minecraft:enderman": "enderio:enderman_head",
    "minecraft:skeleton": "minecraft:skeleton_skull",
    "minecraft:stray": "minecraft:skeleton_skull",
    "minecraft:wither_skeleton": "minecraft:wither_skeleton_skull",
    "minecraft:zombie": "minecraft:zombie_head",
    "minecraft:drowned": "minecraft:zombie_head",
    "minecraft:husk": "minecraft:zombie_head",
    "minecraft:zombie_villager": "minecraft:zombie_head",
    "minecraft:zombie_villager_v2": "minecraft:zombie_head",
    "minecraft:creeper": "minecraft:creeper_head",
    "minecraft:ender_dragon": "minecraft:dragon_head",
    "minecraft:piglin": "minecraft:piglin_head",
    "minecraft:piglin_brute": "minecraft:piglin_head",
    "minecraft:zombie_pigman": "minecraft:piglin_head",
    "minecraft:player": "minecraft:player_head",
}


class SwordHeadDrops(object):
    def __init__(self, server):
        self.server = server

    def on_mob_death(self, args):
        self.drop(args, player_victim=False)

    def on_player_death(self, args):
        self.drop(args, player_victim=True)

    def drop(self, args, player_victim):
        if args.get("cause") != "entity_attack":
            return
        attacker = args.get("attacker")
        victim = args["id"]
        players = serverApi.GetPlayerList()
        if attacker not in players or player_victim != (victim in players):
            return
        factory = self.server.factory
        target = "minecraft:player" if player_victim else factory.CreateEngineType(victim).GetEngineTypeStr()
        head = HEADS.get(target)
        if head is None:
            return
        hand = factory.CreateItem(attacker).GetPlayerItem(serverApi.GetMinecraftEnum().ItemPosType.CARRIED, 0)
        if item_name(hand) != SWORD or random.random() >= 0.07:
            return
        position = factory.CreatePos(attacker).GetFootPos()
        if position is not None:
            dimension = factory.CreateDimension(attacker).GetPlayerDimensionId()
            self.server.CreateEngineItemEntity({"newItemName": head, "count": 1, "newAuxValue": 0}, dimension, position)
