from EnderIOScripts.item_stack import item_name


# Java 1.21.1 furnace burn ticks, restricted to mapped Bedrock items whose
# Java recipe remainder is empty. In particular, lava buckets stay excluded.
FUELS = {
    "coal": 1600, "charcoal": 1600, "coal_block": 16000,
    "blaze_rod": 2400, "dried_kelp_block": 4001,
    "stick": 100, "bowl": 100, "dead_bush": 100, "deadbush": 100, "bamboo": 50,
    "bamboo_block": 300, "stripped_bamboo_block": 300,
    "bamboo_mosaic": 300, "bamboo_mosaic_stairs": 300, "bamboo_mosaic_slab": 150,
    "azalea": 100, "flowering_azalea": 100, "mangrove_propagule": 100,
    "mangrove_roots": 300, "scaffolding": 50, "ladder": 300,
    "chest": 300, "trapped_chest": 300, "barrel": 300, "composter": 300,
    "crafting_table": 300, "cartography_table": 300, "fletching_table": 300,
    "smithing_table": 300, "loom": 300, "bookshelf": 300, "chiseled_bookshelf": 300,
    "lectern": 300, "jukebox": 300, "note_block": 300, "daylight_detector": 300,
    "bow": 300, "crossbow": 300,
    "fishing_rod": 300, "wooden_pickaxe": 200, "wooden_axe": 200,
    "wooden_sword": 200, "wooden_shovel": 200, "wooden_hoe": 200,
}
WOODS = ("oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove", "cherry")
COLORS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
          "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")

for wood in WOODS + ("bamboo",):
    for suffix, ticks in (
            ("planks", 300), ("stairs", 300), ("slab", 150), ("fence", 300),
            ("fence_gate", 300), ("trapdoor", 300), ("pressure_plate", 300),
            ("door", 200), ("sign", 200), ("hanging_sign", 800),
            ("button", 100), ("boat", 1200), ("chest_boat", 1200)):
        FUELS[wood + "_" + suffix] = ticks
for wood in WOODS:
    for suffix in ("log", "wood"):
        name = wood + "_" + suffix
        FUELS[name] = FUELS["stripped_" + name] = 300
    if wood != "mangrove":
        FUELS[wood + "_sapling"] = 100
FUELS["bamboo_raft"] = FUELS["bamboo_chest_raft"] = 1200
for color in COLORS:
    FUELS[color + "_wool"] = 100
    FUELS[color + "_carpet"] = 67
    FUELS[color + "_banner"] = 300


def burn_ticks(stack):
    name = item_name(stack, "")
    if name.startswith("minecraft:"):
        return FUELS.get(name[10:], 0)
    return 0
