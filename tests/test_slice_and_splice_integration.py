from copy import deepcopy
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from pack_paths import ROOT
from server_fixture import BlockEntityData, Container, Engine


IML_PACK = os.environ.get("IML_BEHAVIOR_PACK", ROOT.parent / "Industrial Mod Lib" / "behavior_packs" / "industrial_mod_lib")
SLICER = "enderio:slice_and_splice"
GENERATOR = "enderio:stirling_generator"


def stack(name, count=1, **fields):
    return dict(newItemName=name, count=count, **fields)


class SlicerIntegrationTests(unittest.TestCase):
    def test_registered_ports_power_and_automate_a_batch_from_the_machine_menu(self):
        if not (Path(IML_PACK) / "IndustrialModLibScripts").is_dir():
            self.skipTest("Set IML_BEHAVIOR_PACK to run the two-pack integration test")
        engine = Engine()
        server = engine.load_server(IML_PACK)
        self.addCleanup(server.Destroy)
        pos, gen, feed, output = (8, 64, 8), (7, 64, 8), (8, 64, 7), (8, 63, 8)
        blocks = {pos: SLICER, gen: GENERATOR, feed: "test:feed", output: "test:collector"}
        engine.GetBlockNew = lambda p, d: {"name": blocks.get(p, "minecraft:air")}
        for p in (pos, gen):
            engine.block_entities[0, p] = BlockEntityData()
        states = {p: {"enderio:active": False, "minecraft:cardinal_direction": "north"} for p in (pos, gen)}
        engine.GetBlockStates = lambda p, d: dict(states.get(p, {}))
        engine.SetBlockStates = lambda p, s, d: states[p].update(s)
        cap = stack("enderio:basic_capacitor")
        slots = {pos: [None] * 10, gen: [stack("minecraft:coal", 2), deepcopy(cap)]}
        server.events["LoadServerAddonScriptsAfter"]({})
        machine = server.machines[SLICER]
        def write(item, slot, p, dim):
            slots[p][slot] = deepcopy(item) if item and item["count"] else None
            return True
        for device in (server.stirling, machine):
            device.items.GetContainerItem = lambda p, slot, d, full: deepcopy(slots[p][slot])
            device.items.SpawnItemToContainer = write
            device.items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        tags = {"enderio:energetic_alloy_ingot": ["c:ingots/energetic_alloy"], "enderio:silicon": ["c:silicon"]}
        machine.items.GetItemTags = lambda name, aux=0: tags.get(name, [])
        source, sink = Container(feed, 0), Container(output, 0)
        source.inventory = dict(enumerate([
            deepcopy(cap), stack("enderio:energetic_alloy_ingot", 2), stack("minecraft:skull", newAuxValue=2),
            stack("enderio:silicon", 2), stack("enderio:basic_capacitor"), stack("minecraft:iron_axe", durability=5),
            stack("minecraft:shears", durability=3)]))
        server.iml.register_block_capability("test:feed", "item", lambda *args: source)
        server.iml.register_block_capability("test:collector", "item", lambda *args: sink)
        server.events["ServerBlockUseEvent"](dict(blockName=SLICER, playerId="player", dimensionId=0,
                                                   x=8, y=64, z=8))
        opening = server.messages[-1][2]
        self.assertEqual(opening["screen"], machine.screen)
        self.assertEqual(len(opening["input_rules"]), 6)
        action = server.events["MachineMenuAction"]
        session = {"__id__": "player", "session": opening["session"], "position": list(pos)}
        action(dict(session, option="ready"))
        for face in ("north", "north", "down"):
            action(dict(session, option="cycle_io", face=face))
        paused_at = None
        for tick in range(1200):
            if tick in (350, 380):
                action(dict(session, option="redstone", value="never_active" if tick == 350 else "always_active"))
            server.Update()
            for p in (gen, pos):
                server.events["ServerBlockEntityTickEvent"](dict(
                    blockName=blocks[p], dimension=0, posX=p[0], posY=p[1], posZ=p[2]))
            if tick in (350, 379):
                spent = engine.block_entities[0, pos][SLICER]["task"]["spent"]
                if paused_at is None:
                    paused_at = spent
                else:
                    self.assertEqual(spent, paused_at)
            if sink.total():
                break
        self.assertGreater(paused_at, 0)
        self.assertEqual(source.total(), 0)
        self.assertEqual(sink.inventory[0]["newItemName"], "enderio:zombie_electrode")
        self.assertEqual(sink.total(), 1)
        self.assertEqual(slots[pos][:6], [None] * 6)
        self.assertEqual([slots[pos][i]["durability"] for i in (6, 7)], [4, 2])
        self.assertEqual(slots[pos][9], cap)
        snapshots = [s for _, event, s in server.messages if event == "MachineMenuState" and "progress" in s]
        self.assertTrue(any(0 < s["progress"] < 1 for s in snapshots))
        self.assertEqual([s["progress"] for s in snapshots if s["completed"]], [1.0])

    def test_sword_awards_the_enderman_head_only_on_a_successful_direct_kill_roll(self):
        engine = Engine()
        server = engine.load_server()
        self.addCleanup(server.Destroy)
        api = server.factory
        api.GetPlayerList = lambda: ["attacker", "player_target"]
        api.GetMinecraftEnum = Mock(return_value=Mock(ItemPosType=Mock(CARRIED=2)))
        item = Mock()
        item.GetPlayerItem.return_value = stack("enderio:dark_steel_sword")
        api.CreateItem = lambda player: item
        api.CreateEngineType = lambda entity: Mock(GetEngineTypeStr=lambda: "minecraft:enderman")
        server.CreateEngineItemEntity = Mock()
        drop = server.head_drops
        random_module = drop.drop.__globals__["random"]
        killed = dict(id="victim", attacker="attacker", cause="entity_attack")
        with patch.object(random_module, "random", return_value=0.07):
            server.events["MobDieEvent"](killed)
            server.CreateEngineItemEntity.assert_not_called()
        with patch.object(random_module, "random", return_value=0.0699):
            server.events["MobDieEvent"](dict(killed, cause="projectile"))
            server.events["MobDieEvent"](dict(killed, id="player_target"))
            server.CreateEngineItemEntity.assert_not_called()
            server.events["MobDieEvent"](killed)
            server.CreateEngineItemEntity.assert_called_once_with(stack("enderio:enderman_head", newAuxValue=0), 0, (8, 64, 8))
            server.events["PlayerDieEvent"](dict(killed, id="player_target"))
            self.assertEqual(server.CreateEngineItemEntity.call_args.args[0]["newItemName"], "minecraft:player_head")
            item.GetPlayerItem.return_value = stack("minecraft:iron_sword")
            server.events["MobDieEvent"](killed)
            self.assertEqual(server.CreateEngineItemEntity.call_count, 2)
