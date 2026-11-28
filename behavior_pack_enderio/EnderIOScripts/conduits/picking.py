from EnderIOScripts.conduits.port_boxes import PORT_BOXES
from EnderIOScripts.conduits.port_views import face_mode


def ray_distance(origin, direction, low, high, limit):
    entry, exit_point = 0.0, limit
    for position, speed, minimum, maximum in zip(origin, direction, low, high):
        if abs(speed) < 1e-8:
            if not minimum <= position <= maximum:
                return None
            continue
        near, far = (minimum - position) / speed, (maximum - position) / speed
        entry = max(entry, min(near, far))
        exit_point = min(exit_point, max(near, far))
        if entry > exit_point:
            return None
    return entry


def pick_port(origin, direction, cells, limit):
    selected = None
    for position, mask in cells:
        if any(abs(axis + 0.5 - eye) > limit + 0.5 for axis, eye in zip(position, origin)):
            continue
        local = tuple(eye - axis for eye, axis in zip(origin, position))
        for face, boxes in enumerate(PORT_BOXES):
            if face_mode(mask, face):
                for low, high in boxes:
                    distance = ray_distance(local, direction, low, high, limit)
                    if distance is not None:
                        selected = (position, face)
                        limit = distance
    return selected
