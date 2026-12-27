"""Compare the port to a local 1.21.1 Ender IO jar. Does not run or unpack the jar."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "behavior_pack_enderio"
sys.path.insert(0, str(PACK))

from EnderIOScripts.alloy.recipe_data import ALLOYS
from EnderIOScripts.api.soul import SoulBindings
from EnderIOScripts.conduits import bundle, energy, fluid, item_transfer
from EnderIOScripts.fire_crafting.recipe import RECIPES as FIRE
from EnderIOScripts.fluids import BUCKETS, CAPACITIES, RECIPES as TANK_RECIPES
from EnderIOScripts.foundation.entity_capture_utils import can_capture


def read(path):
    return json.loads(path.read_bytes())


def config(name):
    return read(PACK / "modconfigs" / ("enderio_" + name + ".json"))


def check(label, actual, expected):
    if actual != expected:
        raise ValueError("{} differs\nport: {!r}\nEIO: {!r}".format(label, actual, expected))


def check_source(recipes, folder):
    files = {p.relative_to(folder).with_suffix("").as_posix(): p for p in folder.rglob("*.json")}
    if set(files) != set(recipes):
        raise ValueError("Source and jar recipe names differ: " + repr(sorted(set(files) ^ set(recipes))))
    for name, path in files.items():
        if read(path) != recipes[name]:
            raise ValueError("Source and jar recipe contents differ: " + name)
    print("Source and jar recipes", len(files))


def java_name(name):
    # Bedrock has separate item IDs for the conduit components.
    if name.endswith("_nugget_to_ingot"):
        return "item.enderio." + name
    if name.endswith("_ingot_from_powder"):
        return "item.minecraft." + name.replace("_from_powder", "_from_smelting")
    if name == "ender_fluid_conduit":
        return "ender_fluid"
    return (name.replace("_ingot_to_nuggets", "_nugget").replace("_block_to_ingots", "_ingot")
            .replace("enhanced_item", "energetic_item").replace("ender_item", "vibrant_item"))


def ingredient(data):
    if isinstance(data, str):
        return data
    if "conduit_type" in data:
        return bundle.PART_ITEMS[data["conduit_type"]]
    if "enderio:conduit" in data.get("components", {}):
        return bundle.PART_ITEMS[data["components"]["enderio:conduit"]]
    if data.get("type") == "neoforge:compound":
        return tuple(map(ingredient, data["children"]))
    if "tag" in data:
        return "#" + data["tag"]
    name = data.get("item") or data["id"]
    if data.get("type") == "enderio:empty_soul_storage":
        return name, 0
    if "data" in data:
        return name, data["data"]
    return "minecraft:deadbush" if name == "minecraft:dead_bush" else name


def pattern(row):
    if "pattern" in row:
        inputs = [[ingredient(row["key"][c]) if c != " " else None for c in line] for line in row["pattern"]]
    elif "ingredients" in row:
        inputs = Counter(ingredient(i) for i in row["ingredients"] for _ in range(i.get("count", 1)))
    else:
        inputs = ingredient(row.get("ingredient") or row["input"])
    output = row.get("result") or row["output"]
    return inputs, ingredient(output), output.get("count", 1)


def check_native(recipes, ids, iml, jar):
    tags = defaultdict(set)
    with ZipFile(iml) as z:
        values = [json.loads(z.read(n)) for n in z.namelist() if "/netease_tags/" in n and n.endswith(".json")]
    for tag in values + [read(p) for p in (PACK / "netease_tags").glob("*.json")]:
        if tag["type"] == "item":
            tags[tag["identifier"]].update(tag["items"])

    def members(name, seen=()):
        if name in seen or not tags[name]:
            raise ValueError("Cyclic or missing item tag " + name)
        for it in tags[name]:
            if it.startswith("#"):
                yield from members(it[1:], seen + (name,))
            else:
                yield it

    # A nonempty glass tag can still be missing a supported tank ingredient.
    for path in jar.namelist():
        if path.startswith("data/c/tags/item/glass_blocks/") and path.endswith(".json"):
            name = "c:glass_blocks/" + Path(path).stem
            expected = set(json.loads(jar.read(path))["values"]) & ids
            check(name, set(members(name)) & ids, expected)
    if "minecraft:glass" not in members("c:glass_blocks"):
        raise ValueError("Missing plain glass for the standard tank")

    checked = set()
    files = sorted((PACK / "netease_recipes").glob("*.json"))
    for path in files:
        row, = (v for k, v in read(path).items() if k.startswith("minecraft:recipe_"))
        key = java_name(path.stem)
        keys = [key]
        if "blast_furnace" in row["tags"]:
            keys.append(key.replace("_from_smelting", "_from_blasting"))
        for recipe in keys:
            check(path.name, pattern(row), pattern(recipes[recipe]))
            checked.add(recipe)
        for value in [*row.get("key", {}).values(), *row.get("ingredients", []),
                      row.get("input", ""), row.get("result") or row.get("output")]:
            selector = ingredient(value)
            if isinstance(selector, tuple):
                selector = selector[0]
            for item in members(selector[1:]) if selector.startswith("#") else [selector]:
                if item.startswith("enderio:") and item not in ids:
                    raise ValueError("{} requires unknown item {}".format(path.name, item))
    pending = sorted(k for k, row in recipes.items() if "/" not in k and k not in checked
                     and isinstance(row.get("result"), dict) and row["result"]["id"] in ids
                     and row["type"] != "enderio:alloy_smelting")
    check("Known unported dependencies", pending, ["powered_spawner"])
    print("Crafting and furnace: {} native files, {} Java recipes, {} pending".format(
        len(files), len(checked), ", ".join(pending)))


def check_machines(recipes, data):
    for folder, key in (("sag_milling", "sag_milling"), ("slicing", "slicing"), ("soulbinding", "soul_binding")):
        port = config(key)["recipes"]
        rows = {name.split("/")[-1]: row for name, row in recipes.items() if name.startswith(folder + "/")}
        check(folder, {name.split("/")[-1] for name in port}, set(rows))
        for name, row in port.items():
            check(name, row, rows[name.split("/")[-1]])
        print(folder, len(rows))
    check("Grinding balls", config("grinding_ball"), data["data_maps/item/grinding_ball"])
    alloy = []
    for row in recipes.values():
        if row["type"] == "enderio:alloy_smelting":
            output = row["output"]
            alloy.append((tuple((ingredient(i), i["count"]) for i in row["inputs"]),
                          ingredient(output), output["count"], row["energy"]))
    check("Alloy inputs, results and FE", Counter(ALLOYS), Counter(alloy))
    for name, port in FIRE.items():
        row = recipes["fire_crafting/" + name]
        check(name, (port.base_blocks, port.dimensions, port.block_after_burning, list(port.results)),
              (tuple(row["base_blocks"]), tuple({"minecraft:overworld": 0}[d] for d in row["dimensions"]),
               row.get("block_after_burning"), [(ingredient(r["result"]), r["min_count"], r["max_count"],
                                                  r["chance"]) for r in row["results"]]))
    print("Alloys", len(alloy), "fire", len(FIRE), "balls", len(config("grinding_ball")["values"]))


def check_power(recipes, data):
    power = config("power")
    fuels = {v["entity"]: v for k, v in data.items() if k.startswith("eio_soul/engine/")}
    check("Engine souls and fuel data", power["fuels"], fuels)
    check("Engine binding", set(fuels), set(config("soul_binding")["soul_data"]["engine"]))
    # NetEase calls a snow block 'snow'. Snow layers get Java's reduced multiplier.
    names = {"minecraft:snow": "minecraft:snow_layer", "minecraft:snow_block": "minecraft:snow"}
    factors = {names.get(k, k): v for k, v in data["data_maps/item/vat_reagent"]["values"].items()}
    factors["minecraft:reeds"] = factors["minecraft:sugar_cane"]
    check("Vat reagent factors", power["reagents"], factors)
    actual = {row["output"]["id"]: row for row in power["fermenting"]}
    vats = {v["output"]["id"]: v for k, v in recipes.items() if k.startswith("fermenting/")}
    check("Fermenting", actual, vats)
    check("Unique vat recipes", len(power["fermenting"]), len(vats))
    tags = {row[key] for row in vats.values() for key in ("left_reagent", "right_reagent")}
    check("Vat reagent tags", set(power["members"]), tags)
    for tag in tags:
        members = data.get("tags/item/" + tag.split(":")[1], {}).get("values")
        if members and tag.startswith("enderio:") and not any(x.startswith("#") for x in members):
            check(tag, set(power["members"][tag]), {names.get(k, k) for k in members})
    print("Engine fuels", len(fuels), "vat recipes", len(actual))


def check_fluids(jar, recipes):
    xp, = json.loads(jar.read("data/c/tags/fluid/experience.json"))["values"]
    tank = {}
    for path, row in recipes.items():
        if not path.startswith(("tank_empty/", "tank_fill/")):
            continue
        liquid = row["fluid"]
        kind = {"c:experience": xp}[liquid["tag"]] if "tag" in liquid else liquid["fluid"]
        check(path, row["output"]["count"], 1)
        delta = liquid["amount"] * {"empty": 1, "fill": -1}[row["mode"]]
        item = row["input"]["item"]
        if item in tank:
            raise ValueError("Multiple tank recipes for " + item)
        tank[item] = (kind, delta, row["output"]["id"])
    check("Tank recipes", TANK_RECIPES, tank)
    buckets = {"enderio:" + Path(path).stem for path in jar.namelist()
               if path.startswith("assets/enderio/models/item/") and path.endswith("_bucket.json")}
    check("Fluid buckets", set(BUCKETS.values()), buckets | {"minecraft:water_bucket", "minecraft:lava_bucket"})
    tanks = {"enderio:" + Path(path).stem for path in jar.namelist()
             if path.startswith("assets/enderio/blockstates/") and path.endswith("fluid_tank.json")}
    check("Fluid tank blocks", set(CAPACITIES), tanks)
    print("Tank tiers", len(tanks), "tank recipes", len(tank), "EIO buckets", len(buckets), "stored fluids", len(BUCKETS))


def check_conduits(data):
    conduits = {"enderio:" + k.split("/")[-1]: v for k, v in data.items() if k.startswith("enderio/conduit/")}
    check("Conduit types", set(bundle.PART_ITEMS), set(conduits))
    for i, kind in enumerate(bundle.ITEM_TIERS, 1):
        row = conduits[kind]
        check(kind, (item_transfer.TIER_BATCH[i], item_transfer.TIER_TICKS[i]),
              (row["transfer_rate"], row.get("ticks_per_cycle", 20)))
    for i, kind in enumerate(bundle.ENERGY_PARTS, 1):
        check(kind, energy.RATES[i], conduits[kind]["transfer_rate"])
    for kind, rate in fluid.RATES.items():
        check(kind, rate, conduits[kind]["transfer_rate"])
    print("Conduits", len(conduits))


def check_souls(data, vanilla):
    config_data = config("soul_binding")
    souls = SoulBindings(config_data["vials"])
    for group, entries in config_data["soul_data"].items():
        expected = {row["entity"] for k, row in data.items() if k.startswith("eio_soul/" + group + "/")}
        check(group, set(entries), expected)
    if vanilla:
        # EIO spawner data is a cross-check of known species, not a capture whitelist.
        native = set()
        for path in (vanilla / "entities").glob("*.json"):
            match = re.search(r'"identifier"\s*:\s*"([^"]+)"', path.read_text(encoding="utf8"))
            if match:
                native.add(match[1])
        known = {row["entity"] for k, row in data.items() if k.startswith("eio_soul/spawner/")}
        rules = config("soul_vial")
        check("Native species", {s.native_type for s in souls.templates.values()} - native, set())
        check("Missing EIO species", {s for s in known - set(souls.by_entity)
                                      if s in native and can_capture(s, (), rules)}, set())
    print("Vials", len(souls.templates))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    parser.add_argument("iml_zip", type=Path)
    parser.add_argument("--vanilla", type=Path, help="NetEase behavior_packs/vanilla directory")
    parser.add_argument("--source-recipes", type=Path, help="EIO generated resources/data/enderio/recipe directory")
    args = parser.parse_args()
    # The creative tab includes ungrouped registrations as well as folded variants.
    ids = set()
    for folder, kind in (("netease_items_beh", "item"), ("netease_blocks", "block")):
        for path in (PACK / folder).rglob("*.json"):
            desc = read(path)["minecraft:" + kind]["description"]
            if desc.get("category") == "enderio":
                ids.add(desc["identifier"])
    with ZipFile(args.jar) as z:
        data = {n[len("data/enderio/"):-5]: json.loads(z.read(n)) for n in z.namelist()
                if n.startswith("data/enderio/") and n.endswith(".json")}
        recipes = {k[len("recipe/"):]: row for k, row in data.items() if k.startswith("recipe/")}
        check_fluids(z, recipes)
        check_native(recipes, ids, args.iml_zip, z)
    if args.source_recipes:
        check_source(recipes, args.source_recipes)
    check_machines(recipes, data)
    check_conduits(data)
    check_power(recipes, data)
    check_souls(data, args.vanilla)


if __name__ == "__main__":
    main()
