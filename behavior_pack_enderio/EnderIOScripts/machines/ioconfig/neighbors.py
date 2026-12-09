from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts.machines.ioconfig.render import draw_cell


class PreviewNeighbors(object):
    """Six world cells. Meshes are rebuilt on source changes, never on camera motion."""

    def __init__(self, control, model_name, entity_at, factory, level):
        self.control = control
        self.name = model_name
        self.entity_at = entity_at
        self.blocks = factory.CreateBlockInfo(level)
        self.geometry = factory.CreateBlockGeometry(level)
        self.sources = {}
        self.models = {}
        self.layers = {}
        self.failures = {}

    def sample(self, center):
        changed = False
        for i, face in enumerate(FACES):
            position = adjacent(center, i)
            block = self.blocks.GetBlock(position)
            entity = None
            if block and block[0] not in (None, "minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
                entity = self.entity_at(block[0], position)
            else:
                block = None
            source = (block, entity)
            failed_source, attempts = self.failures.get(face, (None, 0))
            if source != failed_source:
                self.failures.pop(face, None)
                attempts = 0
            if attempts >= 3:
                continue
            if self.sources.get(face) == source:
                continue
            self.models.pop(face, None)
            self.control("/" + face).SetVisible(False)
            if entity:
                self.models[face] = entity
            elif block:
                name = self.name + "_" + face
                if self.geometry.CombineBlockFromPosListToGeometry([position], name) is None:
                    self.failures[face] = (source, attempts + 1)
                    self.sources.pop(face, None)
                    continue
                self.models[face] = {"block_geometry_model_name": name}
            self.sources[face] = source
            changed = True
        return changed

    def draw(self, camera):
        cells = [(face, offset) for face, offset in zip(FACES, OFFSETS) if face in self.models]
        cells.sort(key=lambda cell: camera.project(cell[1])[2], reverse=True)
        for layer, (face, offset) in enumerate(cells, 1):
            control = self.control("/" + face)
            if self.layers.get(face) != layer:
                control.SetLayer(layer, False)
                self.layers[face] = layer
            if not draw_cell(control, camera, self.models[face], offset):
                source = self.sources.pop(face)
                attempts = self.failures.get(face, (None, 0))[1]
                self.failures[face] = (source, attempts + 1)
                self.models.pop(face)
            else:
                self.failures.pop(face, None)

    def hide(self):
        for face in FACES:
            self.control("/" + face).SetVisible(False)
