"""Build four-family bundle meshes from the same EIO arm, plate and arrow meshes."""
from copy import deepcopy
from itertools import product

from build_bundle_lanes import arrow_texture, packed
from EnderIOScripts.block_faces import FACES
from EnderIOScripts.conduits.layout import FAMILY_ORDER, grid_vector


def add_all_lanes(models, ids, textures, links, controllers):
    source = {model["description"]["identifier"]: model for model in models}
    base, arms = source[ids["default"]], source[ids["arms"]]
    origin_uv = source[ids["item_lanes"]]["bones"][-1]["cubes"][0]["uv"]
    box_uv = source[ids["junction"]]["bones"][0]["cubes"][0]["uv"]

    def model(alias, template, bones):
        desc = dict(template["description"], identifier="geometry.enderio." + alias)
        ids[alias] = desc["identifier"]
        models.append({"description": desc, "bones": bones})

    def controller(alias, geometry, texture, rows, condition):
        name = "controller.render.enderio." + alias
        controllers[name] = dict(texture, geometry="Geometry." + geometry,
                                 materials=[{"*": "Material.default"}], part_visibility=rows)
        links.append({name: "variable.enderio_multi && (" + condition + ")"})

    def shifted(bone, face, code):
        result = deepcopy(bone)
        result["name"] += "_" + str(code)
        dx, dy, dz = grid_vector(face, (code - 1)//3-1, (code-1)%3-1)
        for cube in result["cubes"]:
            cube["origin"] = [v + delta for v, delta in zip(cube["origin"], (-3*dx, 3*dy, 3*dz))]
        return result

    def texture(name):
        return {"textures": ["Texture." + name]}

    def expr(family, face, code):
        return packed(family + "_grid", face, 16) + " == " + str(code)

    # All families reuse geometry. A face needs at most seven grid positions
    # with the four built-in families. The remaining corners stay available.
    codes = (1, 2, 4, 5, 6, 8, 9)
    fields = [(face, code) for face in range(6) for code in codes]
    for name in ("fluid", "pressurized_fluid", "redstone", "redstone_active"):
        textures[name] = "textures/blocks/" + ("redstone_conduit_active" if name == "redstone_active" else name + "_conduit")
    for index in range(20):
        textures["ender_fluid_%02d" % index] = "textures/entity/ender_fluid_%02d" % index
    frames = list(range(20)) + list(range(18, 0, -1))
    family_textures = {
        "energy": {"arrays": {"textures": {"Array.en": ["Texture." + k for k in ("energy", "enhanced_energy", "ender_energy")]}},
                   "textures": ["Array.en[math.clamp(variable.enderio_multi_energy_tier - 1, 0, 2)]"]},
        "fluid": {"arrays": {"textures": {"Array.fl": ["Texture.fluid", "Texture.pressurized_fluid"] +
                                                      ["Texture.ender_fluid_%02d" % f for f in frames]}},
                  "textures": ["Array.fl[variable.enderio_fluid_tier < 3 ? math.max(0,variable.enderio_fluid_tier-1) : 2 + math.mod(math.floor(query.time_stamp / 2),38)]"]},
        "redstone": {"arrays": {"textures": {"Array.rs": ["Texture.redstone", "Texture.redstone_active"]}},
                     "textures": ["Array.rs[variable.enderio_power_active]"]}}
    original = controllers["controller.render.enderio.conduit_arms"]
    family_textures["item"] = {key: original[key] for key in ("arrays", "textures")}

    arm_rows = [shifted(arms["bones"][face], face, code) for face, code in fields]
    connectors = [shifted(base["bones"][2*face+1], face, code) for face, code in fields]
    model("four_arms", arms, arm_rows)
    model("four_connectors", base, connectors)
    plates = []
    for face in range(6):
        plate = deepcopy(base["bones"][2*face])
        plate["cubes"] = plate["cubes"][:-1]
        plates.append(plate)
    model("four_plates", base, plates)
    controller("four_plates", "four_plates", texture("default"), [
        {plate["name"]: " || ".join(packed(f + "_modes", face, 4) + " > 0" for f in FAMILY_ORDER)}
        for face, plate in enumerate(plates)], "1")

    coords = list(product((-1, 0, 1), repeat=3))
    for geometry, uv in (("four_core", origin_uv), ("four_hub", box_uv)):
        bones = []
        for i, (x, y, z) in enumerate(coords):
            bones.append({"name": "cell_" + str(i), "pivot": [0, 0, 0], "cubes": [
                {"origin": [-9.5-3*x, 6.5+3*y, 6.5+3*z], "size": [3, 3, 3], "uv": uv}]})
        model(geometry, arms, bones)

    def body_rows(field):
        value = "(variable.enderio_" + field + " - 1)"
        def digit(i):
            return "math.mod(math.floor(" + value + " / " + str(3**i) + "),3)"
        return [{"cell_" + str(j): " && ".join(digit(i) + " <= " + str(v+1) + " && " + digit(i+3) + " >= " + str(v+1)
                                               for i, v in enumerate(pos))} for j, pos in enumerate(coords)]

    for family in FAMILY_ORDER:
        tag = "four_" + family
        controller(tag + "_core", "four_core", family_textures[family], body_rows(family + "_body"),
                   "variable.enderio_" + family + "_body > 0")
        controller(tag + "_arms", "four_arms", family_textures[family],
                   [{b["name"]: expr(family, face, code)} for b, (face, code) in zip(arm_rows, fields)],
                   "variable.enderio_" + family + "_grid > 0")
        controller(tag + "_connectors", "four_connectors", texture("default"),
                   [{b["name"]: expr(family, face, code) + " && " + packed(family + "_modes", face, 4) + " > 0"}
                    for b, (face, code) in zip(connectors, fields)], "variable.enderio_" + family + "_modes > 0")
    controller("four_hub", "four_hub", texture("junction"), body_rows("multi_box"), "variable.enderio_multi_box > 0")

    for face, side in enumerate(FACES):
        for direction, flag in (("insert", 1), ("extract", 2)):
            alias = side + "_" + direction
            template = source[ids[alias]]
            rows = [(shifted(bone, face, code), code, value) for code in codes
                    for bone, value in zip(template["bones"], (flag, 3))]
            geometry = "four_" + alias
            model(geometry, template, [bone for bone, _, _ in rows])
            original = controllers["controller.render.enderio.conduit_arrow_" + alias]
            for family in FAMILY_ORDER:
                mode = packed(family + "_modes", face, 4)
                color = arrow_texture(family, direction, face, original)
                controller(geometry + "_" + family, geometry, color, [
                    {bone["name"]: expr(family, face, code) + " && " + mode + " == " + str(value)}
                    for bone, code, value in rows], mode + " > 0")

