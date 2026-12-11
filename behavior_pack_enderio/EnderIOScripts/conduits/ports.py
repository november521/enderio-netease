from copy import deepcopy

from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts.conduits.bundle import BUNDLE_BLOCKS, item_part
from EnderIOScripts.conduits.item_config import DEFAULT_ITEM_CONFIG


# Vanilla blocks that need to be opted in to the SDK's block-use events.
VANILLA_PORT_USE_BLOCKS = ("minecraft:cauldron", "minecraft:lava_cauldron",
                           "minecraft:chest", "minecraft:trapped_chest", "minecraft:barrel",
                           "minecraft:shulker_box", "minecraft:undyed_shulker_box") + tuple(
    "minecraft:%s%scopper_chest" % (wax, oxidation)
    for wax in ("", "waxed_") for oxidation in ("", "exposed_", "weathered_", "oxidized_")
) + tuple(
    "minecraft:%s_shulker_box" % color
    for color in ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
                  "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")
)
NON_ENDPOINT_BLOCKS = BUNDLE_BLOCKS.union((None, "minecraft:air"))
INSERT = 1
EXTRACT = 2


def item_sides(bundle):
    part = item_part(bundle)
    if part:
        return bundle["parts"][part]["sides"]
    return None


def port_mode(sides, face):
    config = sides.get(FACES[face], {})
    return ((INSERT if config.get("insert", DEFAULT_ITEM_CONFIG["insert"]) else 0)
            | (EXTRACT if config.get("extract", DEFAULT_ITEM_CONFIG["extract"]) else 0))


def change_item_side(bundle, face, field, value):
    updated = deepcopy(bundle)
    item_sides(updated).setdefault(FACES[face], {})[field] = value
    return updated


def is_plate_hit(face, point):
    # The upstream plate is 11/16 wide, centered on the neighbor's face.
    return all(abs(value - 0.5) <= 5.5 / 16
               for value, normal in zip(point, OFFSETS[face]) if not normal)


def choose_port(candidates, hit_face, point):
    if hit_face in candidates and is_plate_hit(hit_face, point):
        return hit_face
    return max(candidates, key=lambda face: sum((value - 0.5) * normal
                                               for value, normal in zip(point, OFFSETS[face])))
