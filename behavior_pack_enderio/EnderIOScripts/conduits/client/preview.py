"""Molang bindings shared by the I/O preview and its generated conduit actor."""
from EnderIOScripts.block_faces import FACES


CONDUIT_SCENE = "enderio:io_neighbors"


def slot_prefix(face):
    return "variable.eio_" + face + "_"


def scene_model(conduits):
    variables = {slot_prefix(face) + "preview": 0.0 for face in FACES}
    for face, appearance in conduits:
        prefix = slot_prefix(face)
        variables[prefix + "preview"] = 1.0
        variables.update((prefix + name, float(value)) for name, value in appearance.items())
    return {"entity_identifier": CONDUIT_SCENE, "molang_dict": variables}
