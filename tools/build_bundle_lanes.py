"""Generate shifted copies of EIO's conduit meshes for two lanes per face."""
from copy import deepcopy
from shutil import copyfile

from EnderIOScripts.conduits.layout import core_bounds, junction_bounds, layout_cores


ENERGY = ("energy", "enhanced_energy", "ender_energy")


def packed(field, face, base):
    return "math.mod(math.floor(variable.enderio_%s / %.1f), %.1f)" % (field, base ** face, base)


def arrow_texture(family, direction, face, item_arrow):
    # EnergyConduitConnectionConfig returns DyeColor.RED for both I/O channels.
    if family == "energy":
        return {"textures": ["Texture.red"]}
    if family == "item":
        return {key: item_arrow[key] for key in ("arrays", "textures")}
    channel = packed(family + "_" + direction, face, 16)
    return {"arrays": item_arrow["arrays"], "textures": ["Array.channel[" + channel + "]"]}


def add_lanes(upstream, resource, models, ids, textures, links, controllers):
    from model_json import read, write
    from EnderIOScripts.block_faces import FACES

    source = dict((m["description"]["identifier"], m) for m in models)
    base = source[ids["default"]]
    arms = source[ids["arms"]]
    tier = "variable.enderio_tier"
    for name in ENERGY:
        path = "textures/blocks/" + name + "_conduit"
        copyfile(upstream / ("textures/block/conduit/" + name + ".png"), resource / (path + ".png"))
        textures[name] = path
        copyfile(upstream / ("textures/gui/sprites/conduit_icon/" + name + ".png"),
                 resource / ("textures/ui/enderio/" + name + ".png"))
    textures["junction"] = "textures/blocks/conduit_junction"
    copyfile(upstream / "textures/block/conduit_box.png", resource / (textures["junction"] + ".png"))
    energy_texture = {"arrays": {"textures": {"Array.tiers": ["Texture." + n for n in ENERGY]}},
                      "textures": ["Array.tiers[math.clamp(" + tier + " - 1, 0, 2)]"]}
    item_controller = controllers["controller.render.enderio.conduit_arms"]
    item_texture = {k: item_controller[k] for k in ("arrays", "textures")}

    def mesh(alias, template, rows, texture, condition):
        geometry = deepcopy(template["description"])
        geometry["identifier"] = ids[alias] = "geometry.enderio.bundle_" + alias
        models.append({"description": geometry, "bones": [bone for bone, _ in rows]})
        key = "controller.render.enderio.bundle_" + alias
        controllers[key] = dict(texture, geometry="Geometry." + alias, materials=[{"*": "Material.default"}],
                                part_visibility=[{b["name"]: expr} for b, expr in rows])
        links.append({key: condition})

    def lane_bones(bone, part, face, visible):
        shared = packed("shared_faces", face, 2)
        for i, comparison in enumerate((" == 0", " > 0")):
            result = deepcopy(bone)
            result["name"] = part + "_" + bone["name"] + ("_offset" if i else "_centre")
            if i:
                for cube in result["cubes"]:
                    cube["origin"][2 if face < 2 else 1] += -3 if part == "energy" else 3
            yield result, "(" + visible + ") && " + shared + comparison

    # BoxTextureQuadTransformer scales the vertices, preserving the UV
    # rectangle baked from the 1x1x1 source model, even on a long junction.
    box_faces = read(upstream / "models/block/box/1x1x1.json")["elements"][0]["faces"]
    junction_uv = {}
    for side, face in box_faces.items():
        u0, v0, u1, v1 = face["uv"]
        if side in ("up", "down"):
            u0, v0, u1, v1 = u1, v1, u0, v0
        junction_uv[side] = {"uv": [u0 * 4, v0 * 4], "uv_size": [(u1 - u0) * 4, (v1 - v0) * 4]}

    def centre(name, bounds, junction=False):
        low, high = bounds
        cube = {"origin": [-16 * high[0], 16 * low[1], 16 * low[2]],
                "size": [16 * (b - a) for a, b in zip(low, high)]}
        cube["uv"] = junction_uv if junction else {side: {"uv": [40, 40], "uv_size": [24, 24]} for side in FACES}
        return {"name": name, "pivot": [0, 0, 0], "cubes": [cube]}

    ends = []
    for face, side in enumerate(FACES):
        plate = deepcopy(base["bones"][2 * face])
        plate["cubes"] = plate["cubes"][:-1]  # Shared end plate, with independent arms below.
        ends.append((plate, packed("item_ports", face, 4) + " > 0 || " + packed("energy_ports", face, 4) + " > 0"))
    for part, texture in (("energy", energy_texture), ("item", item_texture)):
        rows = []
        for face, side in enumerate(FACES):
            rows.extend(lane_bones(arms["bones"][face], part, face, packed(part + "_arms", face, 2) + " > 0"))
            mode = packed(part + "_ports", face, 4)
            ends.extend(lane_bones(base["bones"][2 * face + 1], part, face, mode + " > 0"))
            for direction, flag in (("insert", 1), ("extract", 2)):
                alias = side + "_" + direction
                arrow = source[ids[alias]]
                arrow_rows = []
                for bone, value in zip(arrow["bones"], (flag, 3)):
                    arrow_rows.extend(lane_bones(bone, part, face, mode + " == " + str(value)))
                original = controllers["controller.render.enderio.conduit_arrow_" + alias]
                mesh(part + "_" + alias, arrow, arrow_rows, arrow_texture(part, direction, face, original),
                     tier + " > 0 && (" + mode + " == " + str(flag) + " || " + mode + " == 3)")
        for shape in (1, 2, 4):
            cond = "variable.enderio_%s_core == %d" % (part, shape)
            # A lone energy pipe already has its core in the native block.
            if part == "energy":
                cond += " && (variable.enderio_preview || variable.enderio_item_core || variable.enderio_junction)"
            rows.append((centre(part + "_body_" + str(shape), core_bounds(shape, part)), cond))
        mesh(part + "_lanes", arms, rows, texture, tier + " > 0")
    mesh("ends", base, ends, {"textures": ["Texture.default"]}, tier + " > 0")
    flags = sorted({layout_cores(i, e, True)[2] for i in range(64) for e in range(64)} - {0})
    rows = [(centre("junction_" + str(flag), junction_bounds(flag), True), "variable.enderio_junction == %d" % flag)
            for flag in flags]
    mesh("junction", arms, rows, {"textures": ["Texture.junction"]}, "variable.enderio_junction > 0")

    atlas = resource / "textures/terrain_texture.json"
    data = read(atlas)
    blocks_file = resource / "blocks.json"
    blocks = read(blocks_file)
    for name in ENERGY:
        identifier = "enderio:" + name + "_conduit"
        data["texture_data"][identifier] = {"textures": textures[name]}
        blocks[identifier] = dict(blocks["enderio:conduit_bundle"], textures=identifier)
    write(atlas, data)
    write(blocks_file, blocks)
