from collections import namedtuple


FireCraftingResult = namedtuple("FireCraftingResult", "item min_count max_count chance")
FireCraftingRecipe = namedtuple("FireCraftingRecipe", "base_blocks dimensions results block_after_burning")

# Ender IO 8.2.14-beta, data/enderio/recipe/fire_crafting.
RECIPES = {
    "bedrock_infinity": FireCraftingRecipe(
        base_blocks=("minecraft:bedrock",),
        dimensions=(0,),
        results=(
            FireCraftingResult("enderio:grains_of_infinity", 1, 3, 0.8),
            FireCraftingResult("enderio:suspicious_seed", 1, 1, 0.3),
        ),
        block_after_burning=None,
    ),
    "deepslate_infinity": FireCraftingRecipe(
        base_blocks=("minecraft:deepslate",),
        dimensions=(0,),
        results=(FireCraftingResult("enderio:grains_of_infinity", 1, 1, 0.4),),
        block_after_burning="minecraft:cobblestone",
    ),
}

RECIPES_BY_BASE = {
    (dimension, block): recipe
    for recipe in RECIPES.values()
    for dimension in recipe.dimensions
    for block in recipe.base_blocks
}
