from EnderIOScripts.block_faces import BLOCK_ACTOR_YAW, FACES, OFFSETS, adjacent
from EnderIOScripts.machines.ioconfig.render import PreviewActor


GHOST_ID = "enderio:io_neighbors"
GHOST_ALPHA = 0.4
AIR = (None, "minecraft:air", "minecraft:cave_air", "minecraft:void_air")


class PreviewNeighbors(object):
    """Keep the six world offsets in one model space, including during a drag."""
    MAX_ATTEMPTS = 3

    def __init__(self, control, model_name, conduit_at, factory, level, client):
        self.view = PreviewActor(control)
        self.name = model_name
        self.conduit_at = conduit_at
        self.factory = factory
        self.client = client
        self.blocks = factory.CreateBlockInfo(level)
        self.geometry = factory.CreateBlockGeometry(level)
        self.sources = None
        self.baked = {}
        self.attached = {}
        self.actor = self.model = None
        self.retries = 0
        self.draw_attempts = 0

    def sample(self, center):
        sources = []
        for index in range(len(FACES)):
            position = adjacent(center, index)
            block = self.blocks.GetBlock(position)
            if not block or block[0] in AIR:
                sources.append(None)
            else:
                sources.append((block, self.conduit_at(block[0], position)))
        if sources == self.sources and not self.retries:
            return self.model is not None and not self.view.visible and self.draw_attempts > 0
        if sources != self.sources:
            self.retries = self.MAX_ATTEMPTS
        self.sources = sources
        self.retries -= 1
        variables = {"variable.eio_alpha": GHOST_ALPHA}
        terrain = {}
        for i, source in enumerate(sources):
            prefix = "variable.eio_" + FACES[i] + "_"
            variables[prefix + "preview"] = 0.0
            if source is None:
                continue
            block, conduit = source
            if conduit is None:
                terrain[i] = block
            else:
                variables[prefix + "preview"] = 1.0
                variables.update((prefix + key, value) for key, value in conduit.items())
        success = self.update_terrain(center, terrain)
        if success:
            self.retries = 0
        elif self.retries == 0:
            print("[EnderIO][IOPreview] terrain setup failed at {} cells={}".format(center, sorted(terrain)))

        self.draw_attempts = self.MAX_ATTEMPTS
        if not self.attached and not any(source and source[1] is not None for source in sources):
            self.model = None
            self.hide()
        else:
            self.model = {"molang_dict": variables}
            if self.actor is not None:
                self.model["entity_id"] = self.actor
            else:
                self.model["entity_identifier"] = GHOST_ID
        return True

    def update_terrain(self, center, terrain):
        if not terrain:
            self.release_actor()
            return True
        if self.actor is None:
            x, y, z = center
            # The source lives only while this preview is open. Keep it outside
            # the world camera and in the same loaded chunk as the container.
            self.actor = self.client.CreateClientEntityByTypeStr(
                GHOST_ID, (x + 0.5, y + 512.0, z + 0.5), (0, BLOCK_ACTOR_YAW))
            if not self.actor or self.actor == "-1":
                self.actor = None
                return False
        renderer = self.factory.CreateActorRender(self.actor)
        if renderer is None:
            return False
        for index, old in list(self.attached.items()):
            if terrain.get(index) != old:
                name = self.name + "_" + FACES[index]
                if renderer.DeleteActorBlockGeometry(name):
                    del self.attached[index]
        for index, block in sorted(terrain.items()):
            if index in self.attached:
                continue
            name = self.name + "_" + FACES[index]
            if self.baked.get(index) != block:
                if self.geometry.CombineBlockFromPosListToGeometry([adjacent(center, index)], name) is None:
                    continue
                self.baked[index] = block
            if not renderer.AddActorBlockGeometry(name, OFFSETS[index]):
                continue
            if not (renderer.EnableActorBlockGeometryTransparent(name, True)
                    and renderer.SetActorBlockGeometryTransparency(name, GHOST_ALPHA)):
                renderer.DeleteActorBlockGeometry(name)
                continue
            self.attached[index] = block
        return self.attached == terrain

    def draw(self, camera):
        if self.model is None or not self.draw_attempts:
            return False
        if self.view.draw(camera, self.model):
            self.draw_attempts = self.MAX_ATTEMPTS
            return True
        self.draw_attempts -= 1
        if not self.draw_attempts:
            print("[EnderIO][IOPreview] neighbor render failed actor={} terrain={}".format(
                self.actor, sorted(self.attached)))
        return False

    def hide(self):
        self.view.hide()

    def release_actor(self):
        if self.actor is not None:
            self.client.DestroyClientEntity(self.actor)
            self.actor = None
        self.attached.clear()

    def close(self):
        try:
            self.hide()
        finally:
            self.release_actor()
            self.model = self.sources = None
