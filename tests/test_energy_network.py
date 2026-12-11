import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pack_paths import BEHAVIOR
from server_fixture import BlockEntityData, Engine, Storage

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.block_faces import FACES, adjacent
    from EnderIOScripts.conduits.energy import EnergyNetwork, RATES, energy_config, energy_config_change


class EnergyRoutingTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.nodes = {}
        self.sides = {}
        self.targets = {}
        self.energy_endpoints = {}
        self.redstone = False
        server = SimpleNamespace(
            conduits=self, chunks=self.engine, energy_port=self.energy_port,
            has_redstone_signal=lambda dimension, position: self.redstone,
        )
        self.network = EnergyNetwork(server)

    def has_channel_signal(self, dimension, position, channel):
        return self.redstone

    def energy_tier(self, dimension, position):
        if self.engine.CheckChunkState(dimension, position):
            return self.nodes.get((dimension, position), 0)
        return 0

    def has_loaded_bundle(self, dimension, position):
        return (dimension, position) in self.nodes and self.engine.CheckChunkState(dimension, position)

    def read_energy_sides(self, dimension, position):
        if self.energy_tier(dimension, position):
            return self.sides.get((dimension, position), {})
        return None

    def energy_port(self, dimension, position, face):
        if self.engine.CheckChunkState(dimension, position):
            return self.targets.get((dimension, position, FACES[face]))
        return None

    def node(self, x, tier=1, z=0):
        pos = x, 64, z
        self.nodes[0, pos] = tier
        return pos

    def attach(self, position, face, priority=0, capacity=1000000):
        index = FACES.index(face)
        location = 0, position
        self.energy_endpoints[location] = self.energy_endpoints.get(location, 0) | (1 << index)
        self.sides.setdefault(location, {})[face] = {"priority": priority}
        storage = Storage(capacity, capacity, 0, BlockEntityData(), "energy")
        self.targets[0, adjacent(position, index), FACES[index ^ 1]] = storage
        return storage

    def test_three_tiers_limit_real_and_simulated_pushes_without_storage(self):
        for tier, rate in enumerate(RATES[1:], start=1):
            with self.subTest(tier=tier):
                start = self.node(tier * 5, tier)
                sink = self.attach(start, "east")
                source = self.network.port(0, start, "west")
                self.assertEqual(source.receive_energy(500000, simulate=True), rate)
                self.assertEqual(sink.get_energy_stored(), 0)
                self.assertEqual(source.receive_energy(500000), rate)
                self.assertEqual(sink.get_energy_stored(), rate)
                self.assertEqual(source.get_energy_stored(), 0)
                self.assertEqual(source.extract_energy(rate), 0)

    def test_mixed_tier_path_caps_each_receiver_and_preserves_source_budget(self):
        start = self.node(0, 2)
        self.node(1, 1)
        end = self.node(2, 3)
        high = self.attach(end, "east", priority=10)
        low = self.attach(start, "up")
        source = self.network.port(0, start, "west")
        self.assertEqual(source.receive_energy(99999), 48000)
        self.assertEqual(high.get_energy_stored(), 8000)
        self.assertEqual(low.get_energy_stored(), 40000)

    def test_equal_priority_prefers_nearest_and_skips_source(self):
        start = self.node(0)
        end = self.node(1)
        upstream = self.attach(start, "west", priority=100)
        closer = self.attach(start, "south", capacity=5000)
        farther = self.attach(end, "east")
        source = self.network.port(0, start, "west")
        self.assertEqual(source.receive_energy(7000), 7000)
        self.assertEqual(upstream.get_energy_stored(), 0)
        self.assertEqual(closer.get_energy_stored(), 5000)
        self.assertEqual(farther.get_energy_stored(), 2000)

    def test_config_defaults_redstone_gate_and_stale_capability(self):
        start = self.node(0)
        sink = self.attach(start, "up")
        source = self.network.port(0, start, "west")
        self.assertEqual(energy_config({}), dict(insert=True, extract=True, priority=0,
                                                 extract_redstone_channel="red", extract_redstone_control="always_active"))
        self.assertEqual(energy_config_change({}, "extract_redstone_channel", "blue"),
                         ("extract_redstone_channel", "blue"))
        self.assertIsNone(energy_config_change({}, "insert_channel", "green"))
        saved = self.sides[0, start]["west"] = {"extract_redstone_control": "active_with_signal"}
        self.assertEqual(source.receive_energy(12), 0)
        self.redstone = True
        self.assertEqual(source.receive_energy(12), 12)
        saved.update(extract=False)
        self.assertFalse(source.can_receive())
        self.assertTrue(source.can_extract())
        self.assertEqual(source.receive_energy(12), 0)
        saved.update(insert=False)
        self.assertIsNone(self.network.port(0, start, "west"))
        del self.nodes[0, start]
        self.assertEqual(source.receive_energy(12), 0)
        self.assertEqual(sink.get_energy_stored(), 12)

    def test_item_only_gap_and_unload_never_bridge_energy(self):
        start = self.node(15)
        for x in range(16, 33):
            self.node(x)
        sink = self.attach((32, 64, 0), "east")
        source = self.network.port(0, start, "west")
        self.assertEqual(source.receive_energy(50), 50)
        self.engine.unloaded.add((0, 1, 0))
        self.assertEqual(source.receive_energy(50), 0)
        self.engine.unloaded.clear()
        self.nodes[0, (16, 64, 0)] = 0
        self.network.invalidate()
        self.assertEqual(source.receive_energy(50), 0)
        self.assertEqual(sink.get_energy_stored(), 50)
        self.nodes[0, (16, 64, 0)] = 1
        self.network.invalidate()
        self.assertEqual(source.receive_energy(50), 50)

    def test_shortest_path_is_used_even_when_longer_detour_has_higher_rate(self):
        start = self.node(0, 3)
        self.node(1, 1)
        end = self.node(2, 3)
        for x in range(3):
            self.node(x, 3, z=1)
        sink = self.attach(end, "east")
        source = self.network.port(0, start, "west")
        self.assertEqual(source.receive_energy(192000), 8000)
        self.assertEqual(sink.get_energy_stored(), 8000)


class EnergyLifecycleTests(unittest.TestCase):
    def test_engine_unload_reload_and_break_invalidate_cached_energy_paths(self):
        from_block = "enderio:energy_conduit"
        sink_id = "test:energy_sink"
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        positions = [(x, 64, 0) for x in range(15, 33)]
        sink_pos = (33, 64, 0)
        blocks = {pos: from_block for pos in positions}
        blocks[sink_pos] = sink_id
        engine.GetBlockNew = lambda pos, dim: {"name": blocks.get(pos, "minecraft:air")}
        for pos in positions:
            engine.block_entities[0, pos] = BlockEntityData()
        sink = Storage(8000, 8000, 0, BlockEntityData(), "energy")
        providers = {sink_id: lambda dim, pos, face: sink}
        engine.register_block.side_effect = lambda name, port: providers.update({name: port})

        def get_energy(dim, pos, face):
            provider = providers.get(blocks.get(pos))
            return provider(dim, pos, face) if provider else None

        engine.get_block_energy = get_energy
        server.events["LoadServerAddonScriptsAfter"]({})

        def load_chunk(cx):
            entries = [dict(blockName=from_block, posX=x, posY=y, posZ=z)
                       for x, y, z in positions if x // 16 == cx]
            server.events["ChunkLoadedServerEvent"](dict(
                dimension=0, chunkPosX=cx, chunkPosZ=0, blockEntities=entries))
            server.Update()

        for cx in (0, 1, 2):
            load_chunk(cx)
        port = get_energy(0, positions[0], "west")
        self.assertEqual(port.receive_energy(40), 40)

        engine.unloaded.add((0, 1, 0))
        server.events["ChunkAcquireDiscardedServerEvent"](dict(dimension=0, chunkPosX=1, chunkPosZ=0))
        self.assertEqual(port.receive_energy(40), 0)
        engine.unloaded.clear()
        load_chunk(1)
        self.assertEqual(port.receive_energy(40), 40)

        broken = (24, 64, 0)
        del blocks[broken]
        server.events["BlockRemoveServerEvent"](dict(fullName=from_block, dimension=0, x=24, y=64, z=0))
        self.assertEqual(port.receive_energy(40), 0)
        self.assertEqual(sink.get_energy_stored(), 80)

        # A placement event can precede its readable block entity by a tick.
        # An empty route cached during that interval must not isolate the line.
        del engine.block_entities[0, broken]
        blocks[broken] = from_block
        server.events["ServerPlaceBlockEntityEvent"](dict(
            blockName=from_block, dimension=0, posX=24, posY=64, posZ=0))
        server.Update()
        self.assertEqual(port.receive_energy(40), 0)
        engine.block_entities[0, broken] = BlockEntityData()
        server.transfer_items()
        server.Update()
        self.assertEqual(port.receive_energy(40), 40)
