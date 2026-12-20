import unittest

from server_fixture import BLOCK_ID, BlockEntityData, Container, Engine, Storage, chunk_entry


class BundleMenuTests(unittest.TestCase):
    def test_four_family_port_keeps_settings_and_native_slots_with_their_selected_part(self):
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        pipe, endpoint = (8, 64, 8), (9, 64, 8)
        engine.bundles.add((0, pipe))
        families = ("enhanced_item", "energy", "ender_fluid", "redstone")
        engine.block_entities[0, pipe] = BlockEntityData({BLOCK_ID: {
            "version": 2, "parts": {"enderio:" + part: {"sides": {}} for part in families}}})
        # The trapped chest is a redstone source; the fixture also supplies its sided capabilities.
        engine.containers[0, endpoint] = Container(endpoint, 0, "minecraft:trapped_chest")
        receiver = Storage(100, 100, 0, BlockEntityData(), "energy")
        engine.get_block_energy = lambda dim, pos, face: receiver if pos == endpoint else None
        engine.get_block_fluid_handler = lambda dim, pos, face: object() if pos == endpoint else None
        server.events["LoadServerAddonScriptsAfter"]({})
        server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(pipe), dimension=0))
        server.Update()
        action = server.events["ConduitPortAction"]
        action(dict(__id__="player", option="open", position=list(pipe), face=5, part="redstone"))
        state = server.messages[-1][2]
        self.assertEqual(set(state["parts"]), {"item", "energy", "fluid", "redstone"})
        self.assertEqual((state["item_tier"], state["fluid_tier"]), (2, 3))
        session = dict(__id__="player", session=state["session"])
        action(dict(session, option="ready"))
        action(dict(session, part="redstone", option="strong_output", value=True))
        action(dict(session, part="redstone", option="extract_channel", value="blue"))
        action(dict(session, part="redstone", option="select_part", value="fluid"))
        guard = dict(collectionType="netease_ui_container", collectionIndex=43, playerId="player")
        server.events["PlayerTryRemoveCustomContainerItemServerEvent"](guard)
        self.assertTrue(guard["cancel"])
        action(dict(session, part="fluid", option="extract_channel", value="red"))
        action(dict(session, part="fluid", option="select_part", value="item"))
        action(dict(session, part="item", option="extract_redstone_channel", value="cyan"))
        action(dict(session, part="fluid", option="extract_channel", value="black"))
        action(dict(session, part="item", option="select_part", value="redstone"))
        reopened = server.messages[-1][2]
        self.assertEqual((reopened["strong_output"], reopened["extract_channel"]), (True, "blue"))
        self.assertEqual(server.conduits.read_part_sides(0, pipe, "fluid")["east"]["extract_channel"], "red")
        self.assertEqual(server.conduits.read_item_sides(0, pipe)["east"],
                         {"extract_redstone_channel": "cyan", "extract_redstone_control": "always_active"})

    def test_fluid_port_can_be_reopened_from_the_bundle_after_disabling_both_modes(self):
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        pipe, tank = (8, 64, 8), (9, 64, 8)
        engine.bundles.add((0, pipe))
        engine.block_entities[0, pipe] = BlockEntityData({BLOCK_ID: {
            "version": 2, "parts": {"enderio:pressurized_fluid": {"sides": {}}}}})
        engine.containers[0, tank] = Container(tank, 0, "minecraft:cauldron")
        engine.get_block_fluid_handler = lambda dim, pos, face: object() if pos == tank else None
        server.events["LoadServerAddonScriptsAfter"]({})
        server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(pipe), dimension=0))
        server.Update()

        action = server.events["ConduitPortAction"]
        action(dict(__id__="player", option="open", position=list(pipe), face=5, part="fluid"))
        state = server.messages[-1][2]
        self.assertEqual((state["part"], state["fluid_tier"], state["extract_redstone_control"]),
                         ("fluid", 2, "never_active"))
        session = dict(__id__="player", session=state["session"], part="fluid")
        action(dict(session, option="ready"))
        action(dict(session, option="extract_channel", value="blue"))
        action(dict(session, option="round_robin", value=True, request_id=1))
        self.assertTrue(server.messages[-1][2]["rejected"])
        action(dict(session, option="extract", value=False))
        action(dict(session, option="close"))
        self.assertFalse(server.conduits.menu.open_face("player", 0, pipe, 5, "fluid", visible_only=True))
        self.assertTrue(server.conduits.menu.open_face("player", 0, pipe, 5))
        reopened = server.messages[-1][2]
        self.assertEqual((reopened["part"], reopened["extract"], reopened["insert"], reopened["extract_channel"]),
                         ("fluid", False, False, "blue"))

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
