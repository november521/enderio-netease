from EnderIOScripts.conduits.layout import FAMILY_ORDER, family_info, family_layout, grid_offset, ray_distance, shifted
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
        # Compact world updates omit absent families, including the item-only tier.
        if len(appearance) == 4:
            appearance += (0, 0, 0, 1)
        if len(appearance) == 8:
            appearance += (0,) * 7
        info = family_info(appearance)
        ports = [(part, info[part][0]) for part in FAMILY_ORDER if info[part][0]]
        if not ports:
            continue
        grids, _ = family_layout(appearance)
        for face, boxes in enumerate(PORT_BOXES):
            for part, modes in ports:
                if not face_mode(modes, face):
                    continue
                offset = grid_offset(face, grids[part][face])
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
