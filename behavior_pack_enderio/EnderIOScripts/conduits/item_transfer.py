from EnderIOScripts.conduits.item_filter import accepts
from EnderIOScripts.conduits.item_routing import ordered_routes
from EnderIOScripts.item_stack import stack_count


ITEMS_PER_CYCLE = 32
TIER_BATCH = (0, ITEMS_PER_CYCLE, 64, 64)
TIER_TICKS = (0, 20, 20, 10)
TRANSFER_INTERVAL_SECONDS = 1.0


def move_to_target(source, source_slot, source_key, offered, destination, stash, fed_slots, source_keys):
    target, slots = destination
    moved = 0
    returning = target.container == source.container
    for target_slot, target_key in slots:
        if target_key == source_key or (not returning and target_key in source_keys):
            continue
        accepted = offered["count"] - stack_count(target.port.insert(target_slot, offered, simulate=True))
        if not accepted:
            continue
        extracted = source.port.extract(source_slot, accepted)
        if not extracted:
            return moved, True
        rejected = target.port.insert(target_slot, extracted)
        count = extracted["count"] - stack_count(rejected)
        moved += count
        if count and returning:
            fed_slots.add(target_key)
        if rejected:
            rejected = source.port.insert(source_slot, rejected)
            if rejected:
                stash(source_slot, rejected)
            # Re-evaluate the ports on the next cycle after a short write.
            return moved, True
        offered["count"] -= count
        if not offered["count"]:
            break
    return moved, False


def endpoint_slots(endpoint, slot_cache):
    key = endpoint.container, endpoint.container_face
    if key not in slot_cache:
        port = endpoint.port
        slot_cache[key] = [(slot, port.get_slot_key(slot)) for slot in port.get_slots()]
    return slot_cache[key]


def send_items(source, routes, stash, limit, source_slots, cursor, fed_slots, source_keys, slot_cache, source_tier):
    remaining = limit
    round_robin = cursor is not None
    extract_filter = source.config.get("extract_filter")
    budgets = [TIER_BATCH[tier] * TIER_TICKS[source_tier] // TIER_TICKS[tier] for _, tier in routes]
    for source_slot, source_key in source_slots:
        if source_key in fed_slots:
            continue
        offered = source.port.extract(source_slot, remaining, simulate=True)
        if not offered or (extract_filter is not None and not accepts(extract_filter, offered)):
            continue
        offered = dict(offered)
        index = cursor if round_robin and cursor < len(routes) else 0
        for offset in range(len(routes)):
            target_index = (index + offset) % len(routes)
            if not budgets[target_index]:
                continue
            target = routes[target_index][0]
            insert_filter = target.config.get("insert_filter")
            if insert_filter is not None and not accepts(insert_filter, offered):
                continue
            limited = dict(offered, count=min(offered["count"], budgets[target_index]))
            moved, abort = move_to_target(source, source_slot, source_key, limited,
                                          (target, endpoint_slots(target, slot_cache)), stash, fed_slots, source_keys)
            budgets[target_index] -= moved
            remaining -= moved
            if round_robin and moved:
                cursor = (target_index + 1) % len(routes)
            if abort or not remaining:
                return limit - remaining, cursor
            # ItemConduitTicker continues to the next source slot after
            # any successful insert, even without round-robin enabled.
            if moved:
                break
    return limit - remaining, cursor


def transfer_component(recovery, rotation, dimension, bundles, sources, targets_by_channel,
                       tier_at=None, fast_only=False):
    sent_by_inventory = {}
    tiers = {}

    def tier(position):
        if position not in tiers:
            tiers[position] = tier_at(position) if tier_at else 1
        return tiers[position]

    fed_slots = set()
    # IML port views and physical slot keys live only for this synchronous transfer operation.
    slot_cache = {}
    for source in sources:
        source_tier = tier(source.conduit)
        if not source_tier or (fast_only and source_tier != 3):
            continue
        source_location = (dimension, source.container)
        if source.config["extract_channel"] not in targets_by_channel or not recovery.can_transfer(source_location):
            continue
        source_slots = endpoint_slots(source, slot_cache)
        source_keys = frozenset(key for _, key in source_slots)
        sent_before = sent_by_inventory.get(source_keys, 0)
        remaining = TIER_BATCH[source_tier] - sent_before
        if remaining <= 0:
            continue
        targets = ordered_routes(source, targets_by_channel, bundles, tier)
        if targets:
            location = (dimension, source.conduit)
            cursor = rotation.get(location, {}).get(source.container_face, 0) if source.config["round_robin"] else None
            sent, next_cursor = send_items(
                source, targets,
                lambda slot, stack: recovery.stash(source_location, source.port, source.container_face, slot, stack),
                remaining, source_slots, cursor, fed_slots, source_keys, slot_cache, source_tier)
            if sent and next_cursor is not None:
                rotation.setdefault(location, {})[source.container_face] = next_cursor
            sent_by_inventory[source_keys] = sent_before + sent
