import unittest

from server_fixture import BLOCK_ID, BlockEntityData, Container, Engine, Storage, chunk_entry


class BundleMenuTests(unittest.TestCase):
    def test_shared_endpoint_has_independent_settings_and_filter_slots(self):
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        pipe, machine = (8, 64, 8), (9, 64, 8)
        engine.bundles.add((0, pipe))
        engine.block_entities[0, pipe] = BlockEntityData({BLOCK_ID: {
            "version": 1, "parts": {
                "enderio:item": {"sides": {"east": {"priority": 2}}},
                "enderio:energy": {"sides": {}}}}})
        engine.containers[0, machine] = Container(machine, 0, "test:powered_chest")
        receiver = Storage(100, 100, 0, BlockEntityData(), "energy")
        engine.get_block_energy = lambda dim, pos, face: receiver if pos == machine else None
        server.events["LoadServerAddonScriptsAfter"]({})
        server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(pipe), dimension=0))
        server.Update()

        action = server.events["ConduitPortAction"]
        action(dict(__id__="player", option="open", part="energy", position=list(pipe), face=5))
        state = server.messages[-1][2]
        self.assertEqual(state["parts"], ["item", "energy"])
        self.assertEqual((state["part"], state["priority"]), ("energy", 0))
        session = dict(__id__="player", session=state["session"])
        action(dict(session, option="ready"))
        action(dict(session, part="energy", option="priority_step", value=10))
        self.assertEqual(server.messages[-1][2]["priority"], 10)
        guard = dict(collectionType="netease_ui_container", collectionIndex=43, playerId="player")
        server.events["PlayerTryRemoveCustomContainerItemServerEvent"](guard)
        self.assertTrue(guard["cancel"])
        action(dict(session, part="energy", option="select_part", value="item"))
        self.assertEqual(server.messages[-1][2]["priority"], 2)
        action(dict(session, part="energy", option="priority_step", value=100))
        self.assertEqual(server.conduits.read_item_sides(0, pipe)["east"]["priority"], 2)
        self.assertEqual(server.conduits.read_energy_sides(0, pipe)["east"]["priority"], 10)
