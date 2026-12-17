import json
import os
from pathlib import Path
import unittest

from pack_paths import BEHAVIOR, RESOURCES, ROOT
from server_fixture import BlockEntityData, Engine


IML_PACK = Path(os.environ.get("IML_BEHAVIOR_PACK", ROOT.parent / "Industrial Mod Lib" /
                               "behavior_packs/industrial_mod_lib"))
BLOCK = "enderio:creative_power"
SOURCE = (8, 64, 8)
TICK = dict(blockName=BLOCK, dimension=0, posX=8, posY=64, posZ=8)


class CreativePowerTests(unittest.TestCase):
    def test_block_item_texture_and_drop(self):
        block = json.loads((BEHAVIOR / "netease_blocks/creative_power.json").read_bytes())["minecraft:block"]
        self.assertEqual(block["description"], {"identifier": BLOCK, "category": "enderio"})
        components = block["components"]
        self.assertTrue(components["netease:block_entity"]["tick"])
        self.assertNotIn("netease:block_container", components)
        loot = json.loads((BEHAVIOR / components["minecraft:loot"]).read_bytes())
        self.assertEqual(loot["pools"][0]["entries"][0]["name"], BLOCK)
        atlas = json.loads((RESOURCES / "textures/terrain_texture.json").read_bytes())["texture_data"]
        texture = components["minecraft:material_instances"]["*"]["texture"]
        self.assertTrue((RESOURCES / (atlas[texture]["textures"] + ".png")).is_file())
        order = json.loads((ROOT / "docs/java-creative-order.json").read_bytes())
        self.assertEqual(order.count(BLOCK), 1)
        self.assertFalse((BEHAVIOR / "netease_recipes/creative_power.json").exists())


@unittest.skipUnless(IML_PACK.is_dir(), "IML pack required")
class CreativePowerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server(IML_PACK)
        self.addCleanup(self.server.Destroy)
        self.blocks = {SOURCE: BLOCK}
        self.engine.GetBlockNew = lambda pos, dim: {"name": self.blocks.get(pos, "minecraft:air")}
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.iml = self.server.iml

    def test_all_sides_supply_power_indefinitely_and_never_receive(self):
        for face in ("down", "up", "north", "south", "west", "east"):
            port = self.iml.get_block_energy(0, SOURCE, face)
            self.assertTrue(port.can_extract())
            self.assertFalse(port.can_receive())
            self.assertEqual(port.receive_energy(1000), 0)
            self.assertEqual(port.get_max_energy_stored(), 2147483647)
            self.assertEqual(port.extract_energy(42, simulate=True), 42)
            self.assertEqual(port.extract_energy(2147483647), 1073741823)
            self.assertEqual(port.get_energy_stored(), 1073741823)
        del self.blocks[SOURCE]
        self.assertIsNone(self.iml.get_block_energy(0, SOURCE, "west"))

    def test_direct_power_respects_machine_capacitor_and_capacity(self):
        target = (8, 63, 8)
        self.blocks[target] = "enderio:alloy_smelter"
        self.engine.block_entities[0, target] = BlockEntityData()
        self.server.alloy.items.GetContainerItem = lambda *args: None
        self.server.events["ServerBlockEntityTickEvent"](TICK)
        self.server.alloy.items.GetContainerItem = lambda *args: {"newItemName": "enderio:basic_capacitor", "count": 1}
        port = self.iml.get_block_energy(0, target, "up")
        self.assertEqual(port.get_energy_stored(), 0)
        self.server.events["ServerBlockEntityTickEvent"](TICK)
        self.assertGreater(port.get_max_energy_stored(), 0)
        self.assertEqual(port.get_energy_stored(), port.get_max_energy_stored())

    def test_three_conduit_tiers_limit_simultaneous_output(self):
        sinks = {}
        entries = []
        for name, dx, dz, rate in (("energy", 1, 0, 8000), ("enhanced_energy", -1, 0, 48000),
                                   ("ender_energy", 0, 1, 192000)):
            pipe, sink = (8 + dx, 64, 8 + dz), (8 + dx * 2, 64, 8 + dz * 2)
            self.blocks[pipe] = "enderio:" + name + "_conduit"
            self.blocks[sink] = "test:sink"
            self.engine.block_entities[0, pipe] = BlockEntityData()
            entries.append(dict(blockName=self.blocks[pipe], posX=pipe[0], posY=64, posZ=pipe[2]))
            sinks[sink] = self.iml.create_storage(1000000, 1000000, 0), rate
        self.iml.register_block("test:sink", lambda dim, pos, face: sinks[pos][0])
        self.server.events["ChunkLoadedServerEvent"](dict(dimension=0, chunkPosX=0, chunkPosZ=0, blockEntities=entries))
        self.server.Update()
        for tick in (1, 2):
            self.server.events["ServerBlockEntityTickEvent"](TICK)
            for port, rate in sinks.values():
                self.assertEqual(port.get_energy_stored(), rate * tick)
