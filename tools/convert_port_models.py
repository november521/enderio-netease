"""Convert the original EIO connector and arm models into client render resources."""
from copy import deepcopy
import sys
from pathlib import Path

from model_json import read, write


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "behavior_pack_enderio"))
from EnderIOScripts.conduits.item_config import CHANNELS
from EnderIOScripts.conduits.port_views import (
    ARMS_VARIABLE, EXTRACT_COLOR_VARIABLE, INSERT_COLOR_VARIABLE, PORT_ACTOR_ID, PORT_ACTOR_QUERIES, PORT_RENDER_VARIABLES,
    PORT_VARIABLE,
)

RESOURCE = ROOT / "resource_pack_enderio"
ATLAS_WIDTH = 256
TILE_SIZE = 64
CONNECTOR_TEXTURE_SIZE = 32
ARROW_ATLAS_WIDTH = 128
ARROW_TILE_SIZE = 32
ARROW_SPRITE_SIZE = 24
ARROW_DEPTH = 0.04
PORT_VISIBLE_BOUNDS = {
    "visible_bounds_width": 2,
    "visible_bounds_height": 2,
    "visible_bounds_offset": [0, 0.5, 0],
}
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


def cube(element, side, arrow_row=None):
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
        if arrow_row is not None:
            faces[direction] = {"uv": [turns * ARROW_TILE_SIZE, arrow_row * ARROW_TILE_SIZE],
                                "uv_size": [ARROW_SPRITE_SIZE, ARROW_SPRITE_SIZE]}
        else:
            faces[direction] = connector_uv(java_uv["uv"], turns)
    return {"origin": origin, "size": size, "uv": faces}


def arrow_cube(element, side, row):
    # Keep the original decal projected onto the connector side. Give the rendered face
    # a visible depth separation so the body and arrow do not compete at the same depth.
    offset = deepcopy(element)
    face, = offset["faces"]
    for axis, normal in enumerate(DIRECTIONS[face]):
        if normal < 0:
            offset["from"][axis] -= ARROW_DEPTH
        elif normal > 0:
            offset["to"][axis] += ARROW_DEPTH
    return cube(offset, side, row)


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


def centered_actor_geometry(models):
    centered = deepcopy(models)
    names = {}
    for model in centered:
        description = model["description"]
        name = description["identifier"]
        description["identifier"] = names[name] = name + "_visual"
        for bone in model["bones"]:
            # Local actors are placed at the center of the host block's floor.
            for box in bone["cubes"]:
                x, y, z = box["origin"]
                box["origin"] = [round(x + 8, 5), y, round(z - 8, 5)]
    return centered, names


def main(upstream):
    plate_elements = read(upstream / "models/block/conduit_connector.json")["elements"]
    connector = read(upstream / "models/block/conduit_connection_box.json")["elements"][0]
    overlay, overlay_visibility, port_boxes = [], [], []
    arrow_models = {
        name: read(upstream / ("models/block/io/" + name + ".json"))["elements"]
        for name in ("input", "output", "in_out")
    }
    arrows = (
        ("insert", INSERT_COLOR_VARIABLE, 1, arrow_models["input"],
         [element for element in arrow_models["in_out"] if next(iter(element["faces"].values()))["tintindex"] == 1], 2),
        ("extract", EXTRACT_COLOR_VARIABLE, 2, arrow_models["output"],
         [element for element in arrow_models["in_out"] if next(iter(element["faces"].values()))["tintindex"] == 0], 3),
    )
    geometry_ids = {"default": "geometry.enderio.conduit_ports", "arms": "geometry.enderio.conduit_arms"}
    flipbook = next(entry for entry in read(RESOURCE / "textures/flipbook_textures.json")
                    if entry["atlas_tile"] == "enderio:conduit_bundle")
    frame_aliases = {frame: "arm_frame_%02d" % frame for frame in flipbook["frames"]}
    texture_ids = {"default": "textures/entity/enderio_conduit_ports",
                   frame_aliases[0]: "textures/blocks/conduit_bundle"}
    texture_ids.update({alias: "textures/entity/conduit_arms/%02d" % frame
                        for frame, alias in frame_aliases.items() if frame})
    texture_ids.update({color: "textures/entity/conduit_arrows/" + color for color in CHANNELS})
    base_controller = "controller.render.enderio.conduit_ports"
    controller_links = [{base_controller: PORT_VARIABLE + " > 0.0"}]
    controllers = {base_controller: {
        "geometry": "Geometry.default", "materials": [{"*": "Material.default"}], "textures": ["Texture.default"],
        "part_visibility": overlay_visibility,
    }}
    arrow_geometries = []
    arms = read(ROOT / "tools/conduit_arms.json")
    arm_model = {
        "description": {"identifier": geometry_ids["arms"], "texture_width": TILE_SIZE, "texture_height": TILE_SIZE,
                        **PORT_VISIBLE_BOUNDS},
        "bones": [dict(bone, cubes=[overlay_arm(box) for box in bone["cubes"]]) for bone in arms],
    }
    arms_by_name = {bone["name"]: bone for bone in arm_model["bones"]}
    arm_controller = "controller.render.enderio.conduit_arms"
    controller_links.append({arm_controller: ARMS_VARIABLE + " > 0.0"})
    cycle = len(flipbook["frames"])
    phase = "math.mod(math.floor(query.time_stamp / %.1f), %.1f)" % (flipbook["ticks_per_frame"], cycle)
    controllers[arm_controller] = {
        "geometry": "Geometry.arms",
        "materials": [{"*": "Material.default"}],
        "arrays": {"textures": {"Array.arm_frames": ["Texture." + frame_aliases[frame]
                                                    for frame in flipbook["frames"]]}},
        "textures": ["Array.arm_frames[" + phase + "]"],
        "part_visibility": [
            {"arm_" + side: "math.mod(math.floor(%s / %.1f), 2.0) > 0.0" % (ARMS_VARIABLE, 1 << index)}
            for index, side in enumerate(DIRECTIONS)
        ],
    }
    for index, side in enumerate(DIRECTIONS):
        mode_value = "math.mod(math.floor(%s / %.1f), 4.0)" % (PORT_VARIABLE, 4 ** index)
        plate = "port_" + side + "_plate"
        cubes = [cube(element, side) for element in plate_elements]
        port_boxes.append(tuple(hit_box(box) for box in cubes + [cube(connector, side)]))
        cubes.extend(deepcopy(arms_by_name["arm_" + side]["cubes"]))
        overlay.append({"name": plate, "pivot": [0, 0, 0], "cubes": cubes})
        overlay_visibility.append({plate: mode_value + " > 0.0"})
        body = "port_" + side + "_connector"
        overlay.append({"name": body, "pivot": [0, 0, 0], "cubes": [cube(connector, side)]})
        overlay_visibility.append({body: mode_value + " > 0.0"})
        for direction, variable, mode, single, dual, dual_row in arrows:
            name = side + "_" + direction
            geometry_ids[name] = "geometry.enderio.conduit_arrow_" + name
            arrow_geometries.append({
                "description": {"identifier": geometry_ids[name], "texture_width": ARROW_ATLAS_WIDTH,
                                "texture_height": ARROW_ATLAS_WIDTH, **PORT_VISIBLE_BOUNDS},
                "bones": [
                    {"name": name + "_single", "pivot": [0, 0, 0],
                     "cubes": [arrow_cube(el, side, mode - 1) for el in single]},
                    {"name": name + "_dual", "pivot": [0, 0, 0],
                     "cubes": [arrow_cube(el, side, dual_row) for el in dual]},
                ],
            })
            controller = "controller.render.enderio.conduit_arrow_" + name
            controller_links.append({controller: "%s == %d.0 || %s == 3.0" % (mode_value, mode, mode_value)})
            color = "math.mod(math.floor(%s / %.1f), 16.0)" % (variable, 16 ** index)
            controllers[controller] = {
                "geometry": "Geometry." + name, "materials": [{"*": "Material.default"}],
                "arrays": {"textures": {"Array.channel": ["Texture." + color for color in CHANNELS]}},
                "textures": ["Array.channel[" + color + "]"],
                "part_visibility": [{name + "_single": "%s == %d.0" % (mode_value, mode)},
                                    {name + "_dual": mode_value + " == 3.0"}],
            }
    model = {
        "description": {"identifier": "geometry.enderio.conduit_ports", "texture_width": ATLAS_WIDTH,
                        "texture_height": 256, **PORT_VISIBLE_BOUNDS},
        "bones": overlay,
    }
    geometry_models = [model, arm_model] + arrow_geometries
    from build_bundle_lanes import add_lanes
    add_lanes(upstream, RESOURCE, geometry_models, geometry_ids, texture_ids, controller_links, controllers)
    from build_all_lanes import add_all_lanes
    add_all_lanes(geometry_models, geometry_ids, texture_ids, controller_links, controllers)
    write(RESOURCE / "models/entity/conduit_ports.geo.json", {
        "format_version": "1.21.0", "minecraft:geometry": geometry_models,
    })
    description = {
        "identifier": "enderio:conduit_ports",
        "materials": {"default": "entity_alphatest"},
        "textures": texture_ids,
        "geometry": geometry_ids,
        "scripts": {"initialize": ["%s = 0.0;" % name for name in PORT_RENDER_VARIABLES]},
        "render_controllers": controller_links,
    }
    write(RESOURCE / "entity/conduit_ports.entity.json", {
        "format_version": "1.10.0",
        "minecraft:client_entity": {"description": description},
    })
    actor_models, actor_geometry_names = centered_actor_geometry(geometry_models)
    write(RESOURCE / "models/entity/conduit_port_visual.geo.json", {
        "format_version": "1.21.0", "minecraft:geometry": actor_models,
    })
    actor = deepcopy(description)
    actor["identifier"] = PORT_ACTOR_ID
    actor["geometry"] = {alias: actor_geometry_names[name] for alias, name in geometry_ids.items()}
    # A UI doll receives the synced appearance directly. A world actor reads its own queries.
    actor["scripts"]["initialize"] = ["variable.enderio_preview = variable.enderio_preview ?? 0.0;"]
    actor["scripts"]["pre_animation"] = ["%s = variable.enderio_preview ? %s : %s;" % (variable, variable, query)
                                         for variable, query in zip(PORT_RENDER_VARIABLES, PORT_ACTOR_QUERIES)]
    actor["geometry"]["core"] = "geometry.enderio.conduit_bundle"
    core_controller = "controller.render.enderio.conduit_preview_core"
    controllers[core_controller] = {
        "geometry": "Geometry.core", "materials": [{"*": "Material.default"}], "textures": ["Texture.arm_frame_00"],
        "part_visibility": [{"core": "variable.enderio_tier == 0.0 && !variable.enderio_multi"}],
    }
    actor["render_controllers"].append({core_controller: "variable.enderio_preview"})
    write(RESOURCE / "entity/conduit_port_visual.entity.json", {
        "format_version": "1.10.0",
        "minecraft:client_entity": {"description": actor},
    })
    write(RESOURCE / "render_controllers/conduit_ports.json", {
        "format_version": "1.8.0",
        "render_controllers": controllers,
    })
    boxes_file = ROOT / "behavior_pack_enderio/EnderIOScripts/conduits/port_boxes.py"
    box_lines = ["# Generated by tools/convert_port_models.py from the EIO connector geometry.", "PORT_BOXES = ("]
    for side, boxes in zip(DIRECTIONS, port_boxes):
        box_lines.extend(["    (  # " + side] + ["        " + repr(box) + "," for box in boxes] + ["    ),"])
    boxes_file.write_text("\n".join(box_lines + [")", ""]), encoding="utf-8")


if __name__ == "__main__":
    from build_io_conduit_scene import main as build_io_conduit_scene

    main(Path(sys.argv[1]))
    build_io_conduit_scene()
