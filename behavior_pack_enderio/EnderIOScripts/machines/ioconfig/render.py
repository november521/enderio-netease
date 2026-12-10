"""A retained NetEase paper doll anchored to the centre of the IO viewport."""


class PreviewActor(object):
    # In the 94 x 76 viewport a scale of 2 gives a 62.5 GUI-unit cube.
    UNITS_PER_SCALE = 31.25

    def __init__(self, control):
        self.control = control
        self.doll = None
        self.visible = False
        self.offset_y = None

    def draw(self, camera, model):
        # The portrait pivot sits one projected block above the centre of a
        # floor-origin actor. Horizontal orbit never changes this offset.
        offset = camera.down[1] * camera.BLOCK_SIZE
        if self.offset_y != offset:
            self.control.SetPosition((0, offset))
            self.offset_y = offset
        if not self.visible:
            self.control.SetVisible(True)
            self.visible = True
        params = dict(model, scale=camera.BLOCK_SIZE / self.UNITS_PER_SCALE,
                      render_depth=-50, **camera.paper_doll_pose())
        if self.doll is None:
            self.doll = self.control.asNeteasePaperDoll()
        if self.doll and self.doll.RenderEntity(params):
            return True
        self.hide()
        return False

    def hide(self):
        if self.visible:
            self.control.SetVisible(False)
            self.visible = False
