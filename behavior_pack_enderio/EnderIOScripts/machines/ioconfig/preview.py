from EnderIOScripts.machines.ioconfig.camera import PreviewCamera
from EnderIOScripts.machines.ioconfig.drag import PreviewDrag
from EnderIOScripts.machines.ioconfig.neighbors import PreviewNeighbors
from EnderIOScripts.machines.ioconfig.render import draw_cell


class MachinePreview(object):
    """One camera and one picking space for the configurable block and its neighbours."""
    MAX_ATTEMPTS = 3

    def __init__(self, control, model_name, api, screen_size, entity_at, select):
        self.scene_control = lambda path: control("/scene" + path)
        self.name = model_name
        self.api = api
        self.entity_at = entity_at
        self.select = select
        self.position = self.camera = self.neighbors = None
        self.show_neighbors = True
        self.appearance = None
        self.drag = PreviewDrag(control, api, screen_size, self.rotate, self.pick)
        self.close()

    def close(self):
        self.drag.leave()
        self.pose_dirty = False
        self.ready = False
        self.attempts_left = 0
        if self.neighbors is not None:
            self.neighbors.hide()
            self.neighbors = None

    def open(self, position):
        self.close()
        factory = self.api.GetEngineCompFactory()
        if self.camera is None or position != self.position:
            rotation = factory.CreateRot(self.api.GetLocalPlayerId()).GetRot()
            self.camera = PreviewCamera(*(rotation or (25.0, 45.0)))
        self.position = position
        self.neighbors = PreviewNeighbors(self.scene_control, self.name, self.entity_at, factory, self.api.GetLevelId())
        self.refresh_neighbors()
        self.attempts_left = self.MAX_ATTEMPTS
        self.draw_machine()
        print("[EnderIO][IOPreview] open pos={} model={} pitch={:.1f} yaw={:.1f} "
              "neighbors={} submitted={}".format(position, self.appearance["entity_identifier"],
                  self.camera.pitch, self.camera.yaw, sorted(self.neighbors.models), self.ready))

    def refresh_neighbors(self):
        if self.show_neighbors:
            self.neighbors.sample(self.position)
            self.neighbors.draw(self.camera)
        else:
            self.neighbors.hide()

    def toggle_neighbors(self, args):
        if self.neighbors is not None:
            self.show_neighbors = not self.show_neighbors
            self.refresh_neighbors()

    def tick(self, clock):
        if not self.pose_dirty and self.attempts_left and clock % 5 == 0:
            self.draw_machine()
        if self.show_neighbors and self.neighbors is not None and clock % 10 == 0:
            if self.neighbors.sample(self.position) and not self.pose_dirty:
                self.neighbors.draw(self.camera)

    def render_frame(self):
        if self.neighbors is None:
            return
        self.drag.poll()
        if self.pose_dirty:
            self.pose_dirty = False
            self.draw_machine()
            if self.show_neighbors:
                self.neighbors.draw(self.camera)

    def set_appearance(self, appearance):
        if self.appearance != appearance:
            self.appearance = appearance
            if self.neighbors is not None:
                self.attempts_left = self.MAX_ATTEMPTS
                if not self.pose_dirty:
                    self.draw_machine()

    def draw_machine(self):
        self.ready = draw_cell(self.scene_control("/machine"), self.camera, self.appearance)
        self.attempts_left = 0 if self.ready else max(0, self.attempts_left - 1)
        if not self.ready:
            print("[EnderIO][IOPreview] render failed pos={} attempts_left={}".format(
                self.position, self.attempts_left))

    def rotate(self, dx, dy):
        if self.neighbors is None:
            return
        self.camera.drag(dx, dy)
        self.attempts_left = self.MAX_ATTEMPTS
        self.pose_dirty = True

    def pick(self, x, y):
        if self.ready:
            face = self.camera.pick(x, y)
            if face is not None:
                self.select(face)
