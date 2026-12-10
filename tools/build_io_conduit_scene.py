"""Build the six GUI instances from the actual conduit models and render controllers."""
import json
from copy import deepcopy
from pathlib import Path
import sys

from model_json import read, write

ROOT = Path(__file__).resolve().parents[1]
RESOURCE = ROOT / "resource_pack_enderio"
sys.path.insert(0, str(ROOT / "behavior_pack_enderio"))
from EnderIOScripts.block_faces import FACES, OFFSETS


def translate_geometry(original, face, offset):
    geometry = deepcopy(original)
    desc = geometry["description"]
    desc.update(identifier=desc["identifier"] + "_io_" + face, visible_bounds_width=4,
                visible_bounds_height=4, visible_bounds_offset=[0, 0.5, 0])
    # Authored actor X is west. All six slots use the same axes as the centre actor.
    delta = (-16 * offset[0], 16 * offset[1], 16 * offset[2])
    for bone in geometry["bones"]:
        for element in [bone] + bone.get("cubes", []):
            for key in ("origin", "pivot"):
                if key in element:
                    element[key] = [a + b for a, b in zip(element[key], delta)]
    return geometry


def main():
    source = read(RESOURCE / "entity/conduit_port_visual.entity.json")["minecraft:client_entity"]["description"]
    original = read(RESOURCE / "render_controllers/conduit_ports.json")["render_controllers"]
    models = {}
    for path in ("models/entity/conduit_port_visual.geo.json", "models/blocks/conduit_bundle.geo.json"):
        models.update((m["description"]["identifier"], m) for m in read(RESOURCE / path)["minecraft:geometry"])
    actor = dict(identifier="enderio:io_neighbors", materials={"default": "enderio_io_ghost"},
                 textures=source["textures"], geometry={"default": "geometry.enderio.io_scene_origin"},
                 render_controllers=["controller.render.default"])
    geometry = [{"description": {"identifier": actor["geometry"]["default"], "texture_width": 16,
                                  "texture_height": 16, "visible_bounds_width": 4, "visible_bounds_height": 4,
                                  "visible_bounds_offset": [0, 0.5, 0]}, "bones": [{"name": "origin"}]}]
    controllers = {}
    for face, offset in zip(FACES, OFFSETS):
        for alias, model_id in source["geometry"].items():
            model = translate_geometry(models[model_id], face, offset)
            geometry.append(model)
            actor["geometry"][face + "_" + alias] = model["description"]["identifier"]
        for link in source["render_controllers"]:
            name, condition = next(iter(link.items()))
            key = name + "_io_" + face
            # Reuse the world's part masks, arrow colour selection, UVs and animation.
            prefix = "variable.eio_" + face + "_"
            controller = json.loads(json.dumps(original[name]).replace("variable.enderio_", prefix))
            controller["geometry"] = controller["geometry"].replace("Geometry.", "Geometry." + face + "_")
            controller["color"] = {"r": 1, "g": 1, "b": 1, "a": "variable.eio_alpha"}
            controllers[key] = controller
            condition = condition.replace("variable.enderio_", prefix)
            occupied = "(" + prefix + "preview ?? 0.0)"
            actor["render_controllers"].append({key: occupied if condition == prefix + "preview"
                                               else occupied + " && (" + condition + ")"})
    write(RESOURCE / "entity/io_neighbors.entity.json",
         {"format_version": "1.10.0", "minecraft:client_entity": {"description": actor}})
    write(RESOURCE / "models/entity/io_neighbors.geo.json", {"format_version": "1.21.0", "minecraft:geometry": geometry})
    write(RESOURCE / "render_controllers/io_neighbors.json", {"format_version": "1.8.0", "render_controllers": controllers})


if __name__ == "__main__":
    main()
