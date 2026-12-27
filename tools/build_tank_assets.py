"""Compile the project's 8.2.14-beta jar resources into tank and fluid pack assets."""
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from PIL import Image

from model_json import block_file, read, write


ROOT = Path(__file__).resolve().parents[1]
BP = ROOT / "behavior_pack_enderio"
RP = ROOT / "resource_pack_enderio"
BLOCKS = RP / "textures/blocks"
ITEMS = RP / "textures/items"
PREFIX = "assets/enderio/"
TILES = ("#tank", "#top", "#bottom")

sys.path.insert(0, str(BP))
from EnderIOScripts.fluids import BUCKETS, LIGHTS, TYPES


def sprite(jar, key):
    return Image.open(BytesIO(jar.read(PREFIX + "textures/block/" + key + ".png"))).convert("RGBA")


def tank_cube(element):
    # Java's local X points east, block geometry's X points west. Use atlas
    # quadrants for the quarter turns so the entity preview can share the UVs.
    a, b = element["from"], element["to"]
    assert not element.get("rotation", {}).get("angle")
    cube = dict(origin=[8 - b[0], a[1], a[2] - 8], size=[y - x for x, y in zip(a, b)], uv={})
    for face, material in element["faces"].items():
        u, v, right, bottom = material["uv"]
        turns = material.get("rotation", 0) // 90
        if face in ("up", "down"):
            turns = (turns + 2) % 4
        for _ in range(turns):
            u, v, right, bottom = 16 - bottom, u, 16 - v, right
        offset = TILES.index(material["texture"]) * 16
        cube["uv"][face] = {"uv": [u + offset, v + turns * 16], "uv_size": [right - u, bottom - v]}
    return cube


def bake_tanks(jar):
    def body(key):
        return json.loads(jar.read(PREFIX + "models/block/" + key + "_body.json"))

    base = body("fluid_tank")
    cubes = [tank_cube(e) for e in base["elements"]]
    # Draw the liquid behind the frame and the face overlays in the IO panel.
    # The normal IO camera animation recentres the block_origin bone.
    actor = read(RP / "entity/fluid_tank_model.entity.json")["minecraft:client_entity"]["description"]
    faces, liquid = actor["render_controllers"][:-1], actor["render_controllers"][-1]
    assert "controller.render.enderio.tank_liquid" in liquid
    for name in ("fluid_tank", "pressurized_fluid_tank"):
        path = block_file(BP, name)
        definition = read(path)
        block = definition["minecraft:block"]
        levels = sorted(set(LIGHTS.values()))
        block["description"].setdefault("states", {})["enderio:light"] = [0] + levels
        block["components"]["minecraft:light_emission"] = 0
        block["permutations"] = [p for p in block["permutations"] if "enderio:light" not in p["condition"]]
        for level in levels:
            block["permutations"].append({"condition": "query.block_state('enderio:light') == " + str(level),
                                          "components": {"minecraft:light_emission": level}})
        write(path, definition)
        materials = body(name)["textures"]
        atlas = Image.new("RGBA", (64, 64))
        for i, tile in enumerate(TILES):
            texture = sprite(jar, materials[tile[1:]].split("/")[-1])
            assert texture.size == (16, 16)
            for turn in range(4):
                atlas.paste(texture.rotate(-90 * turn), (16 * i, 16 * turn))
        atlas.save(BLOCKS / (name + ".png"))
        preview = dict(identifier="enderio:" + name + "_io_preview",
                       materials=dict(default="enderio_io_preview_solid", liquid="enderio_io_preview_liquid"),
                       textures=dict(actor["textures"], default="textures/blocks/" + name),
                       geometry=dict(actor["geometry"], default="geometry.enderio.tank_io_body"),
                       animations=dict(actor["animations"], view="animation.enderio.io_view"),
                       scripts=dict(animate=["view", "level"]),
                       render_controllers=[liquid, "controller.render.enderio.io_body"] + faces)
        write(RP / "entity" / (name + "_io_preview.entity.json"),
              {"format_version": "1.10.0", "minecraft:client_entity": {"description": preview}})
    for folder, name, bone, version in (("blocks", "fluid_tank", "root", "1.21.0"),
                                        ("entity", "tank_io_body", "body", "1.12.0")):
        desc = dict(identifier="geometry.enderio." + name, texture_width=64, texture_height=64)
        if folder == "entity":
            desc.update(visible_bounds_width=2, visible_bounds_height=2, visible_bounds_offset=[0, 0.5, 0])
        model = dict(description=desc, bones=[dict(name=bone, pivot=[0, 8, 0], cubes=cubes)])
        write(RP / "models" / folder / (name + ".geo.json"),
              {"format_version": version, "minecraft:geometry": [model]})
    (RP / "textures/ui/enderio/tank").mkdir(parents=True, exist_ok=True)
    (RP / "textures/ui/enderio/tank/background.png").write_bytes(jar.read(PREFIX + "textures/gui/screen/tank.png"))
    sprite(jar, "dark_steel_bars").save(BLOCKS / "dark_steel_bars.png")
    (ITEMS / "nutritious_stick.png").write_bytes(jar.read(PREFIX + "textures/item/nutritious_stick.png"))


def fluid_pair(jar, name, light, blocks, atlas, animations):
    """Bake native world liquids. Keep the undyed first frame for tanks and menus."""
    source = "enderio:fluid_" + name + "_still"
    flowing = source.replace(":", ":flowing_")
    still, moving = (sprite(jar, name + suffix) for suffix in ("_still", "_flowing"))
    frame = still.crop((0, 0, 16, 16))
    frame.save(BLOCKS / (name + "_still.png"))

    # NetEase multiplies the world texture by the liquid colour. Split the
    # Java RGBA into a per-liquid tint and normalised frames, avoiding a second tint.
    tint = [max(a[1], b[1]) for a, b in zip(still.getextrema(), moving.getextrema())]
    lut = [round(255 * pixel / peak) if 0 < peak and pixel <= peak else 0
           for peak in tint for pixel in range(256)]
    for ident, sheet, suffix, base in ((source, still, "_still", "liquid"),
                                       (flowing, moving, "_flowing", "flowing_liquid")):
        key = name + suffix
        assert sheet.width in (16, 32) and sheet.height % sheet.width == 0
        if ident == flowing and sheet.width == 16:
            # XP juice ships a 16px moving strip. Quad sampling needs 32px tiles.
            sheet = sheet.resize((32, sheet.height * 2), Image.Resampling.NEAREST)
        path = "textures/blocks/" + key + "_frames"
        sheet.point(lut).save(RP / (path + ".png"))
        meta = json.loads(jar.read(PREFIX + "textures/block/" + key + ".png.mcmeta"))["animation"]
        atlas[ident] = {"textures": path}
        animation = dict(flipbook_texture=path, atlas_tile=ident, ticks_per_frame=meta.get("frametime", 1))
        if ident == flowing:
            atlas[ident]["quad"] = 1
            animation["replicate"] = 2
        animations.append(animation)
        # Both block IDs use the same surface and moving sides. Without
        # blockshape the client draws a full cube at every liquid depth.
        blocks[ident] = dict(textures=dict(up=source, down=source, side=flowing),
                             blockshape="water", sound="water")
        # Keep the engine's water spread distance and delay.
        params = dict(liquid_color=tint, bucket_name=BUCKETS[source])
        components = {"netease:liquid": params}
        if light:
            components["minecraft:block_light_emission"] = light / 15.0
        if name == "fire_water":
            params["spread_fire"] = True
            components["netease:random_tick"] = {"enable": True, "tick_to_script": True}
        block = dict(description=dict(identifier=ident, base_block=base, category="none"), components=components)
        write(BP / "netease_blocks" / (ident.split(":")[1] + ".json"),
              {"format_version": "1.16.0", "minecraft:block": block})
    return frame


def bake_fluids(jar, minecraft, neoforge):
    # Compile the two layers referenced by neoforge:item/bucket. Never use
    # a previously baked bucket as input, even for the first two fluids.
    model = json.loads(neoforge.read("assets/neoforge/models/item/bucket.json"))
    assert model["textures"] == {"base": "item/bucket", "fluid": "neoforge:item/mask/bucket_fluid"}
    bucket = Image.open(BytesIO(minecraft.read("assets/minecraft/textures/item/bucket.png"))).convert("RGBA")
    mask = Image.open(BytesIO(neoforge.read("assets/neoforge/textures/item/mask/bucket_fluid.png")))
    mask = mask.convert("RGBA").getchannel("A")
    blocks = read(RP / "blocks.json")
    terrain = read(RP / "textures/terrain_texture.json")
    flipbook = RP / "textures/flipbook_textures.json"
    tiles = {tile for source in BUCKETS if source.startswith("enderio:")
             for tile in (source, source.replace(":", ":flowing_"))}
    animations = [row for row in read(flipbook) if row["atlas_tile"] not in tiles]
    for name, _, light in TYPES:
        if name in ("water", "lava"):
            continue
        frame = fluid_pair(jar, name, light, blocks, terrain["texture_data"], animations)
        model = json.loads(jar.read(PREFIX + "models/item/" + name + "_bucket.json"))
        assert model["parent"] == "neoforge:item/bucket" and model["fluid"] == "enderio:fluid_" + name + "_still"
        icon = Image.composite(Image.alpha_composite(bucket, frame), bucket, mask)
        icon.save(ITEMS / (name + "_bucket.png"))
    write(RP / "blocks.json", blocks)
    write(RP / "textures/terrain_texture.json", terrain)
    write(flipbook, animations)
    Image.new("RGBA", (16, 16), (146, 165, 173, 255)).save(BLOCKS / "tank_unknown.png")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("Usage: build_tank_assets.py EnderIO.jar Minecraft-client.jar NeoForge-universal.jar")
    with ZipFile(sys.argv[1]) as source, ZipFile(sys.argv[2]) as minecraft, ZipFile(sys.argv[3]) as neoforge:
        bake_tanks(source)
        bake_fluids(source, minecraft, neoforge)
