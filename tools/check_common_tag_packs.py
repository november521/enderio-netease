"""Verify the MC Studio archives together. Run with --help for their order."""

import argparse
from collections import defaultdict
import json
from pathlib import PurePosixPath
from zipfile import ZipFile


EIO = "enderio:"
IRON_SAMPLE = "iml_tag_example:sample_iron_ingot"
GRAINS = EIO + "grains_of_infinity"
GRAINS_TAG = "#c:dusts/grains_of_infinity"
STONES = {"minecraft:" + name for name in (
    "stone", "andesite", "diorite", "granite", "deepslate", "tuff")}

# '#...' is a tag. Entries without '#' are exact item identifiers.
RECIPE_KEYS = {
    "void_chassis": {"I": "#c:ingots/iron", "G": GRAINS_TAG},
    "basic_capacitor": {"I": "#c:ingots/copper", "N": "#c:nuggets/gold", "G": GRAINS_TAG},
    "block_detector": {"S": "#c:stones", "R": "#c:dusts/redstone", "G": GRAINS_TAG},
    "iron_gear": {"I": "#c:ingots/iron", "N": "#c:nuggets/iron", "G": GRAINS},
    "yeta_wrench": {"I": "#c:ingots/copper", "G": GRAINS_TAG},
}


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def load_pack(path):
    tags = {}
    recipes = {}
    with ZipFile(path) as archive:
        require(archive.testzip() is None, "Damaged ZIP: " + path)
        names = [PurePosixPath(name) for name in archive.namelist()]
        manifest, = (json.loads(archive.read(str(name))) for name in names
                     if name.name == "manifest.json" and name.parts[0].startswith("behavior_pack_"))
        for name in names:
            if name.suffix != ".json":
                continue
            if name.parent.name == "netease_tags":
                tag = json.loads(archive.read(str(name)))
                if tag["type"] == "item":
                    require(tag["identifier"] not in tags, "Duplicate item tag in " + str(name))
                    tags[tag["identifier"]] = set(tag["items"])
            elif name.parent.name == "netease_recipes":
                data = json.loads(archive.read(str(name)))
                if "minecraft:recipe_shaped" in data:
                    recipe = data["minecraft:recipe_shaped"]
                    recipes[recipe["description"]["identifier"]] = recipe
    return manifest, tags, recipes


def merged_tags(*contributions):
    merged = defaultdict(set)
    for tags in contributions:
        for name, members in tags.items():
            merged[name].update(members)
    return dict(merged)


def expand(tags, name, chain=()):
    require(name in tags, "Unresolved tag: " + name)
    require(name not in chain, "Cyclic tag: " + " -> ".join(chain + (name,)))
    members = set()
    for entry in tags[name]:
        if entry.startswith("#"):
            members.update(expand(tags, entry[1:], chain + (name,)))
        else:
            members.add(entry)
    return members


def validate(iml_path, eio_path, extension_path):
    iml, iml_tags, _ = load_pack(iml_path)
    eio, eio_tags, recipes = load_pack(eio_path)
    extension, extra_tags, extra_recipes = load_pack(extension_path)
    dependency = {key: iml["header"][key] for key in ("uuid", "version")}
    for pack in (eio, extension):
        require(dependency in pack["dependencies"], "IML dependency mismatch: " + pack["header"]["name"])
    require(iml_tags["c:stones"] == STONES, "Unexpected c:stones baseline")
    require("c:stones" not in eio_tags and "enderio:stones" not in eio_tags,
            "Stone membership belongs in IML")

    base = merged_tags(iml_tags, eio_tags)
    for name, expected in RECIPE_KEYS.items():
        recipe = recipes[EIO + "craft_" + name]
        require(recipe["result"] == {"item": EIO + name, "count": 1}, name + ": result")
        keys = {key: {"tag": value[1:]} if value.startswith("#") else {"item": value}
                for key, value in expected.items()}
        require(recipe["key"] == keys, name + ": key mismatch")
        for ingredient in keys.values():
            if "tag" in ingredient:
                require(expand(base, ingredient["tag"]), name + ": empty ingredient")
    require(GRAINS in expand(base, "c:dusts"), "Infinity grains missing from c:dusts")
    require(extra_tags == {"c:ingots/iron": {IRON_SAMPLE}}, "Unexpected third-party tag contributions")
    require(extra_recipes["iml_tag_example:make_sample"]["key"]["I"] == {"tag": "c:ingots"},
            "Extension acceptance recipe must exercise the parent tag")
    with_extension = merged_tags(base, extra_tags)
    for tag in ("c:ingots/iron", "c:ingots"):
        require(IRON_SAMPLE not in expand(base, tag), "Sample leaked into base packs: " + tag)
        require(IRON_SAMPLE in expand(with_extension, tag), "Missing third-party sample: " + tag)
    print("Verified five EIO recipes, IML dependencies, stone membership, "
          "infinity dust and third-party iron tag contributions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iml_zip")
    parser.add_argument("eio_zip")
    parser.add_argument("extension_zip")
    args = parser.parse_args()
    validate(args.iml_zip, args.eio_zip, args.extension_zip)
