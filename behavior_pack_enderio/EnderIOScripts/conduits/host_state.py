from EnderIOScripts.conduits.bundle import BUNDLE_DATA_KEY, CONTENT_PAGE, CONTENT_STATE, content_state


def update_host(network, dimension, position, block, host, bundle, properties=None):
    server = network.server
    if server.block_at(dimension, position) != block:
        return False
    state_api = server.factory.CreateBlockState(server.level_id)
    original = state_api.GetBlockStates(position, dimension)
    data = server.block_entities.GetBlockEntityData(dimension, position)
    if not original or CONTENT_STATE not in original or data is None:
        return False
    previous = data[BUNDLE_DATA_KEY]
    state = content_state(bundle, host)
    changed = dict(original) if block == host else {}
    changed[CONTENT_STATE] = state % 16
    if CONTENT_PAGE in original or state >= 16:
        changed[CONTENT_PAGE] = state // 16
    changed.update(properties or {})
    location = dimension, position
    network.changing_content.add(location)
    try:
        if block != host and not server.blocks.SetBlockNew(position, {"name": host, "aux": 0}, 0, dimension):
            return False
        if state_api.SetBlockStates(position, changed, dimension):
            # Fetch the new instance: NetEase can recreate the block entity on either call.
            data = server.block_entities.GetBlockEntityData(dimension, position)
            if data is not None:
                data[BUNDLE_DATA_KEY] = bundle
                if data[BUNDLE_DATA_KEY] == bundle:
                    return True
        if block != host:
            server.blocks.SetBlockNew(position, {"name": block, "aux": 0}, 0, dimension)
        state_api.SetBlockStates(position, original, dimension)
        data = server.block_entities.GetBlockEntityData(dimension, position)
        if data is not None and previous is not None:
            data[BUNDLE_DATA_KEY] = previous
        return False
    finally:
        network.changing_content.discard(location)
