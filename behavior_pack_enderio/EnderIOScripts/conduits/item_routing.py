from collections import defaultdict, deque, namedtuple

from EnderIOScripts.conduits.item_config import can_extract, read_item_config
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


def collect_endpoints(bundles, ports_at, has_redstone_signal):
    sources = []
    targets_by_channel = defaultdict(list)
    signals = {}

    def signal(position):
        if position not in signals:
            signals[position] = has_redstone_signal(position)
        return signals[position]

    for position, sides in bundles.items():
        for face, mode, port in ports_at(position, sides):
            target, target_face = adjacent(position, face), face ^ 1
            saved = sides.get(FACES[face], {})
            config = read_item_config(saved)
            for field in FILTER_FIELDS:
                if field in saved:
                    config[field] = compile_filter(saved[field])
            endpoint = ItemEndpoint(position, target, target_face, port, config)
            if mode & EXTRACT and can_extract(config, lambda: signal(position)):
                sources.append(endpoint)
            if mode & INSERT:
                targets_by_channel[config["insert_channel"]].append(endpoint)
    sources.sort(key=lambda source: (source.container, source.container_face))
    return sources, targets_by_channel


def path_lengths(start, goals, bundles):
    distances = {start: 0}
    remaining = set(goals)
    remaining.discard(start)
    queue = deque([start])
    while queue and remaining:
        position = queue.popleft()
        distance = distances[position] + 1
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            if neighbor in bundles and neighbor not in distances:
                distances[neighbor] = distance
                remaining.discard(neighbor)
                queue.append(neighbor)
    return distances


def ordered_destinations(source, targets_by_channel, bundles):
    targets = [target for target in targets_by_channel.get(source.config["extract_channel"], ())
               if target.container != source.container or source.config["self_feed"]]
    if len(targets) < 2:
        return targets

    by_priority = defaultdict(list)
    for target in targets:
        by_priority[target.config["priority"]].append(target)
    tied = [target.conduit for group in by_priority.values() if len(group) > 1 for target in group]
    distances = path_lengths(source.conduit, tied, bundles)

    def proximity(target):
        distance = sum(abs(a - b) for a, b in zip(source.container, target.container))
        return distances[target.conduit], distance, target.container, target.container_face

    ordered = []
    for priority in sorted(by_priority, reverse=True):
        group = by_priority[priority]
        if len(group) > 1:
            group.sort(key=proximity)
        ordered.extend(group)
    return ordered
