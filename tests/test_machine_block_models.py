import json
import unittest

from pack_paths import BEHAVIOR, RESOURCES


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class MachineBlockModelTests(unittest.TestCase):
    def test_placed_and_inventory_models_resolve_each_machine_front(self):
        geometry = read_json(RESOURCES / "models/blocks/machine_cube.geo.json")["minecraft:geometry"][0]
        geometry_id = geometry["description"]["identifier"]
        faces = geometry["bones"][0]["cubes"][0]["uv"]
        terrain = read_json(RESOURCES / "textures/terrain_texture.json")["texture_data"]

        for machine in ("alloy_smelter", "stirling_generator"):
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
