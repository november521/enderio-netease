"""Generate the native conduit items and their content-dependent loot and bounds."""
from pathlib import Path
import sys

from model_json import write


BEHAVIOR = Path(__file__).resolve().parents[1] / "behavior_pack_enderio"
sys.path.insert(0, str(BEHAVIOR))
from EnderIOScripts.conduits.bundle import COMPOSITIONS, CONTENT_PAGE, PART_ITEMS, REDSTONE_COMPOSITIONS
from EnderIOScripts.conduits.redstone_output import OUTPUT_HOST, OUTPUT_STATES, PROFILES, output_state, producer_component
HOSTS = tuple(PART_ITEMS[group[0]].split(":")[1] for group in COMPOSITIONS if len(group) == 1)
CONTENT = "enderio:content"
MIXED = "query.block_state('enderio:content') >= 5"
DIRECTIONS = ((1, -1), (1, 1), (2, -1), (2, 1), (0, -1), (0, 1))


def box(low, high, enabled=None):
    result = {"min": [v / 16 for v in low], "max": [v / 16 for v in high]}
    if enabled:
        result["enable"] = enabled
    return result


def bounds(mixed=False, wide=False):
    # The native "enable" evaluator accepts only query.is_connect. Content
    # selects the complete AABB component at the block permutation level.
    boxes = []
    if mixed:
        for lane in (1, 2):
            low, high = [6.5] * 3, [9.5] * 3
            low[lane], high[lane] = 3.5, 12.5
            boxes.append(box(low, high))
    else:
        boxes.append(box([6.5] * 3, [9.5] * 3))
    for face, (axis, sign) in enumerate(DIRECTIONS):
        low, high = [7] * 3, [9] * 3
        if mixed:
            lane = 2 if axis == 1 else 1
            low[lane], high[lane] = 4, 12
        low[axis], high[axis] = (0, 6.5) if sign < 0 else (9.5, 16)
        boxes.append(box(low, high, "query.is_connect({})".format(face)))
    if wide:
        boxes = [box([3.5] * 3, [12.5] * 3)]
        for face, (axis, sign) in enumerate(DIRECTIONS):
            low, high = [4] * 3, [12] * 3
            low[axis], high[axis] = (0, 6.5) if sign < 0 else (9.5, 16)
            boxes.append(box(low, high, "query.is_connect({})".format(face)))
    return {"clip": boxes, "collision": boxes}


def material(host):
    return {"*": {"texture": "enderio:" + host, "render_method": "alpha_test"}}


def loot_file(name):
    return "loot_tables/blocks/" + name + ".json"


def native_host(host):
    components = {
        "netease:solid": {"value": False},
        "netease:render_layer": {"value": "alpha"},
        "netease:tier": {"digger": "pickaxe"},
        "netease:block_entity": {"tick": False, "movable": False},
        "netease:neighborchanged_sendto_script": {"value": True},
        "netease:listen_block_remove": {"value": True},
        "netease:redstone": {"type": "consumer"},
        "netease:connection": {"blocks": ["enderio:" + h for h in HOSTS]},
        "netease:aabb": bounds(),
        "minecraft:destructible_by_mining": {"seconds_to_destroy": 1.5},
        "minecraft:light_dampening": 0,
        "minecraft:geometry": {"identifier": "geometry.enderio.conduit_bundle"},
        "minecraft:material_instances": material(host),
        "minecraft:item_visual": {"geometry": "geometry.enderio.conduit_item",
                                  "material_instances": material(host)},
        "minecraft:loot": loot_file(host),
    }
    if host.endswith(("fluid_conduit", "redstone_conduit")):
        components["minecraft:geometry"] = {"identifier": "geometry.enderio.conduit_empty"}
    variants = [{"condition": MIXED, "components": {"netease:aabb": bounds(mixed=True)}}]
    def state_condition(state):
        return "(query.block_state('{}') == {} && query.block_state('{}') == {})".format(
            CONTENT, state % 16, CONTENT_PAGE, state // 16)

    singles = [i for i, parts in enumerate(COMPOSITIONS) if i > 7 and len(parts) == 1]
    variants.append({"condition": " || ".join(map(state_condition, singles)),
                     "components": {"netease:aabb": bounds()}})
    variants.append({"condition": "(query.block_state('{}') > 0 || query.block_state('{}') > 7) && !({})".format(
        CONTENT_PAGE, CONTENT, " || ".join(map(state_condition, singles))), "components": {"netease:aabb": bounds(wide=True)}})
    redstone_host = "enderio:" + host == OUTPUT_HOST
    compositions = REDSTONE_COMPOSITIONS if redstone_host else COMPOSITIONS
    if redstone_host:
        variants = [{"condition": "query.block_state('{}') != 0 || query.block_state('{}') != 0".format(
            CONTENT, CONTENT_PAGE), "components": {"netease:aabb": bounds(wide=True)}}]
    for state, parts in enumerate(compositions[1:], 1):
        names = [PART_ITEMS[p].split(":")[1] for p in parts]
        mixed = len(names) > 1
        condition = "query.block_state('{}') == {}".format(CONTENT, state % 16)
        if state >= 16 or redstone_host:
            condition += " && query.block_state('{}') == {}".format(CONTENT_PAGE, state // 16)
        name = loot_name(names)
        override = {"minecraft:loot": loot_file(name),
                    "minecraft:material_instances": material("conduit_empty" if mixed else names[0]),
                    "minecraft:geometry": {"identifier": "geometry.enderio.conduit_" + ("empty" if mixed or names[0].endswith(("fluid_conduit", "redstone_conduit")) else "bundle")}}
        variants.append({"condition": condition, "components": override})
    states = {CONTENT: list(range(16)), CONTENT_PAGE: list(range((len(compositions) + 15) // 16))}
    if redstone_host:
        del components["netease:redstone"]
        states.update(dict(zip(OUTPUT_STATES, [list(range(size)) for size in (16, 15, 2)])))
        for code, profile in enumerate(PROFILES[1:], 1):
            condition = " && ".join("query.block_state('{}') == {}".format(key, value)
                                     for key, value in sorted(output_state(code).items()))
            variants.append({"condition": condition, "components": producer_component(profile)})
    return {"format_version": "1.21.130", "minecraft:block": {
        "description": {"identifier": "enderio:" + host, "category": "enderio",
                        "states": states},
        "components": components, "permutations": variants}}


def write_loot(name, contents):
    pools = [{"rolls": 1, "entries": [{"type": "item", "name": "enderio:" + part}]}
             for part in contents]
    write(BEHAVIOR / loot_file(name), {"pools": pools})


def loot_name(names):
    if len(names) == 1:
        return names[0]
    return "_and_".join("item" if n == "conduit_bundle" else n for n in names)


if __name__ == "__main__":
    for host in HOSTS:
        write(BEHAVIOR / "netease_blocks" / (host + ".json"), native_host(host))
    for parts in COMPOSITIONS[1:]:
        names = [PART_ITEMS[p].split(":")[1] for p in parts]
        write_loot(loot_name(names), names)
