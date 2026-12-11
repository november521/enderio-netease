"""Ender IO 8.2.14 SAG recipes with native Bedrock ingredient and output tags."""
from random import random
from struct import pack, unpack

from EnderIOScripts.item_stack import item_name
from EnderIOScripts.sag_mill.grinding_balls import recipe_modifiers
from EnderIOScripts.sag_mill.outputs import roll_outputs


CONFIG_PATH = "modconfigs/enderio_sag_milling.json"

# Map the modern Bedrock registry to the Java item used by the recipe JSON.
_JAVA_NAMES = {
    "minecraft:web": "minecraft:cobweb",
    "minecraft:waterlily": "minecraft:lily_pad",
    "minecraft:deadbush": "minecraft:dead_bush",
    "minecraft:reeds": "minecraft:sugar_cane",
}

# Older stacks can still carry variant IDs. Only map subtypes that have a
# matching recipe, e.g. skull:1 is a wither skull but skull:0 is a skeleton.
_VARIANTS = {
    "minecraft:skull": {1: "wither_skeleton_skull"},
    "minecraft:stone_block_slab": {7: "quartz_slab"},
    "minecraft:stone_slab": {7: "quartz_slab"},
    "minecraft:double_plant": {0: "sunflower", 2: "tall_grass", 3: "large_fern", 4: "rose_bush", 5: "peony"},
    "minecraft:tallgrass": {2: "fern"},
    "minecraft:yellow_flower": {0: "dandelion"},
    "minecraft:red_flower": {0: "poppy", 1: "blue_orchid", 2: "allium", 3: "azure_bluet",
                             4: "red_tulip", 5: "orange_tulip", 6: "white_tulip", 7: "pink_tulip", 8: "oxeye_daisy"},
    "minecraft:leaves": {0: "oak_leaves", 1: "spruce_leaves", 2: "birch_leaves", 3: "jungle_leaves"},
    "minecraft:leaves2": {0: "acacia_leaves", 1: "dark_oak_leaves"},
    "minecraft:coal": {1: "charcoal"},
    "minecraft:dye": {4: "lapis_lazuli"},
    "minecraft:sand": {1: "red_sand"},
    "minecraft:stone": {1: "granite", 2: "polished_granite", 3: "diorite", 4: "polished_diorite",
                        5: "andesite", 6: "polished_andesite"},
    "minecraft:quartz_block": {1: "chiseled_quartz_block", 2: "quartz_pillar"},
}
_WOOL_COLORS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
                "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")
_VARIANTS["minecraft:wool"] = {index: color + "_wool" for index, color in enumerate(_WOOL_COLORS)}
_VARIANTS["minecraft:stained_glass"] = {index: color + "_stained_glass" for index, color in enumerate(_WOOL_COLORS)}

# The Java vanilla item-tag names aren't guaranteed to exist in Bedrock.
# All c: memberships instead come from the actual loaded packs via ModSDK.
_VANILLA_TAGS = {"minecraft:coal": "minecraft:coals", "minecraft:charcoal": "minecraft:coals"}
for _color in _WOOL_COLORS:
    _VANILLA_TAGS["minecraft:" + _color + "_wool"] = "minecraft:wool"
for _leaf in ("acacia_leaves", "azalea_leaves", "azalea_leaves_flowered", "birch_leaves", "cherry_leaves",
              "dark_oak_leaves", "jungle_leaves", "mangrove_leaves", "oak_leaves", "pale_oak_leaves", "spruce_leaves"):
    _VANILLA_TAGS["minecraft:" + _leaf] = "minecraft:leaves"


def _identity(stack):
    name = item_name(stack)
    aux = stack.get("newAuxValue", stack.get("auxValue", 0))
    variant = _VARIANTS.get(name, {}).get(aux)
    canonical = "minecraft:" + variant if variant else _JAVA_NAMES.get(name, name)
    return name, aux, canonical


def _tags(items, name, aux, canonical):
    tags = {tag.lstrip("#") for tag in (items.GetItemTags(name, aux) or ())}
    if name in _VARIANTS and name != canonical:
        tags.update(tag.lstrip("#") for tag in (items.GetItemTags(canonical, 0) or ()))
    if canonical in _VANILLA_TAGS:
        tags.add(_VANILLA_TAGS[canonical])
    return tags


def accepts_input(stack, rules, item_component):
    """Use the server's enabled input selectors before a native slot move."""
    if not stack or not rules or stack.get("count", 0) <= 0:
        return False
    name, aux, canonical = _identity(stack)
    return canonical in rules["items"] or bool(_tags(item_component, name, aux, canonical).intersection(rules["tags"]))


class SagRecipes(object):
    def __init__(self, records, item_component):
        self.records = records
        self.items = item_component
        self.by_item = {}
        self.by_tag = {}
        self.matches = {}
        self.rules = None

    @classmethod
    def from_api(cls, api, item_component):
        return cls(api.GetModConfigJson(CONFIG_PATH)["recipes"], item_component)

    def _members(self, tag):
        rows = self.items.LookupItemsByItemTag(tag) or ()
        return [(row["itemName"], row.get("auxValue", 0)) for row in rows if row.get("itemName")]

    def input_rules(self):
        if self.rules is not None:
            return self.rules
        # Native item tags are available after pack registration. Resolve on the
        # first inventory access, then keep the catalog for this world.
        tag_members = {}

        def members(tag):
            if tag not in tag_members:
                tag_members[tag] = self._members(tag)
            return tag_members[tag]

        for recipe_id, data in sorted(self.records.items()):
            # The release uses only not(tag_empty) conditions for optional metals.
            if any(not members(c["value"]["tag"]) for c in data.get("neoforge:conditions", ())):
                continue
            outputs = []
            for row in data["outputs"]:
                item = row["item"]
                key = item.get("id")
                if key is None:
                    options = members(item["tag"])
                    if not options:
                        continue
                    name, aux = next((pair for pair in options if pair[0].startswith("enderio:")), options[0])
                    key = (name, aux) if aux else name
                outputs.append((key, item.get("count", 1), row.get("chance", 1.0)))
            if not outputs:
                continue
            recipe = {"id": recipe_id, "energy": data["energy"],
                      "bonus": data.get("bonus", "multiply_output"), "outputs": outputs}
            ingredient = data["input"]
            if "item" in ingredient:
                self.by_item.setdefault(ingredient["item"], recipe)
            else:
                self.by_tag.setdefault(ingredient["tag"], recipe)
        self.rules = {"items": sorted(self.by_item), "tags": sorted(self.by_tag)}
        return self.rules

    def find(self, stack):
        if not stack or stack.get("count", 0) <= 0:
            return None
        self.input_rules()
        name, aux, canonical = _identity(stack)
        key = name, aux
        if key not in self.matches:
            recipe = self.by_item.get(canonical)
            if recipe is None:
                tags = _tags(self.items, name, aux, canonical)
                matches = [self.by_tag[t] for t in tags if t in self.by_tag]
                recipe = min(matches, key=lambda r: r["id"]) if matches else None
            self.matches[key] = recipe
        return self.matches[key]


def _float32(value):
    return unpack("f", pack("f", value))[0]


def roll_task(recipe, active, draw=random):
    """Snapshot one roll and the Java float energy cost before starting work."""
    modifiers = recipe_modifiers(active, recipe["bonus"])
    cost = int(_float32(recipe["energy"] * _float32(modifiers.power_use)))
    counts = roll_outputs(recipe["outputs"], modifiers, draw)
    stacks = []
    for key, count in counts.items():
        name, aux = key if isinstance(key, tuple) else (key, 0)
        stacks.append({"newItemName": name, "newAuxValue": aux, "count": count})
    return {"recipe": recipe["id"], "energy": cost, "bonus": recipe["bonus"], "outputs": stacks}
