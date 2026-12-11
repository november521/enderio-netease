"""Per-colour analogue networks for the Ender IO redstone conduit."""
from collections import deque

from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.conduits.bundle import BUNDLE_BLOCKS, REDSTONE_PART
from EnderIOScripts.conduits.host_state import update_host
from EnderIOScripts.conduits.item_config import CHANNEL_FIELDS, CHANNELS, IO_FIELDS
from EnderIOScripts.conduits.redstone_output import OUTPUT_HOST, PROFILES, output_profile, output_state


DEFAULT = {"insert": False, "extract": True, "insert_channel": "green", "extract_channel": "red",
           "strong_output": False}
SOURCES = frozenset(("redstone_block", "redstone_wire", "redstone_torch", "unlit_redstone_torch",
                     "lever", "stone_button", "wooden_button", "lightning_rod", "target",
                     "observer", "daylight_detector", "daylight_detector_inverted", "detector_rail",
                     "trapped_chest", "tripwire_hook", "sculk_sensor", "calibrated_sculk_sensor",
                     "powered_repeater", "unpowered_repeater", "powered_comparator", "unpowered_comparator",
                     "lectern"))
CONSUMERS = frozenset(("piston", "sticky_piston", "moving_block", "moving_piston", "redstone_lamp",
                       "lit_redstone_lamp", "noteblock", "note_block", "dispenser", "dropper", "crafter",
                       "powered_rail", "golden_rail", "activator_rail", "redstone_ore", "lit_redstone_ore",
                       "deepslate_redstone_ore", "lit_deepslate_redstone_ore", "wooden_door", "trapdoor",
                       "fence_gate", "hopper", "tnt", "bell"))


def redstone_config(saved):
    return dict((field, saved.get(field, value)) for field, value in DEFAULT.items())


def redstone_config_change(saved, option, value):
    if option in IO_FIELDS + ("strong_output",) and type(value) is bool:
        return option, value
    if option in CHANNEL_FIELDS and value in CHANNELS:
        return option, value
    return None


def source_block(name):
    if not name or not name.startswith("minecraft:"):
        return False
    path = name.split(":", 1)[1]
    return path in SOURCES or path.endswith(("_button", "_pressure_plate", "_lightning_rod"))


def consumer_block(name):
    if not name or not name.startswith("minecraft:"):
        return False
    path = name.split(":", 1)[1]
    return path in CONSUMERS or path.endswith(("_door", "_trapdoor", "_copper_bulb", "_fence_gate")) or path == "copper_bulb"


class RedstoneNetwork(object):
    def __init__(self, network):
        self.network = network
        self.server = network.server
        self.nodes = {}
        self.endpoints = {}
        self.channels = {}
        self.external = set()
        self.groups = None
        self.native = {}

    def refresh(self, location, bundle, neighbors):
        part = (bundle or {}).get("parts", {}).get(REDSTONE_PART)
        if part is None:
            if location in self.nodes or self.server.block_at(*location) == OUTPUT_HOST:
                self.write_output(location, 0)
            self.forget(location)
            return
        sides = part["sides"]
        ports = []
        mask = 0
        for face, name in enumerate(neighbors):
            if not name or name in BUNDLE_BLOCKS or name == "minecraft:air":
                continue
            saved = sides.get(FACES[face], {})
            source = source_block(name)
            custom = not name.startswith("minecraft:")
            # A modded producer can be detected while on; remember it while the same block is off.
            machine = name in getattr(self.server, "machines", {})
            previous = self.nodes.get(location, ())
            known_source = custom and any(p[0] == face and p[1] == name and p[2] for p in previous)
            if custom and not machine:
                source = known_source or (self.server.redstone.GetStrength(adjacent(location[1], face), location[0]) or 0) > 0
            if source or consumer_block(name) or machine or saved.get("forced"):
                mask |= 1 << face
                ports.append((face, name, source or bool(saved.get("forced")), redstone_config(saved)))
        if location not in self.nodes:
            self.groups = None
        self.nodes[location] = ports
        if mask:
            self.endpoints[location] = mask
        else:
            self.endpoints.pop(location, None)

    def forget(self, location):
        if location in self.nodes:
            del self.nodes[location]
            self.groups = None
        self.endpoints.pop(location, None)
        self.channels.pop(location, None)
        self.external.discard(location)
        self.native.pop(location, None)

    def components(self):
        if self.groups is None:
            self.groups = []
            remaining = set(self.nodes)
            while remaining:
                queue = deque([remaining.pop()])
                group = []
                while queue:
                    dim, pos = queue.popleft()
                    group.append((dim, pos))
                    for face in range(6):
                        peer = (dim, adjacent(pos, face))
                        if peer in remaining:
                            remaining.remove(peer)
                            queue.append(peer)
                self.groups.append(group)
        return self.groups

    def signal(self, dim, pos, color):
        return self.channels.get((dim, pos), {}).get(color, 0)

    def active(self, dim, pos):
        return bool(self.channels.get((dim, pos)))

    def has_external_signal(self, dim, pos):
        return (dim, pos) in self.external

    def output_to(self, dim, pos):
        level = 0
        for face in range(6):
            peer = (dim, adjacent(pos, face))
            for side, name, is_source, config in self.nodes.get(peer, ()):
                if side == face ^ 1 and config["insert"]:
                    level = max(level, self.channels.get(peer, {}).get(config["insert_channel"], 0))
        return level

    def input_strength(self, dim, pos, face, name):
        peer = adjacent(pos, face)
        if name == "minecraft:redstone_block":
            return 15
        if name in ("minecraft:unlit_redstone_torch", "minecraft:unpowered_repeater"):
            return 0
        states = self.server.factory.CreateBlockState(self.server.level_id).GetBlockStates(peer, dim) or {}
        if name in ("minecraft:redstone_torch", "minecraft:powered_repeater"):
            strength = 15
        elif name == "minecraft:lever" and "open_bit" in states:
            strength = 15 if states["open_bit"] else 0
        elif name.endswith("_button") and "button_pressed_bit" in states:
            strength = 15 if states["button_pressed_bit"] else 0
        elif name in ("minecraft:observer", "minecraft:tripwire_hook") and "powered_bit" in states:
            strength = 15 if states["powered_bit"] else 0
        elif "redstone_signal" in states:
            strength = states["redstone_signal"]
        else:
            strength = self.server.redstone.GetStrength(peer, dim) or 0
        if not strength:
            return 0
        if name == "minecraft:redstone_wire":
            power, mask, _ = PROFILES[self.native.get((dim, pos), 0)]
            if mask & (1 << face) and strength <= power:
                return 0
        if name.endswith(("_repeater", "_comparator", ":observer")):
            # Repeater/comparator block-state direction points toward its input;
            # an observer's facing direction points toward its observing face.
            direction = states.get("minecraft:cardinal_direction")
            if direction is None and "direction" in states:
                direction = ("south", "west", "north", "east")[int(states["direction"]) % 4]
            if direction is None:
                direction = states.get("minecraft:facing_direction")
            if direction is None and "facing_direction" in states:
                direction = FACES[int(states["facing_direction"]) % 6]
            if direction is not None and direction != FACES[face]:
                return 0
        return max(0, min(15, int(strength)))

    def tick(self):
        external = set()
        for group in self.components():
            channels = {}
            for dim, pos in group:
                for face, name, is_source, config in self.nodes[(dim, pos)]:
                    if not is_source:
                        continue
                    level = self.input_strength(dim, pos, face, name)
                    if level:
                        external.add((dim, pos))
                        if config["extract"]:
                            color = config["extract_channel"]
                            channels[color] = max(level, channels.get(color, 0))
            for location in group:
                changed = bool(self.channels.get(location)) != bool(channels)
                self.channels[location] = channels
                if changed:
                    self.network.pending_ports.add(location)
                outputs = dict((face, (channels[config["insert_channel"]], config["strong_output"]))
                               for face, name, source, config in self.nodes[location]
                               if config["insert"] and config["insert_channel"] in channels)
                code = output_profile(outputs)
                if self.native.get(location) != code and self.write_output(location, code):
                    self.native[location] = code
        self.external = external

    def write_output(self, location, code):
        dim, pos = location
        block = self.server.block_at(dim, pos)
        if not code and block != OUTPUT_HOST:
            return True
        if block not in BUNDLE_BLOCKS:
            return False
        state_api = self.server.factory.CreateBlockState(self.server.level_id)
        original = state_api.GetBlockStates(pos, dim)
        bundle = self.network.read_bundle(dim, pos)
        if not original or bundle is None:
            return False
        if REDSTONE_PART not in bundle["parts"]:
            return False
        desired = output_state(code)
        if block == OUTPUT_HOST and all(original.get(k) == v for k, v in desired.items()):
            return True
        return update_host(self.network, dim, pos, block, OUTPUT_HOST, bundle, desired)
