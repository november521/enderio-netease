from copy import deepcopy
import unittest

from server_fixture import BLOCK_ID, BlockEntityData, Container, Engine, Storage, chunk_entry


class SagMillIntegrationTests(unittest.TestCase):
    def test_generator_and_two_chests_run_the_mill_through_a_mixed_conduit(self):
        generator, pipe, mill = (8, 64, 8), (9, 64, 8), (10, 64, 8)
        feed, output = (9, 65, 8), (9, 63, 8)
        blocks = {generator: "enderio:stirling_generator", pipe: BLOCK_ID, mill: "enderio:sag_mill",
                  feed: "minecraft:chest", output: "minecraft:chest"}
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        engine.GetBlockNew = lambda pos, dim: {"name": blocks.get(pos, "minecraft:air")}
        states = {pos: {"enderio:active": False, "minecraft:cardinal_direction": "north"}
                  for pos in (generator, mill)}
        engine.GetBlockStates = lambda pos, dim: dict(states.get(pos, {}))
        engine.SetBlockStates = lambda pos, values, dim: states[pos].update(values)
        engine.block_entities.update({(0, pos): BlockEntityData() for pos in (generator, mill)})
        engine.block_entities[0, pipe] = BlockEntityData({BLOCK_ID: {"version": 1, "parts": {
            "enderio:energy": {"sides": {}},
            "enderio:item": {"sides": {
                "up": {"extract": True}, "west": {"extract": False},
                "east": {"insert": True, "extract": True, "extract_channel": "red"},
                "down": {"insert": True, "extract": False, "insert_channel": "red"},
            }},
        }}})
        power, items = {}, {}
        engine.register_block.side_effect = lambda block, provider: power.update({block: provider})
        engine.register_block_capability.side_effect = lambda block, kind, provider: items.update({block: provider})
        engine.create_storage = Storage
        engine.get_block_energy = lambda dim, pos, face: (
            power[blocks[pos]](dim, pos, face) if blocks.get(pos) in power else None)

        source, target = Container(feed, 0), Container(output, 0)
        source.inventory[0] = {"newItemName": "minecraft:ender_pearl", "count": 2}
        engine.containers = {(0, feed): source, (0, output): target}
        def lookup(dim, pos, face, kind):
            if blocks.get(pos) in items:
                return items[blocks[pos]](dim, pos, face)
            return engine.containers.get((dim, pos))
        engine.get_block_capability = lookup
        capacitor = {"newItemName": "enderio:basic_capacitor", "count": 1}
        slots = {generator: [{"newItemName": "minecraft:coal", "count": 1}, capacitor],
                 mill: [None] * 6 + [capacitor]}
        def write(stack, slot, pos, dim):
            slots[pos][slot] = deepcopy(stack) if stack and stack["count"] else None
            return True
        server.events["LoadServerAddonScriptsAfter"]({})
        for machine in (server.stirling, server.sag_mill):
            machine.items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(slots[pos][slot])
            machine.items.SpawnItemToContainer = write
            machine.items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(pipe), dimension=0))
        server.Update()
        server.transfer_items()
        self.assertEqual(source.total(), 0)
        self.assertEqual(slots[mill][0]["count"], 2)

        server.events["ServerBlockUseEvent"](dict(blockName=blocks[mill], playerId="player",
                                                   dimensionId=0, x=10, y=64, z=8))
        opening = server.messages[-1][2]
        self.assertEqual(opening["screen"], "enderio_sag_mill.sag_mill_screen")
        server.events["MachineMenuAction"](dict(__id__="player", session=opening["session"], option="ready"))
        active_seen = False
        for tick in range(300):
            server.Update()
            for pos in (generator, mill):
                server.events["ServerBlockEntityTickEvent"](dict(
                    blockName=blocks[pos], dimension=0, posX=pos[0], posY=64, posZ=8))
            if tick % 10 == 0:
                server.transfer_items()
            active_seen |= states[mill]["enderio:active"]
        self.assertTrue(active_seen)
        self.assertEqual(slots[mill], [None] * 6 + [capacitor])
        self.assertEqual(target.total(), 18)
        self.assertEqual(target.inventory[0]["newItemName"], "enderio:powdered_ender_pearl")
        snapshots = [state for _, event, state in server.messages
                     if event == "MachineMenuState" and "progress" in state]
        completed = [state["progress"] for state in snapshots if state["completed"]]
        self.assertEqual(completed, [1.0, 1.0])
        self.assertTrue(any(0 < state["progress"] < 1 for state in snapshots))
        self.assertEqual(snapshots[-1]["progress"], 0.0)
