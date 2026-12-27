"""Bake the placed block's material instances into a single paper-doll texture."""
import json
from pathlib import Path

from PIL import Image

from model_json import block_file


ROOT = Path(__file__).resolve().parents[1]
RESOURCE = ROOT / "resource_pack_enderio"
FACES = ("down", "up", "north", "south", "west", "east")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def bake(machine, atlas_name):
    block = read(block_file(ROOT / "behavior_pack_enderio", machine))["minecraft:block"]
    geometry = read(RESOURCE / "models/blocks/machine_cube.geo.json")["minecraft:geometry"][0]
    terrain = read(RESOURCE / "textures/terrain_texture.json")["texture_data"]
    idle = block["components"]["minecraft:material_instances"]
    active = next((p["components"]["minecraft:material_instances"] for p in block["permutations"]
                  if "minecraft:material_instances" in p["components"]), idle)
    cube = geometry["bones"][0]["cubes"][0]
    desc = geometry["description"]
    images = {}
    for key in {m["texture"] for materials in (idle, active) for m in materials.values()}:
        with Image.open(RESOURCE / (terrain[key]["textures"] + ".png")) as image:
            images[key] = image.convert("RGBA")
    tile = max(image.width for image in images.values())
    atlas = Image.new("RGBA", (tile * 4, tile * 4))
    for index, face in enumerate(FACES):
        uv = cube["uv"][face]
        material = uv.pop("material_instance", "*")
        x, y = index % 4 * tile, index // 4 * tile
        for frame, materials in enumerate((idle, active)):
            image = images[materials[material]["texture"]]
            atlas.paste(image.resize((tile, tile), Image.Resampling.NEAREST),
                        (x, y + frame * 2 * tile))
        u_scale, v_scale = tile / desc["texture_width"], tile / desc["texture_height"]
        u, v = uv["uv"]
        w, h = uv["uv_size"]
        uv.update(uv=[x + u * u_scale, y + v * v_scale], uv_size=[w * u_scale, h * v_scale])
    desc.update(identifier="geometry.enderio.stirling_io_body", texture_width=atlas.width,
                texture_height=atlas.height, visible_bounds_width=2, visible_bounds_height=2,
                visible_bounds_offset=[0, 0.5, 0])
    geometry["bones"][0].update(name="body", pivot=[0, 8, 0])
    atlas.save(RESOURCE / "textures/entity" / (atlas_name + ".png"))
    if machine != "stirling_generator":
        return  # The machines share the same cube, UV layout and preview animation.
    data = {"format_version": "1.12.0", "minecraft:geometry": [geometry]}
    (RESOURCE / "models/entity/stirling_io_body.geo.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    bake("stirling_generator", "stirling_io_body")
    bake("alloy_smelter", "alloy_io_body")
    bake("sag_mill", "sag_mill_io_body")
    bake("slice_and_splice", "slice_and_splice_io_body")
    bake("soul_binder", "soul_binder_io_body")
    bake("soul_engine", "soul_engine_io_body")
    bake("vat", "vat_io_body")
