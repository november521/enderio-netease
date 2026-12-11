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


def legacy_render_values(appearance):
    if len(appearance) <= 4:
        return appearance
    ports, insert, extract, arms, energy_ports, energy_arms, tier, has_item = appearance
    item_faces = arms | port_faces(ports)
    energy_faces = energy_arms | port_faces(energy_ports)
    # Disable the centred item-only controllers when rendering separate lanes.
    return ((0, insert, extract, 0, tier, ports, energy_ports, item_faces, energy_faces,
             item_faces & energy_faces) + layout_cores(item_faces, energy_faces, has_item))

# EIO ConduitSorter sorts by type ID. OffsetHelper chooses the grid separately
# on every face. The same offsets drive the meshes, break rays and port clicks.
FAMILY_ORDER = ("energy", "fluid", "item", "redstone")
GRID = {1: ((0, 0),), 2: ((0, -1), (0, 1)),
        3: ((-1, -1), (0, 0), (1, 1)),
        4: ((0, -1), (-1, 0), (0, 1), (1, 0))}
WORLD_FIELDS = ("multi", "fluid_tier", "power_active", "multi_box") + tuple(
    family + "_" + key for family in FAMILY_ORDER for key in ("grid", "body", "modes"))
EXTRA_FIELDS += WORLD_FIELDS + ("multi_energy_tier", "fluid_insert", "fluid_extract", "redstone_insert", "redstone_extract")


def grid_vector(face, x, y):
    return (x, 0, y) if face < 2 else (x, y, 0) if face < 4 else (0, y, x)


def family_info(row):
    return {"item": (row[0], row[3], row[7]), "energy": (row[4], row[5], row[6]),
            "fluid": (row[8], row[9], row[10]), "redstone": (row[11], row[12], row[13])}


def family_layout(row):
    info = family_info(row)
    present = [f for f in FAMILY_ORDER if info[f][2]]
    grids = dict((f, [0] * 6) for f in present)
    points = dict((f, []) for f in present)
    axis_face = 2
    for face in range(6):
        group = [f for f in present if (port_faces(info[f][0]) | info[f][1]) & (1 << face)]
        if group:
            axis_face = face
        for family, (x, y) in zip(group, GRID.get(len(group), ())):
            grids[family][face] = 1 + (x + 1) * 3 + y + 1
            points[family].append(grid_vector(face, x, y))
    bounds = {}
    for family, (x, y) in zip(present, GRID[len(present)]):
        coords = points[family] or [grid_vector(axis_face, x, y)]
        bounds[family] = tuple(map(min, zip(*coords))), tuple(map(max, zip(*coords)))
    return grids, bounds


def box_code(bounds):
    return 1 + sum((v + 1) * 3 ** i for i, v in enumerate(bounds[0] + bounds[1]))


def family_port_offset(appearance, family, face):
    code = family_layout(appearance)[0].get(family, (0,) * 6)[face]
    return grid_offset(face, code) if code else (0, 0, 0)


def grid_offset(face, code):
    return tuple(v * 3.0 / 16 for v in grid_vector(face, (code-1)//3-1, (code-1)%3-1))


def family_lane_boxes(layout, family):
    grids, bounds = layout
    if family not in bounds:
        return
    low, high = bounds[family]
    yield tuple(0.40625 + v * 3.0 / 16 for v in low), tuple(0.59375 + v * 3.0 / 16 for v in high)
    for face, code in enumerate(grids[family]):
        if code:
            normal = OFFSETS[face]
            low = tuple(0.0 if v < 0 else 0.5 if v else 0.4375 for v in normal)
            high = tuple(1.0 if v > 0 else 0.5 if v else 0.5625 for v in normal)
            yield shifted((low, high), grid_offset(face, code))


def pick_family(origin, direction, position, row):
    local = tuple(a-b for a,b in zip(origin, position))
    nearest, selected = 8., None
    layout = family_layout(row)
    for family in FAMILY_ORDER:
        for low, high in family_lane_boxes(layout, family):
            distance = ray_distance(local, direction, low, high, nearest)
            if distance is not None and (selected is None or distance < nearest):
                selected, nearest = family, distance
    return selected


def render_values(appearance):
    if len(appearance) <= 8:
        return legacy_render_values(appearance)
    info = family_info(appearance)
    grids, bounds = family_layout(appearance)
    boxes = [b for b in bounds.values() if b[0] != b[1] or list(bounds.values()).count(b) > 1]
    junction = None
    if boxes:
        junction = tuple(map(min, zip(*(b[0] for b in boxes)))), tuple(map(max, zip(*(b[1] for b in boxes))))
    values = [1, appearance[10], appearance[14], box_code(junction) if junction else 0]
    for family in FAMILY_ORDER:
        body = bounds.get(family)
        covered = junction and body and all(junction[0][i] <= body[0][i] <= body[1][i] <= junction[1][i] for i in range(3))
        values.extend((sum(v << (4*i) for i,v in enumerate(grids.get(family, ()))),
                       box_code(body) if body and not covered else 0, info[family][0]))
    # Keep legacy controllers disabled. Energy texture selection uses its real tier
    # through multi_energy_tier, separate from the legacy controller switch.
    return (0, appearance[1], appearance[2], 0) + (0,) * 9 + tuple(values) + (appearance[6],) + (appearance[15:19] + (0,) * 4)[:4]

