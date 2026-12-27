"""Visible bank faces in world coordinates, shared by the world model and the IO preview."""
from EnderIOScripts.block_faces import FACES, OFFSETS, adjacent
from EnderIOScripts.power import meter_level


HORIZONTAL = FACES[2:]
RIGHT = {"north": "west", "south": "east", "west": "south", "east": "north"}
MODES = ("none", "bar", "io")
# Bedrock's face UVs run left-to-right as seen from outside the bank.
TILES = ("1x1_full", "small_l", "small_r", "small_lr", "small_u", "small_d", "small_ud",
         "corner_tl", "corner_tr", "corner_bl", "corner_br", "side_t", "side_b", "side_l", "side_r", "full")


def front(facing):
    return FACES[FACES.index(facing) ^ 1]


def tile(x, y, width, height):
    if width == height == 1:
        return 0
    if height == 1:
        return 1 if x == 0 else 2 if x == width - 1 else 3
    if width == 1:
        return 4 if y == height - 1 else 5 if y == 0 else 6
    column = 0 if x == 0 else 1 if x == width - 1 else 2
    row = 0 if y == height - 1 else 1 if y == 0 else 2
    return ((7, 8, 11), (9, 10, 12), (13, 14, 15))[row][column]


def rectangles(positions, face):
    # Only complete rectangles share a text board. L-shaped patches keep independent displays.
    side = FACES.index(RIGHT[face])
    dx, _, dz = OFFSETS[side]
    while positions:
        start = positions.pop()
        stack, patch = [start], {}
        while stack:
            pos = stack.pop()
            patch[pos] = (pos[0] * dx + pos[2] * dz, pos[1])
            for i in (side, side ^ 1, 0, 1):
                point = adjacent(pos, i)
                if point in positions:
                    positions.remove(point)
                    stack.append(point)
        xs, ys = zip(*patch.values())
        left, bottom = min(xs), min(ys)
        width, height = max(xs) - left + 1, max(ys) - bottom + 1
        if len(patch) != width * height or max(width, height) > 16:
            for pos in patch:
                yield pos, (0, 1, 1)
        else:
            for pos, (x, y) in patch.items():
                x, y = x - left, y - bottom
                # A single owner near the centre also handles even-sized displays.
                owner = x == (width - 1) // 2 and y == (height - 1) // 2
                yield pos, (tile(x, y, width, height), width if owner else 0, height if owner else 0)


def build_layout(group, facing):
    # Rebuild only after placement, loading, a split, or a display change.
    panels = {}
    for pos, display in group.loaded.items():
        panels[pos] = display if display is not None else {front(facing(group.dim, pos)): "bar"}
    layout = {pos: {} for pos in panels}
    for face in HORIZONTAL:
        side = FACES.index(face)
        bars, screens = set(), set()
        for pos, modes in panels.items():
            if adjacent(pos, side) in group.cells:
                continue
            if modes.get(face) == "bar":
                bars.add(pos)
            elif modes.get(face) == "io":
                screens.add(pos)
        for start in sorted(bars):
            if start not in bars:
                continue
            column, pos = [], start
            while pos in bars and len(column) < 16:
                bars.remove(pos)
                column.append(pos)
                pos = adjacent(pos, 1)
            for offset, pos in enumerate(column):
                layout[pos][face] = ("bar", offset, len(column))
        for pos, size in rectangles(screens, face):
            layout[pos][face] = ("io",) + size
    return layout


def render(layout, energy, capacity, rates):
    result = {}
    for face, spec in layout.items():
        if spec[0] == "bar":
            _, offset, height = spec
            bottom = 3 if offset == 0 else 0
            top = 3 if offset == height - 1 else 0
            lit = meter_level(energy, capacity, height) + 3 - 16 * offset - bottom
            result[face] = ["bar", bottom, top, max(0, min(16 - bottom - top, lit))]
        else:
            result[face] = list(spec) + list(rates) if spec[2] else ["io", spec[1]]
    return result
