"""Generate the four native block items and their content-dependent loot and bounds."""
from pathlib import Path

from model_json import write


BEHAVIOR = Path(__file__).resolve().parents[1] / "behavior_pack_enderio"
HOSTS = ("conduit_bundle", "energy_conduit", "enhanced_energy_conduit", "ender_energy_conduit")
CONTENT = "enderio:content"
MIXED = "query.block_state('enderio:content') >= 5"
DIRECTIONS = ((1, -1), (1, 1), (2, -1), (2, 1), (0, -1), (0, 1))


def box(low, high, enabled=None):
    result = {"min": [v / 16 for v in low], "max": [v / 16 for v in high]}
    if enabled:
        result["enable"] = enabled
    return result


def bounds(mixed=False):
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
    variants = [{"condition": MIXED, "components": {"netease:aabb": bounds(mixed=True)}}]
    for state, name in enumerate(HOSTS + HOSTS[1:], 1):
        mixed = state >= 5
        if name == host and not mixed:
            continue
        override = {"minecraft:loot": loot_file("item_and_" + name if mixed else name)}
        if mixed:
            override["minecraft:material_instances"] = material("conduit_empty")
            override["minecraft:geometry"] = {"identifier": "geometry.enderio.conduit_empty"}
        else:
            override["minecraft:material_instances"] = material(name)
        variants.append({"condition": "query.block_state('{}') == {}".format(CONTENT, state),
                         "components": override})
    return {"format_version": "1.21.130", "minecraft:block": {
        "description": {"identifier": "enderio:" + host, "category": "enderio",
                        "states": {CONTENT: list(range(8))}},
        "components": components, "permutations": variants}}


def write_loot(name, contents):
    pools = [{"rolls": 1, "entries": [{"type": "item", "name": "enderio:" + part}]}
             for part in contents]
    write(BEHAVIOR / loot_file(name), {"pools": pools})


if __name__ == "__main__":
    for host in HOSTS:
        write(BEHAVIOR / "netease_blocks" / (host + ".json"), native_host(host))
        write_loot(host, [host])
        if host != HOSTS[0]:
            write_loot("item_and_" + host, [HOSTS[0], host])
