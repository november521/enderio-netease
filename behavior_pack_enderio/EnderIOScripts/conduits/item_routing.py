from collections import defaultdict, deque, namedtuple

from EnderIOScripts.conduits.item_config import REDSTONE_CHANNEL, can_extract, read_item_config
from EnderIOScripts.conduits.item_filter import FILTER_FIELDS, compile_filter
from EnderIOScripts.conduits.ports import EXTRACT, FACES, INSERT, adjacent


ItemEndpoint = namedtuple("ItemEndpoint", "conduit container container_face port config")


def connected_bundles(start, find_sides, visited):
    bundles = {}
    queue = deque([start])
    visited.add(start)
    while queue:
        position = queue.popleft()
        sides = find_sides(position)
        if sides is None:
            continue
        bundles[position] = sides
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)
    return bundles


def collect_endpoints(bundles, ports_at, has_redstone_signal, has_channel_signal=None):
    sources = []
    targets_by_channel = defaultdict(list)
    signals = {}

    def signal(position, channel):
        key = position, channel
        if key not in signals:
            signals[key] = (has_channel_signal(position, channel) if has_channel_signal
                            else has_redstone_signal(position))
        return signals[key]

    for position, sides in bundles.items():
        for face, mode, port in ports_at(position, sides):
            target, target_face = adjacent(position, face), face ^ 1
            saved = sides.get(FACES[face], {})
            config = read_item_config(saved)
            for field in FILTER_FIELDS:
                if field in saved:
                    config[field] = compile_filter(saved[field])
            endpoint = ItemEndpoint(position, target, target_face, port, config)
            if mode & EXTRACT and can_extract(config, lambda: signal(position, config[REDSTONE_CHANNEL])):
                sources.append(endpoint)
            if mode & INSERT:
                targets_by_channel[config["insert_channel"]].append(endpoint)
    sources.sort(key=lambda source: (source.container, source.container_face))
    return sources, targets_by_channel


def path_properties(start, goals, bundles, tier_at):
    paths = {start: (0, tier_at(start))}
    remaining = set(goals)
    remaining.discard(start)
    queue = deque([start])
    while queue and remaining:
        position = queue.popleft()
        distance, tier = paths[position]
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            if neighbor in bundles and neighbor not in paths:
                neighbor_tier = tier_at(neighbor)
                if not neighbor_tier:
                    continue
                paths[neighbor] = distance + 1, min(tier, neighbor_tier)
                remaining.discard(neighbor)
                queue.append(neighbor)
    return paths


def ordered_routes(source, targets_by_channel, bundles, tier_at):
    targets = [target for target in targets_by_channel.get(source.config["extract_channel"], ())
               if target.container != source.container or source.config["self_feed"]]
    paths = path_properties(source.conduit, (target.conduit for target in targets), bundles, tier_at)

    def proximity(target):
        distance = sum(abs(a - b) for a, b in zip(source.container, target.container))
        return -target.config["priority"], paths[target.conduit][0], distance, target.container, target.container_face

    return [(target, paths[target.conduit][1])
            for target in sorted((target for target in targets if target.conduit in paths), key=proximity)]
