from math import cos, radians, sin

from EnderIOScripts.block_faces import BLOCK_ACTOR_YAW, FACES, OFFSETS


class PreviewCamera(object):
    """EIO's orthographic transform, in GUI units relative to the machine centre."""
    BLOCK_SIZE = 20.0

    def __init__(self, pitch, yaw):
        self.set_angles(pitch, yaw)

    def set_angles(self, pitch, yaw):
        self.pitch = max(-80.0, min(80.0, pitch))
        self.yaw = yaw % 360.0
        sy, cy = sin(radians(self.yaw)), cos(radians(self.yaw))
        sp, cp = sin(radians(self.pitch)), cos(radians(self.pitch))
        # Rz(180) Rx(-pitch) Ry(yaw), as in IOConfigOverlay.renderWidget.
        self.right = (-cy, 0, -sy)
        self.down = (sy * sp, -cp, -cy * sp)
        self.forward = (-sy * cp, -sp, cy * cp)

    def drag(self, dx, dy):
        self.set_angles(self.pitch + dy * 360.0, self.yaw + dx * 720.0)

    def project(self, offset):
        return tuple(sum(a * b for a, b in zip(offset, axis))
                     for axis in (self.right, self.down, self.forward))

    def pick(self, x, y):
        # Intersect the orthographic ray with the near cube planes. Neighbours are
        # context only, exactly as EIO raycasts its list of configurable blocks.
        origin = [(x * r + y * d) / self.BLOCK_SIZE for r, d in zip(self.right, self.down)]
        for face, normal in zip(FACES, OFFSETS):
            axis = next(i for i, n in enumerate(normal) if n)
            if self.forward[axis] * normal[axis] >= -1e-8:
                continue
            t = (0.5 * normal[axis] - origin[axis]) / self.forward[axis]
            if all(abs(o + t * f) <= 0.50000001 for o, f in zip(origin, self.forward)):
                return face
        return None

    def paper_doll_pose(self):
        # Present the same actor heading as the world, relative to the viewer.
        return {"init_rot_y": BLOCK_ACTOR_YAW - self.yaw, "init_rot_x": self.pitch, "init_rot_z": 0.0}

    def palette_pose(self):
        # Paper doll palette meshes and entity portraits have different native axes.
        # This is the mesh rotation calibrated against the grass and furnace in 0.4.79.
        return {"init_rot_x": self.pitch + 90.0, "init_rot_y": 180.0, "init_rot_z": -self.yaw}
