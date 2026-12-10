"""Lane locations in the bundle, shared by world rendering and hit selection."""
from EnderIOScripts.block_faces import OFFSETS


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


# OffsetHelper sorts energy before item. Two connections on a face sit
# three model units either side of centre, along Z for a vertical pipe.
def lane_axis(face):
    return 2 if face < 2 else 1


def lane_offset(face, part):
    axis = lane_axis(face)
    distance = 3.0 / 16 if part == "item" else -3.0 / 16
    return tuple(distance if i == axis else 0.0 for i in range(3))


def port_faces(ports):
    return sum(1 << face for face in range(6) if (ports >> (face * 2)) & 3)


def core_shape(arms, other):
    """Three bits identify a centred core and/or the two possible offsets."""
    shared = arms & other
    if not arms:
        return 4 if other and not (other & 60) else 2
    return int(bool(arms & ~other)) | (2 if shared & 60 else 0) | (4 if shared & 3 else 0)


def core_bounds(shape, part):
    centres = []
    if shape & 1:
        centres.append((0, 0, 0))
    if shape & 2:
        centres.append(lane_offset(2, part))
    if shape & 4:
        centres.append(lane_offset(0, part))
    return (tuple(0.40625 + min(axis) for axis in zip(*centres)),
            tuple(0.59375 + max(axis) for axis in zip(*centres)))


def shifted(box, offset):
    return tuple(tuple(a + b for a, b in zip(corner, offset)) for corner in box)


def part_boxes(arms, other, part):
    yield core_bounds(core_shape(arms, other), part)
    for face, normal in enumerate(OFFSETS):
        if not arms & (1 << face):
            continue
        low = tuple(0.0 if v < 0 else 0.5 if v else 0.4375 for v in normal)
        high = tuple(1.0 if v > 0 else 0.5 if v else 0.5625 for v in normal)
        yield shifted((low, high), lane_offset(face, part)) if other & (1 << face) else (low, high)


def pick_part(origin, direction, position, item_arms, energy_arms):
    local = tuple(a - b for a, b in zip(origin, position))
    picked, limit = None, 8.0
    for part, arms, other in (("energy", energy_arms, item_arms), ("item", item_arms, energy_arms)):
        for low, high in part_boxes(arms, other, part):
            distance = ray_distance(local, direction, low, high, limit)
            if distance is not None and (picked is None or distance < limit):
                picked, limit = part, distance
    return picked


EXTRA_FIELDS = ("tier", "item_ports", "energy_ports", "item_arms", "energy_arms",
                "shared_faces", "item_core", "energy_core", "junction")


def junction_bounds(flags):
    boxes = [core_bounds(bit, part) for flag, part, bit in
             ((1, "item", 1), (2, "item", 2), (4, "item", 4),
              (8, "energy", 2), (16, "energy", 4)) if flags & flag]
    return (tuple(map(min, zip(*(box[0] for box in boxes)))),
            tuple(map(max, zip(*(box[1] for box in boxes)))))


def layout_cores(item_faces, energy_faces, has_item):
    if not has_item:
        return 0, 1, 0
    item = core_shape(item_faces, energy_faces)
    energy = core_shape(energy_faces, item_faces)
    junction = item if item not in (1, 2, 4) else 0
    if energy not in (1, 2, 4):
        junction |= (energy & 1) | ((energy & 6) << 2)
    if item == energy == 1:
        junction = 1
    # ConduitBundleModel keeps a single-offset core outside the box visible.
    if junction:
        lo, hi = junction_bounds(junction)
        def covered(shape, part):
            low, high = core_bounds(shape, part)
            return all(a <= b and c <= d for a, b, c, d in zip(lo, low, high, hi))
        item = 0 if covered(item, "item") else item
        energy = 0 if covered(energy, "energy") else energy
    return item, energy, junction


def render_values(appearance):
    if len(appearance) <= 4:
        return appearance
    ports, insert, extract, arms, energy_ports, energy_arms, tier, has_item = appearance
    item_faces = arms | port_faces(ports)
    energy_faces = energy_arms | port_faces(energy_ports)
    # Disable the centred item-only controllers when rendering separate lanes.
    return ((0, insert, extract, 0, tier, ports, energy_ports, item_faces, energy_faces,
             item_faces & energy_faces) + layout_cores(item_faces, energy_faces, has_item))
