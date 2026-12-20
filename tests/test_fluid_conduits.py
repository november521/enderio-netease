from copy import deepcopy
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pack_paths import BEHAVIOR
from server_fixture import BlockEntityData, Engine


IML_BEHAVIOR = os.environ.get("IML_BEHAVIOR_PACK", BEHAVIOR.parents[1] / "Industrial Mod Lib"
                              / "behavior_packs" / "industrial_mod_lib")
with patch.object(sys, "path", [str(IML_BEHAVIOR), str(BEHAVIOR)] + sys.path):
    try:
        from IndustrialModLibScripts.fluids import FluidStack, try_fluid_transfer
    except ModuleNotFoundError as error:
        if error.name != "IndustrialModLibScripts":
            raise
        raise unittest.SkipTest("Set IML_BEHAVIOR_PACK to the IML 0.3.0 behavior pack for fluid integration tests")
    from IndustrialModLibScripts.fluids.capability.templates.tank import FluidTank, MultiTankHandler
    from IndustrialModLibScripts.fluids.capability.wrappers.legacy import as_handler
    from EnderIOScripts.block_faces import FACES, adjacent
    from EnderIOScripts.conduits.bundle import FLUID_PARTS
    from EnderIOScripts.conduits.fluid import FluidNetwork, fluid_config, fluid_config_change
    from EnderIOScripts.conduits.fluid_returns import WORLD_KEY


WATER = "minecraft:water"
LAVA = "minecraft:lava"


class Tank:
    def __init__(self, amount=0, fluid=WATER, capacity=16000, accepts=True):
        self.amount = amount
        self.fluid = fluid
        self.capacity = capacity
        self.accepts = accepts
        self.commit_limit = capacity

    def get_capacity(self):
        return self.capacity

    def get_fluid(self):
        return (self.fluid, self.amount) if self.amount else None

    def drain(self, fluid, amount, simulate=False):
        drained = min(self.amount, amount) if self.fluid == fluid else 0
        if not simulate:
            self.amount -= drained
        return drained

    def fill(self, fluid, amount, simulate=False):
        if not self.accepts or (self.amount and self.fluid != fluid):
            return 0
        filled = min(amount, self.capacity - self.amount)
        if not simulate and filled:
            filled = min(self.commit_limit, filled)
            self.fluid = fluid
            self.amount += filled
        return filled


class Network:
    def __init__(self):
        self.server = self
        self.iml = SimpleNamespace(create_fluid_stack=FluidStack, try_fluid_transfer=try_fluid_transfer)
        self.factory = SimpleNamespace(CreateExtraData=lambda _: self)
        self.level_id = "test"
        self.tanks = {}
        self.bundles = {}
        self.fluid_endpoints = {}
        self.signals = set()
        self.data = {}

    def GetExtraData(self, key):
        return deepcopy(self.data.get(key))

    def SetExtraData(self, key, value):
        self.data[key] = deepcopy(value)
        return True

    def has_channel_signal(self, dimension, pos, channel):
        return (dimension, pos, channel) in self.signals

    def has_loaded_bundle(self, dimension, pos):
        return (dimension, pos) in self.bundles

    def read_bundle(self, dimension, pos):
        return self.bundles.get((dimension, pos))

    def fluid_port(self, dimension, pos, face):
        port = self.tanks.get((dimension, pos, face))
        return port if hasattr(port, "get_tanks") else as_handler(port)

    def add(self, x, tier, dimension=0):
        pos = (x, 10, 0)
        self.bundles[dimension, pos] = {"parts": {FLUID_PARTS[tier - 1]: {"sides": {}}}}
        return pos

    def attach(self, pos, face, tank, config, dimension=0):
        part = next(iter(self.bundles[dimension, pos]["parts"].values()))
        part["sides"][FACES[face]] = config
        self.fluid_endpoints[dimension, pos] = self.fluid_endpoints.get((dimension, pos), 0) | (1 << face)
        self.tanks[dimension, adjacent(pos, face), face ^ 1] = tank
        return tank


class FluidTests(unittest.TestCase):
    def setUp(self):
        self.world = Network()
        self.network = FluidNetwork(self.world)
        self.extract = {"extract_redstone_control": "always_active"}
        self.insert = {"extract": False, "insert": True}

    def test_tiers_path_bottleneck_and_aggregate_source_budget(self):
        for tier, expected in ((1, 200), (2, 1000), (3, 8000)):
            with self.subTest(tier=tier):
                world = Network()
                start, _, end = [world.add(i, t) for i, t in enumerate((3, tier, 3))]
                world.attach(start, 4, Tank(16000), self.extract)
                target = world.attach(end, 5, Tank(), self.insert)
                FluidNetwork(world).tick()
                self.assertEqual(target.amount, expected)

        for x in range(6):
            pos = self.world.add(x, 1)
            self.world.attach(pos, 1, Tank(), self.insert)
        source = self.world.attach((0, 10, 0), 4, Tank(1500), self.extract)
        self.network.tick()
        self.assertEqual(source.amount, 500)

    def test_sensor_channels_priorities_capacity_and_unloading(self):
        start, middle, end = [self.world.add(x, 2) for x in range(3)]
        settings = {"extract_redstone_control": "active_with_signal", "extract_redstone_channel": "blue"}
        source = self.world.attach(start, 4, Tank(700), settings)
        near = self.world.attach(start, 1, Tank(), self.insert)
        preferred = self.world.attach(end, 5, Tank(capacity=550), dict(self.insert, priority=5))
        mismatch = self.world.attach(end, 0, Tank(), dict(self.insert, insert_channel="purple", priority=10))
        self.world.signals.add((0, start, "red"))
        self.network.tick()
        self.assertEqual(source.amount, 700)
        self.world.signals.add((0, start, "blue"))
        self.network.tick()
        self.assertEqual((source.amount, near.amount, preferred.amount, mismatch.amount), (0, 150, 550, 0))
        self.world.bundles.pop((0, middle))
        self.world.tanks.pop((0, adjacent(start, 1), 0))
        preferred.amount = 0
        source.amount = 100
        self.network.tick()
        self.assertEqual((source.amount, preferred.amount), (100, 0))

    def test_wrong_fluid_and_unconfigured_ports_leave_the_source_untouched(self):
        pos = self.world.add(0, 1)
        settings = {}
        source = self.world.attach(pos, 4, Tank(500, LAVA), settings)
        target = self.world.attach(pos, 5, Tank(100), self.insert)
        self.network.tick()
        settings.update(self.extract)
        self.network.tick()
        self.assertEqual((source.amount, target.amount, target.fluid), (500, 100, WATER))
        target.amount = 0
        self.network.tick()
        self.assertEqual(target.get_fluid(), (LAVA, 200))

    def test_restart_delivers_only_unaccepted_amount_from_extract_only_source(self):
        pos = self.world.add(0, 1)
        source = self.world.attach(pos, 4, Tank(200, accepts=False), self.extract)
        target = self.world.attach(pos, 5, Tank(), self.insert)
        target.commit_limit = 25
        self.network.tick()
        self.assertEqual((source.amount, target.amount), (0, 25))
        record = next(iter(self.world.data[WORLD_KEY].values()))
        self.assertEqual(record["amount"], 175)
        target.commit_limit = 200
        restarted = FluidNetwork(self.world)
        restarted.tick()
        restarted.tick()
        self.assertEqual((source.amount, target.amount, self.world.data[WORLD_KEY]), (0, 200, {}))

    def test_only_implemented_settings_can_be_changed(self):
        self.assertEqual(fluid_config({})["extract_redstone_control"], "never_active")
        self.assertEqual(fluid_config_change({"priority": 9998}, "priority_step", 10), ("priority", 9999))
        self.assertIsNone(fluid_config_change({}, "extract_redstone_channel", True))
        self.assertIsNone(fluid_config_change({}, "round_robin", True))

    def test_multiple_tanks_share_route_budget_and_try_compatible_contents(self):
        pos = self.world.add(0, 1)
        data = {}
        def tank(key, allowed=None):
            return FluidTank(lambda: data, key, 1000, allowed_fluids=allowed)
        oil, water_a, water_b = tank("oil"), tank("water_a"), tank("water_b")
        variant = FluidStack(WATER, 150, {"demo:grade": ["blue", 3]})
        oil.fill(FluidStack("test:oil", 500))
        water_a.fill(variant)
        water_b.fill(variant)
        self.world.attach(pos, 4, MultiTankHandler([oil, water_a, water_b]), self.extract)
        target = self.world.attach(pos, 5, tank("target", [WATER]), self.insert)
        self.network.tick()
        received = target.get_fluid_in_tank(0)
        self.assertTrue(received.same_fluid_and_components(variant))
        self.assertEqual((received.amount, oil.get_fluid_in_tank(0).amount,
                          water_a.get_fluid_in_tank(0).amount, water_b.get_fluid_in_tank(0).amount),
                         (200, 500, 0, 100))

    def test_first_tank_gets_to_try_all_paths_before_second_tank(self):
        data = {}
        water = FluidTank(lambda: data, "water", 1000)
        lava = FluidTank(lambda: data, "lava", 1000)
        water.fill(FluidStack(WATER, 1000))
        lava.fill(FluidStack(LAVA, 200))
        start = self.world.add(0, 1)
        self.world.attach(start, 4, MultiTankHandler([water, lava]), self.extract)
        hot = FluidTank(lambda: data, "hot", 1000, allowed_fluids=[LAVA])
        self.world.attach(start, 1, hot, dict(self.insert, priority=10))
        targets = [self.world.attach(self.world.add(i, 1), 1, Tank(), self.insert) for i in range(1, 6)]
        self.network.tick()
        self.assertEqual([t.amount for t in targets], [200] * 5)
        self.assertEqual((water.get_fluid_in_tank(0).amount, lava.get_fluid_in_tank(0).amount), (0, 200))

    def test_restart_preserves_components_after_a_short_write(self):
        pos = self.world.add(0, 1)
        data = {}
        variant = FluidStack(WATER, 200, {"demo:mixture": ["green", 3]})
        data["source"] = variant.to_record()
        source = FluidTank(lambda: data, "source", 1000, can_fill=False)

        class ShortTank(FluidTank):
            limit = 25

            def fill(self, stack, simulate=False):
                if not simulate:
                    stack = stack.copy_with_amount(min(stack.amount, self.limit))
                return super().fill(stack, simulate)

        target = ShortTank(lambda: data, "target", 1000)
        self.world.attach(pos, 4, source, self.extract)
        self.world.attach(pos, 5, target, self.insert)
        self.network.tick()
        record = next(iter(self.world.data[WORLD_KEY].values()))
        self.assertEqual((record["components"], record["amount"]), (variant.components, 175))
        target.limit = 200
        FluidNetwork(self.world).tick()
        delivered = target.get_fluid_in_tank(0)
        self.assertTrue(delivered.same_fluid_and_components(variant))
        self.assertEqual((delivered.amount, source.get_fluid_in_tank(0).amount, self.world.data[WORLD_KEY]),
                         (200, 0, {}))


class FluidLifecycleTests(unittest.TestCase):
    def test_loaded_machine_faces_feed_vanilla_cauldron_through_registered_timer(self):
        engine = Engine()
        server = engine.load_server(IML_BEHAVIOR)
        self.addCleanup(server.Destroy)
        timers = {}
        engine.AddRepeatedTimer = lambda interval, action: timers.setdefault(interval, action)
        pipe, source_pos, pot = (3, 64, 3), (3, 65, 3), (4, 64, 3)
        pipe_id = "enderio:fluid_conduit"
        blocks = {pipe: pipe_id, source_pos: "test:tank", pot: "minecraft:cauldron"}
        engine.GetBlockNew = lambda pos, dim: {"name": blocks.get(pos, "minecraft:air")}
        engine.block_entities[0, pipe] = BlockEntityData()
        engine.block_entities[0, pot] = {"PotionId": {"__value__": -1}}
        levels = {"cauldron_liquid": "water", "fill_level": 0}
        engine.GetBlockStates = lambda pos, dim: levels if pos == pot else {}

        def set_levels(pos, states, dim):
            self.assertEqual((dim, pos), (0, pot))
            levels.update(states)
            return True

        engine.SetBlockStates = set_levels
        custom = {}
        engine.GetBlockTileEntityCustomData = lambda pos, key, dim: custom.get((dim, pos, key))

        def set_custom(pos, key, value, dim):
            custom[dim, pos, key] = value
            return True

        engine.SetBlockTileEntityCustomData = set_custom
        tank = Tank(1000)
        library = server.factory.GetSystem("fe", "energy")
        library.register_block_capability("test:tank", "fluid", lambda dim, pos, face:
                                          tank if (dim, pos, face) == (0, source_pos, "down") else None)
        server.events["LoadServerAddonScriptsAfter"]({})
        load = dict(dimension=0, chunkPosX=0, chunkPosZ=0, blockEntities=[
            dict(blockName=pipe_id, posX=pipe[0], posY=pipe[1], posZ=pipe[2])])
        server.events["ChunkLoadedServerEvent"](load)
        server.Update()
        net = server.conduits
        net.set_part_port_field(0, pipe, FACES.index("up"), "fluid", "extract_redstone_control", "always_active")
        net.set_part_port_field(0, pipe, FACES.index("east"), "fluid", "insert", True)
        for _ in range(6):
            timers[0.25]()
        self.assertEqual((tank.amount, levels["fill_level"]), (0, 6))
        self.assertEqual(net.fluid_endpoints[0, pipe], (1 << FACES.index("up")) | (1 << FACES.index("east")))

        # The same loaded timer now moves a vanilla two-level pot into an empty
        # pot. Re-resolve both through IML just as a second mod would.
        blocks[source_pos] = "minecraft:cauldron"
        engine.block_entities[0, source_pos] = {"PotionId": -1}
        source_states = dict(cauldron_liquid="water", fill_level=2)
        levels["fill_level"] = 0
        custom.clear()
        all_states = {source_pos: source_states, pot: levels}
        engine.GetBlockStates = lambda pos, dim: dict(all_states[pos])

        def change_state(pos, states, dim):
            all_states[pos].update(states)
            return True

        engine.SetBlockStates = change_state
        source = library.get_block_fluid_handler(0, source_pos, "down")
        target = library.get_block_fluid_handler(0, pot, "west")
        for expected in ((133, 200), (0, 333), (0, 333)):
            timers[0.25]()
            self.assertEqual((source.get_fluid_in_tank(0).amount, target.get_fluid_in_tank(0).amount), expected)
        self.assertEqual((source_states["fill_level"], levels["fill_level"]), (0, 2))
