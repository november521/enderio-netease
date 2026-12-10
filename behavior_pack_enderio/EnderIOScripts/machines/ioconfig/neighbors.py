from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts.machines.ioconfig.render import PreviewModel


CONDUIT_SCENE = "enderio:io_neighbors"
AIR = (None, "minecraft:air", "minecraft:cave_air", "minecraft:void_air")


class PreviewNeighbors(object):
    """Terrain uses a named palette mesh. Conduits use their UI actor by identifier."""
    MAX_ATTEMPTS = 3

    def __init__(self, control, model_name, conduit_at, factory, level):
        self.terrain = PreviewModel(control("/terrain"))
        self.conduits = PreviewModel(control("/conduits"))
        self.blocks = factory.CreateBlockInfo(level)
        self.geometry = factory.CreateBlockGeometry(level)
        self.conduit_at = conduit_at
        self.mesh_name = model_name + "_terrain"
        self.terrain_source = self.conduit_source = ()
        self.terrain_model = self.conduit_model = None
        self.pivot = (0, 0, 0)
        self.bake_attempts = 0
        self.terrain_attempts = self.conduit_attempts = 0

    def sample(self, center):
        terrain, conduits = [], []
        for i, face in enumerate(FACES):
            pos = adjacent(center, i)
            block = self.blocks.GetBlock(pos)
            if not block or block[0] in AIR:
                continue
            appearance = self.conduit_at(block[0], pos)
            if appearance is None:
                terrain.append((i, block))
            else:
                conduits.append((face, appearance))

        terrain, conduits = tuple(terrain), tuple(conduits)
        terrain_changed = terrain != self.terrain_source
        conduit_changed = conduits != self.conduit_source
        if terrain_changed:
            self.terrain_source = terrain
            self.terrain_model = None
            self.terrain.hide()
            self.bake_attempts = self.MAX_ATTEMPTS if terrain else 0
        if self.bake_attempts:
            positions = [adjacent(center, i) for i, _ in terrain]
            # ModSDK returns a palette object; the paper doll takes the registered name.
            if self.geometry.CombineBlockFromPosListToGeometry(positions, self.mesh_name) is not None:
                offsets = [OFFSETS[i] for i, _ in terrain]
                self.pivot = tuple((min(axis) + max(axis)) * 0.5 for axis in zip(*offsets))
                self.terrain_model = {"block_geometry_model_name": self.mesh_name}
                self.terrain_attempts = self.MAX_ATTEMPTS
                self.bake_attempts = 0
            else:
                self.bake_attempts -= 1
                if not self.bake_attempts:
                    print("[EnderIO][IOPreview] terrain bake failed at {} cells={}".format(center, positions))
        if conduit_changed:
            self.conduit_source = conduits
            self.conduit_model = None
            if conduits:
                variables = {"variable.eio_" + face + "_preview": 0.0 for face in FACES}
                for face, appearance in conduits:
                    prefix = "variable.eio_" + face + "_"
                    variables[prefix + "preview"] = 1.0
                    variables.update((prefix + k, float(v)) for k, v in appearance.items())
                self.conduit_model = {"entity_identifier": CONDUIT_SCENE, "molang_dict": variables}
                self.conduit_attempts = self.MAX_ATTEMPTS
            else:
                self.conduits.hide()
        return bool(terrain_changed or conduit_changed
                    or (self.terrain_model and not self.terrain.visible and self.terrain_attempts)
                    or (self.conduit_model and not self.conduits.visible and self.conduit_attempts))

    def draw(self, camera):
        if self.terrain_model and self.terrain_attempts:
            if self.terrain.draw(camera, self.terrain_model, self.pivot):
                self.terrain_attempts = self.MAX_ATTEMPTS
            else:
                self.terrain_attempts -= 1
                if not self.terrain_attempts:
                    print("[EnderIO][IOPreview] terrain submit failed mesh=" + self.mesh_name)
        if self.conduit_model and self.conduit_attempts:
            if self.conduits.draw(camera, self.conduit_model):
                self.conduit_attempts = self.MAX_ATTEMPTS
            else:
                self.conduit_attempts -= 1
                if not self.conduit_attempts:
                    print("[EnderIO][IOPreview] conduit submit failed model=" + CONDUIT_SCENE)

    def hide(self):
        self.terrain.hide()
        self.conduits.hide()
        if self.terrain_source and self.terrain_model is None:
            self.bake_attempts = self.MAX_ATTEMPTS
        self.terrain_attempts = self.conduit_attempts = self.MAX_ATTEMPTS
