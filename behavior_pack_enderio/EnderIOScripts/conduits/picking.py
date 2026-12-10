from EnderIOScripts.conduits.layout import lane_offset, port_faces, ray_distance, shifted
from EnderIOScripts.conduits.port_boxes import PORT_BOXES
from EnderIOScripts.conduits.port_views import face_mode


def pick_port(origin, direction, cells, limit):
    item_only = ((pos, (mask, 0, 0, 0)) for pos, mask in cells)
    picked = pick_bundle_port(origin, direction, item_only, limit)
    return picked[:2] if picked else None


def pick_bundle_port(origin, direction, cells, limit):
    selected = None
    best = None
    for position, appearance in cells:
        if any(abs(axis + 0.5 - eye) > limit + 0.5 for axis, eye in zip(position, origin)):
            continue
        local = tuple(a - b for a, b in zip(origin, position))
        item_ports = appearance[0]
        energy_ports, energy_arms = appearance[4:6] if len(appearance) > 4 else (0, 0)
        shared = (appearance[3] | port_faces(item_ports)) & (energy_arms | port_faces(energy_ports))
        for face, boxes in enumerate(PORT_BOXES):
            for part, ports in (("energy", energy_ports), ("item", item_ports)):
                if not face_mode(ports, face):
                    continue
                offset = lane_offset(face, part) if shared & (1 << face) else (0, 0, 0)
                connector = shifted(boxes[-1], offset)
                for low, high in boxes[:-1] + (connector,):
                    distance = ray_distance(local, direction, low, high, limit)
                    if distance is None:
                        continue
                    # The end plate is shared. A click there chooses the closest
                    # connector; a side-on hit on a connector selects it directly.
                    point = tuple(a + b * distance for a, b in zip(local, direction))
                    score = (distance, sum((v - (lo + hi) * 0.5) ** 2
                                           for v, lo, hi in zip(point, *connector)))
                    if best is None or score < best:
                        selected, best = (position, face, part), score
    return selected
