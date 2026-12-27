# -*- coding: utf-8 -*-
"""Canonical stored fluids. The order is also the client liquid texture index."""
from EnderIOScripts.item_stack import COLORS, item_name
from EnderIOScripts.machines.process_state import decode_record, encode_record
from EnderIOScripts.power import ENGINE, VAT


TANK = "enderio:fluid_tank"
PRESSURIZED = "enderio:pressurized_fluid_tank"
CAPACITIES = {TANK: 16000, PRESSURIZED: 32000}
SCREEN = "enderio_tank.tank_screen"
BUCKET = "minecraft:bucket"
VOLUME = 1000
CONTENTS = "enderio:power_contents"
# short name, Chinese label, light emitted in the upstream registry
TYPES = (
    ("water", u"水", 0), ("lava", u"熔岩", 15),
    ("nutrient_distillation", u"营养精华液", 0), ("dew_of_the_void", u"虚空露水", 3),
    ("vapor_of_levity", u"轻盈之气", 0), ("hootch", u"烈酒", 0),
    ("rocket_fuel", u"火箭燃料", 0), ("fire_water", u"火焰水", 5),
    ("xp_juice", u"经验汁", 10), ("liquid_sunshine", u"液态阳光", 15),
    ("liquid_darkness", u"液态黑暗", 0), ("cloud_seed", u"云之精华", 0),
    ("cloud_seed_concentrated", u"浓缩云之精华", 0),
)
NAMES = {}
BUCKETS = {}
TEXTURES = {}
INDICES = {}
LIGHTS = {}
FLOWING = set()
for index, (name, label, light) in enumerate(TYPES):
    vanilla = name in ("water", "lava")
    fluid = "minecraft:" + name if vanilla else "enderio:fluid_" + name + "_still"
    NAMES[fluid] = label
    BUCKETS[fluid] = ("minecraft:" if vanilla else "enderio:") + name + "_bucket"
    # Bedrock's vanilla *_still images contain 32 animation frames in a column.
    TEXTURES[fluid] = "textures/blocks/" + name + ("_placeholder" if vanilla else "_still")
    INDICES[fluid] = index
    if light:
        LIGHTS[fluid] = light
    FLOWING.add(fluid.replace(":", ":flowing_"))
    if not vanilla:
        FLOWING.add("enderio:fluid_" + name + "_flowing")
FLUIDS = {bucket: fluid for fluid, bucket in BUCKETS.items()}
XP = FLUIDS["enderio:xp_juice_bucket"]

# A positive amount empties an item into the tank, a negative amount fills it.
# The same table drives both UI input slots, automation and the server commit.
RECIPES = {
    "minecraft:wet_sponge": ("minecraft:water", VOLUME, "minecraft:sponge"),
    "minecraft:sponge": ("minecraft:water", -VOLUME, "minecraft:wet_sponge"),
    "minecraft:experience_bottle": (XP, 250, "minecraft:glass_bottle"),
    "minecraft:glass_bottle": (XP, -250, "minecraft:experience_bottle"),
    "minecraft:stick": (FLUIDS["enderio:nutrient_distillation_bucket"], -VOLUME, "enderio:nutritious_stick"),
}
for color in COLORS:
    concrete = "minecraft:" + color + "_concrete"
    RECIPES[concrete + "_powder"] = ("minecraft:water", -VOLUME, concrete)


def bucket_name(stack):
    name = item_name(stack)
    if name == BUCKET:
        return {0: BUCKET, 8: "minecraft:water_bucket", 10: "minecraft:lava_bucket"}.get(
            stack.get("newAuxValue", stack.get("auxValue", 0)))
    return name


def prevent_container_placement(args, factory):
    # BlockUse.cancel only stops block interaction. Stop the separate native
    # item action on both sides, even for a full tank or an incompatible fuel.
    block = args.get("blockName")
    if block in CAPACITIES or block in (ENGINE, VAT):
        name = bucket_name(args.get("itemDict"))
        if (name == BUCKET or name in FLUIDS
                or (name in CAPACITIES and not factory.CreatePlayer(args["entityId"]).isSneaking())):
            args["ret"] = True


def has_mending(stack):
    # Bedrock's native Mending enchantment is 26. Do not treat mod enchants as vanilla ones.
    return bool(stack and any(kind == 26 and level > 0 for kind, level in (stack.get("enchantData") or ())))


def accepts_item(slot, stack):
    name = bucket_name(stack)
    if name in CAPACITIES:
        return slot == 2 or (slot == 0 and CONTENTS in (stack.get("userData") or {}))
    if name in RECIPES:
        return slot == (0 if RECIPES[name][1] > 0 else 2)
    return (slot == 0 and name in FLUIDS) or (slot == 2 and (name == BUCKET or has_mending(stack)))


def liquid_texture(fluid):
    return TEXTURES.get(fluid, "textures/blocks/tank_unknown")


def tank_visual(state, capacity):
    # The world model and the rotated IO preview share one texture array.
    return INDICES.get(state.get("input"), len(TYPES)), state.get("input_mb", 0) / float(capacity)


def liquid_name(fluid):
    return NAMES.get(fluid, fluid or u"空")


def components_of(state):
    return decode_record(state["components_json"]) if state.get("components_json") else None


def change(state, fluid, amount, components=None):
    updated = dict(state, input_mb=amount)
    if amount:
        updated["input"] = fluid
    else:
        updated.pop("input", None)
    if amount and components:
        updated["components_json"] = encode_record(components)
    else:
        updated.pop("components_json", None)
    return updated


def exchange_one(state, name, capacity):
    """Return a new tank state and one item ID, without modifying either endpoint."""
    amount = state.get("input_mb", 0)
    fluid = state.get("input")
    if state.get("components_json"):
        return None
    if name == BUCKET and fluid in BUCKETS:
        kind, delta, product = fluid, -VOLUME, BUCKETS[fluid]
    elif name in FLUIDS:
        kind, delta, product = FLUIDS[name], VOLUME, BUCKET
    elif name in RECIPES:
        kind, delta, product = RECIPES[name]
    else:
        return None
    if not 0 <= amount + delta <= capacity or (amount and kind != fluid):
        return None
    return change(state, kind, amount + delta), product
