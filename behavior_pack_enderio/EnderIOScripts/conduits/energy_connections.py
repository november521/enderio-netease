from collections import OrderedDict

from EnderIOScripts.block_faces import adjacent
from EnderIOScripts.conduits.ports import NON_ENDPOINT_BLOCKS


class EnergyConnections(object):
    """Track external capability faces separately from links to adjacent pipes."""

    def __init__(self, network):
        self.network = network
        self.candidates = OrderedDict()
        self.endpoints = {}

    def forget(self, location):
        self.candidates.pop(location, None)
        self.endpoints.pop(location, None)

    def refresh(self, location, neighbors):
        faces = tuple(face for face, name in enumerate(neighbors) if name not in NON_ENDPOINT_BLOCKS)
        if faces:
            self.candidates[location] = faces
        else:
            self.candidates.pop(location, None)
        return self.check(location, faces)

    def check(self, location, faces):
        dim, pos = location
        server = self.network.server
        mask = sum(1 << face for face in faces if server.energy_port(dim, adjacent(pos, face), face ^ 1) is not None)
        if self.endpoints.get(location, 0) == mask:
            return False
        if mask:
            self.endpoints[location] = mask
        else:
            self.endpoints.pop(location, None)
        self.network.energy.invalidate()
        return True

    def probe(self, budget):
        for _ in range(min(budget, len(self.candidates))):
            location, faces = self.candidates.popitem(last=False)
            self.candidates[location] = faces
            if self.check(location, faces):
                self.network.pending_ports.add(location)
