"""Convert the original EIO endpoint models into a client-side overlay."""
from copy import deepcopy
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESOURCE = ROOT / "resource_pack_enderio"
BASE = RESOURCE / "models/blocks/conduit_bundle.geo.json"
ATLAS_WIDTH = 256
TILE_SIZE = 64
CONNECTOR_TEXTURE_SIZE = 32
CONNECTOR_PIXELS_PER_UNIT = 8
IO_MODES = ("insert", "extract", "both")
TEXTURES = (
    "conduit_connector", "item_conduit_in", "item_conduit_out",
    "item_conduit_in_out_out", "item_conduit_in_out_in",
)
DIRECTIONS = {
    "down": (0, -1, 0), "up": (0, 1, 0), "north": (0, 0, -1),
    "south": (0, 0, 1), "west": (-1, 0, 0), "east": (1, 0, 0),
}
UV_AXES = {
    "down": ((1, 0, 0), (0, 0, -1)), "up": ((1, 0, 0), (0, 0, 1)),
    "north": ((-1, 0, 0), (0, -1, 0)), "south": ((1, 0, 0), (0, -1, 0)),
    "west": ((0, 0, 1), (0, -1, 0)), "east": ((0, 0, -1), (0, -1, 0)),
}


def rotate(face, point):
    x, y, z = point
    return {
        "down": (x, y, z), "up": (-x, -y, z), "north": (x, -z, y),
        "south": (x, z, -y), "west": (y, -x, z), "east": (-y, x, z),
    }[face]


def rotated_rect(bounds, turns, texture_size):
    left, top, right, bottom = bounds
    for _ in range(turns):
        left, top, right, bottom = texture_size - bottom, left, texture_size - top, right
    return left, top, right - left, bottom - top


def connector_uv(bounds, turns):
    pixels = [coordinate * CONNECTOR_TEXTURE_SIZE / 16 for coordinate in bounds]
    left, top, width, height = rotated_rect(pixels, turns, CONNECTOR_TEXTURE_SIZE)
    return {"uv": [TILE_SIZE + (turns % 2) * CONNECTOR_TEXTURE_SIZE + left,
                   (turns // 2) * CONNECTOR_TEXTURE_SIZE + top], "uv_size": [width, height]}


def arrow_uv(element, mode, turns):
    # Slots 2 through 13 are the three groups of four pre-rotated connector sides.
    index = 2 + 4 * IO_MODES.index(mode) + turns
    columns = ATLAS_WIDTH // TILE_SIZE
    width, height = (round((element["to"][axis] - element["from"][axis]) * CONNECTOR_PIXELS_PER_UNIT)
                     for axis in (0, 1))
    if turns % 2:
        width, height = height, width
    return {"uv": [(index % columns) * TILE_SIZE, (index // columns) * TILE_SIZE], "uv_size": [width, height]}


def cube(element, side, mode=None):
    endpoints = [rotate(side, [coordinate - 8 for coordinate in element[key]]) for key in ("from", "to")]
    points = [(-x - 8, y + 8, z + 8) for x, y, z in endpoints]
    origin = [round(min(values), 5) for values in zip(*points)]
    size = [round(abs(first - second), 5) for first, second in zip(*points)]
    faces = {}
    for name, java_uv in element["faces"].items():
        normal = rotate(side, DIRECTIONS[name])
        direction = next(face for face, vector in DIRECTIONS.items() if vector == normal)
        u_axis, v_axis = UV_AXES[direction]
        new_u = rotate(side, UV_AXES[name][0])
        turns = (u_axis, v_axis, tuple(-x for x in u_axis), tuple(-x for x in v_axis)).index(new_u)
        # Positive UV dimensions on a Bedrock top/bottom face use the opposite corner.
        if direction in ("down", "up"):
            turns = (turns + 2) % 4
        if mode is not None and name not in ("down", "up"):
            faces[direction] = arrow_uv(element, mode, turns)
        else:
            faces[direction] = connector_uv(java_uv["uv"], turns)
    return {"origin": origin, "size": size, "uv": faces}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2)
    content = re.sub(r"\[\n\s*(-?\d+(?:\.\d+)?(?:,\n\s*-?\d+(?:\.\d+)?)+)\n\s*\]",
                     lambda match: "[" + " ".join(match[1].split()) + "]", content)
    path.write_text(content + "\n", encoding="utf-8")


def block_entity_origin(origin):
    # The block geometry is horizontally centered, but the block entity starts at the block corner.
    x, y, z = origin
    return [x - 8, y, z + 8]


def overlay_arm(source):
    result = deepcopy(source)
    result["origin"] = block_entity_origin(result["origin"])
    for face in result["uv"].values():
        face.pop("material_instance", None)
    return result


def hit_box(cube):
    x, y, z = cube["origin"]
    w, h, d = cube["size"]
    return ((-(x + w) / 16, y / 16, z / 16), (-x / 16, (y + h) / 16, (z + d) / 16))


def write_netease_base(world):
    # The documented client_entity setup can use a native model for its base geometry.
    bones = deepcopy(world["bones"])
    for index, bone in enumerate(bones):
        if index:
            bone["enable"] = "query.is_connect(%d)" % (index - 1)
        for box in bone["cubes"]:
            box["origin"] = block_entity_origin(box["origin"])
            for face in box["uv"].values():
                face["texture"] = 0
                if "uv_rotation" in face:
                    face["rot"] = face.pop("uv_rotation")
    write(RESOURCE / "models/netease_block/conduit_bundle_base.json", {
        "format_version": "1.13.0",
        "netease:block_geometry": {
            "description": {"identifier": "enderio:conduit_bundle_base", "textures": ["enderio:conduit_bundle"],
                            "use_ao": True, "textures_descriptions": [{"width": 64, "length": 64}]},
            "bones": bones,
        },
    })


def main(upstream):
    definition = ROOT / "behavior_pack_enderio/netease_blocks/conduit_bundle.json"
    geometry = read(BASE)
    world = geometry["minecraft:geometry"][0]
    world["bones"] = [bone for bone in world["bones"] if not bone["name"].startswith("port_")]
    write_netease_base(world)
    block_file = read(definition)
    block = block_file["minecraft:block"]
    visibility = block["components"]["minecraft:geometry"]["bone_visibility"]
    visibility.clear()
    plate_elements = read(upstream / "models/block/conduit_connector.json")["elements"]
    connector = read(upstream / "models/block/conduit_connection_box.json")["elements"][0]
    atlas = RESOURCE / "textures/terrain_texture.json"
    terrain = read(atlas)
    materials = block["components"]["minecraft:material_instances"]
    for texture in TEXTURES:
        materials.pop(texture, None)
        terrain["texture_data"].pop("enderio:" + texture, None)
    overlay, overlay_visibility, port_boxes = [], [], []
    arms = {bone["name"]: bone for bone in world["bones"]}
    for index, side in enumerate(DIRECTIONS):
        key = "enderio:connected_" + side
        block["description"]["states"][key] = [0, 1]
        visibility["arm_" + side] = "query.block_state('%s') == 1" % key
        mode_value = "math.mod(math.floor(variable.enderio_ports / %.1f), 4.0)" % (4 ** index)
        plate = "port_" + side + "_plate"
        cubes = [cube(element, side) for element in plate_elements]
        port_boxes.append(tuple(hit_box(box) for box in cubes + [cube(connector, side)]))
        cubes.extend(overlay_arm(arm) for arm in arms["arm_" + side]["cubes"])
        overlay.append({"name": plate, "pivot": [0, 0, 0], "cubes": cubes})
        overlay_visibility.append({plate: mode_value + " > 0.0"})
        for value, mode in enumerate(IO_MODES, 1):
            bone = "port_" + side + "_" + mode
            overlay.append({"name": bone, "pivot": [0, 0, 0], "cubes": [cube(connector, side, mode)]})
            overlay_visibility.append({bone: mode_value + " == %d.0" % value})
    model = {
        "description": {"identifier": "geometry.enderio.conduit_ports", "texture_width": ATLAS_WIDTH,
                        "texture_height": 256, "visible_bounds_width": 2, "visible_bounds_height": 2,
                        "visible_bounds_offset": [0, 0.5, 0]},
        "bones": overlay,
    }
    write(RESOURCE / "models/entity/conduit_ports.geo.json", {"format_version": "1.21.0", "minecraft:geometry": [model]})
    write(RESOURCE / "entity/conduit_ports.entity.json", {
        "format_version": "1.10.0",
        "minecraft:client_entity": {"description": {
            "identifier": "enderio:conduit_ports",
            "materials": {"default": "entity_alphatest"},
            "textures": {"default": "textures/entity/enderio_conduit_ports"},
            "geometry": {"default": "geometry.enderio.conduit_ports"},
            "scripts": {"initialize": ["variable.enderio_ports = 0.0;"]},
            "render_controllers": ["controller.render.enderio.conduit_ports"],
        }},
    })
    write(RESOURCE / "render_controllers/conduit_ports.json", {
        "format_version": "1.8.0",
        "render_controllers": {"controller.render.enderio.conduit_ports": {
            "geometry": "Geometry.default", "materials": [{"*": "Material.default"}], "textures": ["Texture.default"],
            "part_visibility": overlay_visibility,
        }},
    })
    boxes_file = ROOT / "behavior_pack_enderio/EnderIOScripts/conduits/port_boxes.py"
    box_lines = ["# Generated by tools/convert_port_models.py from the EIO connector geometry.", "PORT_BOXES = ("]
    for side, boxes in zip(DIRECTIONS, port_boxes):
        box_lines.extend(["    (  # " + side] + ["        " + repr(box) + "," for box in boxes] + ["    ),"])
    boxes_file.write_text("\n".join(box_lines + [")", ""]), encoding="utf-8")
    write(BASE, geometry)
    write(definition, block_file)
    write(atlas, terrain)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
