from EnderIOScripts.item_stack import item_name


class NativeRecipes(object):
    """Cache native lookups across machines, including misses, for ten seconds."""

    def __init__(self, recipes, items):
        self.recipes = recipes
        self.items = items
        self.tags = {}
        self.results = {}

    def refresh(self):
        self.tags.clear()
        self.results.clear()

    def tags_for(self, name):
        if name not in self.tags:
            lookup = getattr(self.items, "GetItemTags", None)
            self.tags[name] = (lookup(name) or []) if lookup else []
        return self.tags[name]

    def furnace(self, name, aux):
        key = name, aux
        if key not in self.results:
            entries = self.recipes.GetRecipesByInput(name, "furnace", aux, 1) if self.recipes else ()
            self.results[key] = next((result for result in map(furnace_result, entries or []) if result), None)
        return self.results[key]


def furnace_result(entry):
    recipe = entry.get("minecraft:recipe_furnace", entry)
    output = recipe.get("output")
    if not output:
        return None
    if isinstance(output, dict):
        name = output.get("item") or item_name(output)
        count = output.get("count", 1)
        aux = output.get("data", output.get("newAuxValue", 0))
    else:
        name, count, aux = output, 1, 0
    if not name or count <= 0:
        return None
    if name.count(":") == 2:
        name, suffix = name.rsplit(":", 1)
        if not suffix.isdigit():
            return None
        aux = int(suffix)
    result = {"newItemName": name, "newAuxValue": aux, "count": count}
    ingredient = recipe.get("input")
    if isinstance(ingredient, dict) and ingredient.get("count", 1) > 1:
        result["input_count"] = ingredient["count"]
    return result
