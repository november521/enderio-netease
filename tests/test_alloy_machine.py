from copy import deepcopy
import unittest
from unittest.mock import Mock

from server_fixture import BlockEntityData, Container, Engine, Storage


POSITION = (8, 64, 8)
BLOCK = "enderio:alloy_smelter"
ENERGY = "enderio:alloy_energy"


def stack(name, count=1):
    return {"newItemName": name, "newAuxValue": 0, "count": count}


def can_store(value):
    if isinstance(value, dict):
        return all(isinstance(key, str) and can_store(item) for key, item in value.items())
    if isinstance(value, list):
        return all(type(item) is type(value[0]) and can_store(item) for item in value)
    return isinstance(value, (bool, int, float, str))


class SmelterBlockEntityData(BlockEntityData):
    """Model the SDK rejecting a whole assignment while the tick keeps running."""
    def __init__(self):
        super().__init__()
        self.rejected_keys = []
        self.reject_next = None

    def __setitem__(self, key, value):
        if self.reject_next and self.reject_next(key, value):
            self.reject_next = None
        elif not can_store(value):
            self.rejected_keys.append(key)
        else:
            super().__setitem__(key, deepcopy(value))

    def __getitem__(self, key):
        return deepcopy(super().__getitem__(key))


class AlloySmelterTest(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.engine.create_storage = Storage
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.machine = self.server.alloy
        self.engine.containers[0, POSITION] = Container(POSITION, 0, BLOCK)
        self.data = SmelterBlockEntityData()
        self.engine.block_entities[0, POSITION] = self.data
        self.slots = [None, None, None, None, stack("enderio:basic_capacitor")]
        self.machine.items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(self.slots[slot])
        self.machine.items.SpawnItemToContainer = self.write
        self.machine.items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        self.machine.native_recipes.recipes = Mock()
        self.machine.native_recipes.recipes.GetRecipesByInput.side_effect = lambda name, tag, aux, limit: (
            [{"minecraft:recipe_furnace": {"output": "minecraft:iron_ingot:0"}}]
            if name in ("minecraft:raw_iron", "minecraft:iron_ore") else [])
        self.states = {"enderio:active": False, "minecraft:cardinal_direction": "west"}
        self.engine.GetBlockStates = lambda pos, dim: self.states.copy()
        self.engine.SetBlockStates = lambda pos, states, dim: self.states.update(states)
        self.data[ENERGY] = 0

    def tearDown(self):
        self.server.Destroy()
        self.assertEqual(self.data.rejected_keys, [])

    def write(self, replacement, slot, position, dimension):
        self.slots[slot] = deepcopy(replacement) if replacement.get("count") else None
        return True

    def tick(self, count=1):
        for _ in range(count):
            self.server.Update()
            self.server.events["ServerBlockEntityTickEvent"](
                dict(blockName=BLOCK, dimension=0, posX=8, posY=64, posZ=8))

    def test_stack_of_iron_ore_advances_and_finishes_with_two_empty_slots(self):
        self.slots[0] = stack("minecraft:iron_ore", 64)
        self.data[BLOCK] = {"mode": "furnace", "redstone": "always_active", "faces": {"up": "disable"}}
        energy = self.machine.energy_port(0, POSITION, "west")
        self.assertEqual(energy.receive_energy(33000), 33000)
        self.tick(2)
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 40)
        self.tick(73)
        self.assertEqual(self.slots[0], stack("minecraft:iron_ore", 61))
        self.assertEqual(self.slots[3], stack("minecraft:iron_ingot", 3))
        self.tick(21 * 75)
        self.assertEqual(self.slots[:4], [None, None, None, stack("minecraft:iron_ingot", 64)])
        self.assertEqual(energy.get_energy_stored(), 0)
        self.assertEqual(self.data[BLOCK]["faces"], {"up": "disable"})

    def test_menu_sends_paid_steps_and_completion_between_regular_snapshots(self):
        self.slots[0] = stack("minecraft:iron_ore", 6)
        self.data[ENERGY] = 3000
        menus = self.server.machine_menus
        menus.can_use = lambda *args: True
        menus.open(self.machine, "p", 0, POSITION)
        session = dict(__id__="p", session=menus.sessions["p"].serial)
        menus.on_action(dict(session, option="ready"))
        self.tick(75)
        states = [s for _, event, s in self.server.messages if event == "MachineMenuState" and not s.get("open")]
        self.assertAlmostEqual(states[0]["progress_step"], 2 / 75)
        self.assertNotIn("inputs", states[0])
        self.assertEqual([s["progress"] for s in states if s.get("completed")], [1.0])
        self.assertEqual(self.slots[3]["count"], 3)
        menus.on_action(dict(session, option="close"))
        self.server.messages.clear()
        self.tick(8)
        self.assertFalse(any(e == "MachineMenuState" for _, e, _ in self.server.messages))

    def test_old_partially_paid_alloy_with_empty_middle_slot_resumes(self):
        iron, copper = "minecraft:iron_ingot", "minecraft:copper_ingot"
        product = stack("enderio:conductive_alloy_ingot", 2)
        self.slots[:3] = [stack(iron), None, stack(copper)]
        # Seed the old format as if delivered by an existing world on load.
        dict.__setitem__(self.data, BLOCK, {
            "mode": "alloys", "redstone": "always_active", "faces": {"west": "pull"},
            "task": {"mode": "alloys", "inputs": [[iron, 0], None, [copper, 0]], "consume": [1, 0, 1],
                     "output": product, "energy": 3200, "spent": 1200}})
        self.data[ENERGY] = 2000
        self.tick(100)
        self.assertEqual(self.slots[:4], [None, None, None, product])
        self.assertEqual(self.data[ENERGY], 0)
        self.assertEqual(self.data[BLOCK]["mode"], "alloys")
        self.assertEqual(self.data[BLOCK]["faces"], {"west": "pull"})

    def test_mode_cycles_per_press_even_before_next_menu_sync(self):
        for expected in ("alloys", "furnace", "all"):
            self.machine.on_menu_action(self.data, "cycle_mode", None)
            self.assertEqual(self.data[BLOCK]["mode"], expected)

    def test_engine_refusing_first_progress_save_does_not_drain_energy(self):
        self.slots[0] = stack("minecraft:raw_iron")
        self.data[ENERGY] = 1500
        self.data.reject_next = lambda key, value: key == BLOCK
        self.tick()
        self.assertEqual(self.data[ENERGY], 1500)
        self.tick(75)
        self.assertEqual(self.slots[:4], [None, None, None, stack("minecraft:iron_ingot")])
        self.assertEqual(self.data[ENERGY], 0)

    def test_rejected_completion_keeps_both_batches_of_three_alloy_inputs(self):
        inputs = ["minecraft:redstone", "enderio:conductive_alloy_ingot", "minecraft:gold_ingot"]
        self.slots[:3] = [stack(item, 2) for item in inputs]
        self.data[ENERGY] = 9600
        self.tick(239)
        self.data.reject_next = lambda key, value: key == BLOCK and "task" not in value
        self.tick()
        self.assertIsNone(self.data.reject_next)
        self.assertEqual(self.slots[:3], [stack(item, 2) for item in inputs])
        self.assertIsNone(self.slots[3])
        self.tick()
        self.assertEqual(self.slots[:3], [stack(item) for item in inputs])
        self.assertEqual(self.slots[3], stack("enderio:energetic_alloy_ingot", 2))
        self.assertEqual(self.data[ENERGY], 4800)
        self.tick(239)
        self.assertEqual(self.slots[3]["count"], 2)
        self.tick()
        self.assertEqual(self.slots[:4], [None, None, None, stack("enderio:energetic_alloy_ingot", 4)])
        self.assertEqual(self.data[ENERGY], 0)

    def test_failed_rollback_persists_full_refund_and_resumes_paid_batch(self):
        ore = dict(stack("minecraft:raw_iron", 2), userData={"history": [1, "custom"]})
        self.slots[0] = deepcopy(ore)
        self.data[ENERGY] = 1500
        self.server.CreateEngineItemEntity = Mock(return_value="-1")

        def reject_product_and_refund(value, slot, pos, dim):
            if slot == 3 or (slot == 0 and value["count"] > 0):
                return False
            return self.write(value, slot, pos, dim)

        self.machine.items.SpawnItemToContainer = reject_product_and_refund
        self.tick(75)
        self.assertIsNone(self.slots[0])
        self.assertIsNone(self.slots[3])
        self.assertEqual(self.data[ENERGY], 0)
        self.server.CreateEngineItemEntity.assert_called_once()
        self.data = deepcopy(self.data)
        self.engine.block_entities[0, POSITION] = self.data
        self.machine.items.SpawnItemToContainer = self.write
        self.machine.on_menu_action(self.data, "redstone", "never_active")
        self.tick()
        self.assertEqual(self.slots[0], ore)
        self.machine.on_menu_action(self.data, "redstone", "always_active")
        self.tick(2)
        self.assertEqual(self.slots[:4], [None, None, None, stack("minecraft:iron_ingot", 2)])
        self.assertEqual(self.data[ENERGY], 0)

    def test_real_native_furnace_result_batched_right_to_left_and_restored_after_reload(self):
        self.slots[:3] = [stack("minecraft:raw_iron", 2), None, stack("minecraft:raw_iron", 2)]
        storage = self.machine.energy_port(0, POSITION, "west")
        self.assertEqual(storage.receive_energy(1500), 1500)
        self.tick(30)
        saved = deepcopy(self.data)
        self.assertEqual(saved[BLOCK]["task"]["spent"], 600)
        self.machine.on_menu_action(saved, "redstone", "never_active")
        self.engine.block_entities[0, POSITION] = saved
        self.tick(20)
        self.assertEqual(saved[ENERGY], 900)
        self.machine.on_menu_action(saved, "redstone", "always_active")
        self.tick(45)
        self.assertEqual(self.slots[:4], [stack("minecraft:raw_iron"), None, None, stack("minecraft:iron_ingot", 3)])
        self.assertEqual(saved[ENERGY], 0)

    def test_full_output_keeps_paid_batch_until_it_fits(self):
        self.slots[0] = stack("minecraft:raw_iron", 3)
        self.slots[3] = stack("minecraft:iron_ingot", 62)
        self.data[ENERGY] = 1500
        self.tick(80)
        self.assertEqual(self.slots[0]["count"], 3)
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 1500)
        self.slots[3]["count"] = 61
        self.tick()
        self.assertIsNone(self.slots[0])
        self.assertEqual(self.slots[3]["count"], 64)
        self.assertNotIn("task", self.data[BLOCK])

    def test_missing_capacitor_pauses_and_replaced_input_invalidates_task(self):
        self.slots[0] = stack("minecraft:raw_iron")
        self.data[ENERGY] = 10000
        self.tick(4)
        self.slots[4] = None
        self.tick(8)
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 80)
        self.slots[0] = stack("minecraft:glass")
        self.tick()
        self.assertNotIn("task", self.data[BLOCK])
        self.slots[4] = stack("enderio:octadic_capacitor")
        self.tick()
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 180)
        self.assertEqual(self.machine.energy_port(0, POSITION, "down").get_max_energy_stored(), 576000)

    def test_ports_and_slot_events_observe_machine_mode_and_face(self):
        self.machine.on_menu_action(self.data, "mode", "alloys")
        port = self.machine.item_port(0, POSITION, "west")
        ore = stack("minecraft:raw_iron")
        glass = stack("minecraft:glass")
        self.assertEqual(port.insert(0, ore), ore)
        self.assertIsNone(port.insert(0, glass))
        self.assertIsNone(port.extract(0, 1))
        self.data[BLOCK] = dict(self.data[BLOCK], faces={"west": "disable", "east": "push"})
        self.assertIsNone(self.machine.energy_port(0, POSITION, "west"))
        self.assertIsNone(self.machine.item_port(0, POSITION, "west"))
        self.assertEqual(self.machine.item_port(0, POSITION, "east").get_slots(), (3,))
        event = dict(collectionIndex=3, collectionType="netease_container", x=8, y=64, z=8,
                     playerId="viewer", itemDict=glass)
        self.server.events["PlayerTryPutCustomContainerItemServerEvent"](event)
        self.assertTrue(event["cancel"])

    def test_failed_product_write_restores_inputs_then_retries_without_recharging(self):
        self.slots[0] = stack("minecraft:raw_iron", 2)
        self.data[ENERGY] = 1500
        self.machine.items.SpawnItemToContainer = lambda value, slot, pos, dim: slot != 3 and self.write(value, slot, pos, dim)
        self.tick(75)
        self.assertEqual(self.slots[0], stack("minecraft:raw_iron", 2))
        self.assertIsNone(self.slots[3])
        self.machine.items.SpawnItemToContainer = self.write
        self.tick()
        self.assertIsNone(self.slots[0])
        self.assertEqual(self.slots[3], stack("minecraft:iron_ingot", 2))

    def test_passive_chests_feed_and_receive_via_configured_faces(self):
        source = Container((7, 64, 8), 0)
        source.inventory[0] = stack("minecraft:raw_iron", 3)
        target = Container((9, 64, 8), 0)
        self.engine.containers[0, source.position] = source
        self.engine.containers[0, target.position] = target
        self.data[BLOCK] = {"faces": {"east": "push", "west": "pull"}}
        self.data[ENERGY] = 1500
        self.tick(100)
        self.assertEqual(source.total(), 0)
        self.assertEqual(self.slots[:4], [None] * 4)
        self.assertEqual(target.inventory[0], stack("minecraft:iron_ingot", 3))

    def test_mode_change_revalidates_inflight_recipe(self):
        self.slots[0] = stack("minecraft:raw_iron")
        self.data[ENERGY] = 1500
        self.tick()
        self.machine.on_menu_action(self.data, "mode", "furnace")
        self.tick()
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 40)
        self.machine.on_menu_action(self.data, "mode", "alloys")
        self.tick()
        self.assertNotIn("task", self.data[BLOCK])
        self.assertEqual(self.slots[0], stack("minecraft:raw_iron"))
        self.assertEqual(self.data[ENERGY], 1460)

    def test_invalid_inputs_cache_native_misses_then_recheck_dynamic_recipe(self):
        self.data[ENERGY] = 1500
        self.slots[0] = stack("test:custom_input")
        query = self.machine.native_recipes.recipes.GetRecipesByInput
        self.tick(50)
        query.assert_called_once_with("test:custom_input", "furnace", 0, 1)
        query.side_effect = None
        query.return_value = [{"output": {"item": "test:custom_result", "data": 2, "count": 3}}]
        self.tick(225)
        self.assertEqual(self.slots[3], dict(stack("test:custom_result", 3), newAuxValue=2))
