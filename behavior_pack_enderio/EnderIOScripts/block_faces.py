# NetEase Facing order. Adjacent pairs are opposite faces.
FACES = ("down", "up", "north", "south", "west", "east")
OFFSETS = ((0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0))
# Heading at which a NetEase actor's block model lines up with the world axes.
BLOCK_ACTOR_YAW = 180
BODY_YAW = {"north": 0.0, "east": 90.0, "south": 180.0, "west": -90.0}


def adjacent(position, face):
    return tuple(coordinate + step for coordinate, step in zip(position, OFFSETS[face]))
