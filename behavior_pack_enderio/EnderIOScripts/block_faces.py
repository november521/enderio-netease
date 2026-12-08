# NetEase Facing order. Adjacent pairs are opposite faces.
FACES = ("down", "up", "north", "south", "west", "east")
OFFSETS = ((0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0))


def adjacent(position, face):
    return tuple(coordinate + step for coordinate, step in zip(position, OFFSETS[face]))
