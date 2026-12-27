"""Output-only FE over persisted charges. Never credit unconfirmed energy."""
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.machines.energy import output_port
from EnderIOScripts.machines.io_config import can_connect, mode_at


class GeneratorPort(object):
    def __init__(self, cells):
        self.cells = cells

    def get_energy_stored(self):
        return sum(min(limit, max(0, (data[key] or {}).get("energy", 0))) for data, key, limit in self.cells)

    def get_max_energy_stored(self):
        return sum(limit for _, _, limit in self.cells)

    def can_receive(self):
        return False

    def receive_energy(self, amount, simulate=False):
        return 0

    def can_extract(self):
        return True

    def extract_energy(self, amount, simulate=False):
        return self.take(amount, simulate, [])

    def take(self, amount, simulate, debits):
        total = 0
        for data, key, limit in self.cells:
            if total >= amount:
                break
            state = data[key] or {}
            stored = state.get("energy", 0)
            part = min(amount - total, stored, limit)
            if part <= 0:
                continue
            if not simulate:
                data[key] = dict(state, energy=stored - part)
                if (data[key] or {}).get("energy") != stored - part:
                    continue
                debits.append((data, key, part))
            total += part
        return total

    def push(self, server, dim, positions, faces=None):
        remaining = self.get_energy_stored()
        if not remaining:
            return
        ports = []
        seen = set()
        for pos, sides in positions:
            for side in sides:
                if faces and not can_connect(mode_at(faces, FACES[side])):
                    continue
                dest = adjacent(pos, side)
                if dest in seen:
                    continue
                port = output_port(server, dim, dest, side ^ 1)
                if port and port.can_receive() and port.receive_energy(remaining, True):
                    ports.append(port)
                    seen.add(dest)
        self.distribute(ports, remaining)

    def distribute(self, ports, remaining, record=None):
        for i, target in enumerate(ports):
            if not remaining:
                break
            count = len(ports) - i
            share = remaining if remaining <= count else remaining // count
            request = min(share, target.receive_energy(share, True))
            debits = []
            sent = self.take(request, False, debits)
            if not sent:
                continue
            accepted = target.receive_energy(sent)
            if record and accepted:
                record(i, accepted)
            remaining -= accepted
            refund = sent - accepted
            for data, key, part in reversed(debits):
                if refund <= 0:
                    break
                state = data[key]
                restored = min(refund, part)
                data[key] = dict(state, energy=state["energy"] + restored)
                refund -= restored
