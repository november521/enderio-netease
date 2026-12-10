from copy import deepcopy
import unittest
from unittest.mock import Mock

from server_fixture import BLOCK_ID, BlockEntityData, Container, Engine, Storage, chunk_entry


class AlloyIntegrationTests(unittest.TestCase):
    def test_stirling_powers_adjacent_smelter_and_native_menu_tracks_result(self):
        self.run_smelter(False)

    def test_shared_item_and_energy_conduits_fuel_generator_and_power_smelter(self):
        self.run_smelter(True)

    def run_smelter(self, use_bundle):
        generator = (8, 64, 8)
        smelter = (10 if use_bundle else 9, 64, 8)
        blocks = {generator: "enderio:stirling_generator", smelter: "enderio:alloy_smelter"}
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        ports = {}
        engine.register_block.side_effect = lambda block, port: ports.update({block: port})
        engine.create_storage = Storage
        def get_energy(dim, pos, face):
            provider = ports.get(blocks.get(pos))
            return provider(dim, pos, face) if provider else None

        engine.get_block_energy = get_energy
        engine.GetBlockNew = lambda pos, dim: {"name": blocks.get(pos, "minecraft:air")}
        states = {pos: {"enderio:active": False, "minecraft:cardinal_direction": "north"} for pos in blocks}
        engine.GetBlockStates = lambda pos, dim: dict(states[pos])
        engine.SetBlockStates = lambda pos, value, dim: states[pos].update(value)
        for pos in blocks:
            engine.block_entities[0, pos] = BlockEntityData()

        def stack(item, count=1):
            return {"newItemName": item, "count": count}

        capacitor = stack("enderio:basic_capacitor")
        slots = {generator: [stack("minecraft:coal"), capacitor], smelter: [
            stack("minecraft:iron_ingot"), None, stack("minecraft:copper_ingot"), None, capacitor]}

        def write(item, slot, pos, dim):
            slots[pos][slot] = deepcopy(item) if item and item.get("count", 0) else None
            return True

        server.events["LoadServerAddonScriptsAfter"]({})
        for machine in server.machines.values():
            machine.items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(slots[pos][slot])
            machine.items.SpawnItemToContainer = write
            machine.items.GetItemBasicInfo = Mock(return_value={"maxStackSize": 64})

        if use_bundle:
            pipe, supply = (9, 64, 8), (9, 65, 8)
            blocks[pipe], blocks[supply] = BLOCK_ID, "minecraft:chest"
            chest = Container(supply, 0)
            chest.inventory[0] = slots[generator][0]
            slots[generator][0] = None
            engine.containers[0, supply] = chest
            engine.sided_item_ports[0, generator] = {"east": server.stirling.fuel_port(0, generator, "east")}
            engine.block_entities[0, pipe] = BlockEntityData({BLOCK_ID: {
                "version": 1, "parts": {"enderio:energy": {"sides": {}}, "enderio:item": {
                    "sides": {"west": {"insert": True, "extract": False}}}}}})
            server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(pipe), dimension=0))
            server.Update()
            server.transfer_items()
            self.assertEqual(chest.total(), 0)
            self.assertEqual(slots[generator][0]["newItemName"], "minecraft:coal")

        server.events["ServerBlockUseEvent"](dict(
            blockName=blocks[smelter], playerId="player", dimensionId=0, x=smelter[0], y=64, z=8))
        opened = server.messages[-1][2]
        self.assertTrue(opened["open"])
        self.assertEqual(opened["screen"], "enderio_alloy.alloy_smelter_screen")
        server.events["MachineMenuAction"](dict(__id__="player", session=opened["session"], option="ready"))
        active_seen = False
        for _ in range(200):
            server.Update()
            for pos in (generator, smelter):
                server.events["ServerBlockEntityTickEvent"](dict(
                    blockName=blocks[pos], dimension=0, posX=pos[0], posY=pos[1], posZ=pos[2]))
            active_seen |= bool(states[smelter]["enderio:active"])

        self.assertTrue(active_seen)
        self.assertTrue(any(event == "MachineMenuState" and state.get("installed")
                            for _, event, state in server.messages))
        self.assertIsNone(slots[generator][0])
        self.assertEqual(slots[smelter][:3], [None, None, None])
        self.assertEqual(slots[smelter][3]["newItemName"], "enderio:conductive_alloy_ingot")
        self.assertEqual(slots[smelter][3]["count"], 2)
        self.assertEqual(slots[smelter][4], capacitor)
