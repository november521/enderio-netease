"""Encode native Bedrock redstone producers without multiplying every host's states."""
from itertools import combinations

from EnderIOScripts.block_faces import FACES


OUTPUT_HOST = "enderio:redstone_conduit"
OUTPUT_STATES = ("enderio:signal_low", "enderio:signal_mid", "enderio:signal_high")
# A block permutation can specify one power level and at most one strongly powered face.
# Index profiles instead of giving all 128 bundle compositions six 16-valued fields.
PROFILES = [(0, 0, None)]
for level in range(1, 16):
    for face in range(6):
        PROFILES.append((level, 1 << face, None))
        PROFILES.append((level, 1 << face, face))
    for first, second in combinations(range(6), 2):
        PROFILES.append((level, (1 << first) | (1 << second), None))
for mask in range(1, 64):
    if (15, mask, None) not in PROFILES:
        PROFILES.append((15, mask, None))
for face in range(6):
    for other in range(6):
        if face != other:
            PROFILES.append((15, (1 << face) | (1 << other), face))
PROFILE_CODES = dict((profile, index) for index, profile in enumerate(PROFILES))


def output_state(code):
    return dict(zip(OUTPUT_STATES, (code % 16, (code // 16) % 15, code // 240)))


def output_profile(outputs):
    """Choose only configured faces; never energize a disabled or weaker neighbor."""
    if not outputs:
        return 0
    groups = {}
    for face, (strength, strong) in outputs.items():
        if strength:
            mask, strong_faces = groups.get(strength, (0, []))
            groups[strength] = (mask | (1 << face), strong_faces + ([face] if strong else []))
    candidates = []
    for strength, (mask, strong_faces) in groups.items():
        if len(groups) == 1 and len(strong_faces) <= 1:
            exact = (strength, mask, strong_faces[0] if strong_faces else None)
            if exact in PROFILE_CODES:
                return PROFILE_CODES[exact]
        # Only enumerate subsets of the requested output, at most 63.
        subset = mask
        while subset:
            for strong_face in [None] + strong_faces:
                code = PROFILE_CODES.get((strength, subset, strong_face))
                if code is not None:
                    candidates.append((bin(subset).count("1"), strong_face is not None, strength, -code))
            subset = (subset - 1) & mask
    return -max(candidates)[-1] if candidates else 0


def producer_component(profile):
    level, mask, strong_face = profile
    producer = {"power": level, "connected_faces": [face for i, face in enumerate(FACES) if mask & (1 << i)]}
    if strong_face is not None:
        producer["strongly_powered_face"] = FACES[strong_face]
    return {"minecraft:redstone_producer": producer}
