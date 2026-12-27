from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.machines.io_config import can_connect, mode_at


def output_port(server, dimension, target, face, exclude=None):
    # A generator can feed a conduit. Only route endpoints exclude other conduits.
    if server.block_at(dimension, target) in (None, "minecraft:air", exclude):
        return None
    return server.iml.get_block_energy(dimension, target, FACES[face])


def push_energy(server, dimension, position, storage, faces=None):
    """Distribute one output budget among loaded neighbors that accept energy."""
    remaining = storage.get_energy_stored()
    receivers = []
    for face, name in enumerate(FACES):
        if faces and not can_connect(mode_at(faces, name)):
            continue
        target = adjacent(position, face)
        port = output_port(server, dimension, target, face ^ 1)
        if port is not None and port.can_receive() and port.receive_energy(remaining, simulate=True):
            receivers.append(port)

    for index, receiver in enumerate(receivers):
        if not remaining:
            break
        count = len(receivers) - index
        share = remaining if remaining <= count else remaining // count
        accepted = receiver.receive_energy(share)
        if accepted:
            remaining -= storage.extract_energy(accepted)
