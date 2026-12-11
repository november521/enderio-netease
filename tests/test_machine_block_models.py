import json
import unittest

from PIL import Image

from pack_paths import BEHAVIOR, RESOURCES


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class MachineBlockModelTests(unittest.TestCase):
    def test_placed_and_inventory_models_resolve_each_machine_front(self):
        geometry = read_json(RESOURCES / "models/blocks/machine_cube.geo.json")["minecraft:geometry"][0]
        geometry_id = geometry["description"]["identifier"]
        faces = geometry["bones"][0]["cubes"][0]["uv"]
        terrain = read_json(RESOURCES / "textures/terrain_texture.json")["texture_data"]

        for machine in ("alloy_smelter", "stirling_generator", "sag_mill", "slice_and_splice"):
            with self.subTest(machine=machine):
                block = read_json(BEHAVIOR / "netease_blocks" / (machine + ".json"))["minecraft:block"]
                components = block["components"]
                item = components["minecraft:item_visual"]
                self.assertEqual(components["minecraft:geometry"]["identifier"], geometry_id)
                self.assertEqual(item["geometry"], geometry_id)
                materials = components["minecraft:material_instances"]
                self.assertEqual(item["material_instances"], materials)
                front = materials[faces["south"]["material_instance"]]["texture"]
                self.assertEqual(front, "enderio:" + machine + "_front")
                for face in faces.values():
                    texture = materials[face.get("material_instance", "*")]["texture"]
                    path = RESOURCES / (terrain[texture]["textures"] + ".png")
                    self.assertTrue(path.is_file(), path)

    def test_slice_and_splice_preview_matches_both_fronts_and_the_soul_casing(self):
        block = read_json(BEHAVIOR / "netease_blocks/slice_and_splice.json")["minecraft:block"]
        idle = block["components"]["minecraft:material_instances"]
        active = next(p["components"]["minecraft:material_instances"] for p in block["permutations"]
                      if "minecraft:material_instances" in p["components"])
        preview = read_json(RESOURCES / "entity/slice_and_splice_io_preview.entity.json")
        texture = preview["minecraft:client_entity"]["description"]["textures"]["default"]
        terrain = read_json(RESOURCES / "textures/terrain_texture.json")["texture_data"]
        with Image.open(RESOURCES / (texture + ".png")) as atlas:
            tile = atlas.width // 4
            for frame, materials in enumerate((idle, active)):
                front = "slice_and_splice_front" + ("_active" if frame else "")
                faces = (("bottom", "soul_machine_bottom"), ("top", "soul_machine_top"),
                         ("back", "soul_machine_back"), ("front", front), ("*", "soul_machine_side"),
                         ("*", "soul_machine_side"))
                for index, (face, expected) in enumerate(faces):
                    key = materials[face]["texture"]
                    self.assertEqual(key, "enderio:" + expected)
                    x, y = (index % 4) * tile, (index // 4 + frame * 2) * tile
                    with Image.open(RESOURCES / (terrain[key]["textures"] + ".png")) as source:
                        self.assertEqual(atlas.crop((x, y, x + tile, y + tile)).tobytes(),
                                         source.convert("RGBA").tobytes())
