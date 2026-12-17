"""A retained NetEase paper doll anchored to the centre of the IO viewport."""


class PreviewModel(object):
    # In the 76-unit-high viewport a scale of 2 gives a 62.5 GUI-unit cube.
    ACTOR_UNITS_PER_SCALE = 31.25
    MESH_UNITS_PER_SCALE = 10.0

    def __init__(self, control):
        self.control = control
        self.doll = None
        self.visible = False
        self.position = None

    def draw(self, camera, model, pivot=(0, 0, 0)):
        mesh = "block_geometry_model_name" in model
        if mesh:
            sx, sy, _ = camera.project(pivot)
            position = (sx * camera.BLOCK_SIZE, sy * camera.BLOCK_SIZE)
            params = dict(model, scale=camera.BLOCK_SIZE / self.MESH_UNITS_PER_SCALE, **camera.palette_pose())
        else:
            # The portrait pivot is one projected block above the actor centre.
            position = (0, camera.down[1] * camera.BLOCK_SIZE)
            params = dict(model, scale=camera.BLOCK_SIZE / self.ACTOR_UNITS_PER_SCALE,
                          render_depth=-50, **camera.paper_doll_pose())
        if self.position != position:
            self.control.SetPosition(position)
            self.position = position
        if not self.visible:
            self.control.SetVisible(True)
            self.visible = True
        if self.doll is None:
            self.doll = self.control.asNeteasePaperDoll()
        if self.doll:
            submit = self.doll.RenderBlockGeometryModel if mesh else self.doll.RenderEntity
            if submit(params):
                return True
        self.hide()
        return False

    def hide(self):
        if self.visible:
            self.control.SetVisible(False)
            self.visible = False
