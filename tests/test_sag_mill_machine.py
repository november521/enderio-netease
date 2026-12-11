from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from server_fixture import Container, Engine, Storage
from test_alloy_machine import SmelterBlockEntityData


BLOCK = "enderio:sag_mill"
POS = (8, 64, 8)


def item(name, count=1):
    return {"newItemName": name, "newAuxValue": 0, "count": count}


class SagMillMachineTests(unittest.TestCase):
    def setUp(self):
        self.data = SmelterBlockEntityData()
        self.slots = [item("minecraft:coal")] + [None] * 5 + [item("enderio:basic_capacitor")]
        self.start_world()

    def start_world(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.engine.create_storage = Storage
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.mill = self.server.sag_mill
        self.engine.containers[0, POS] = Container(POS, 0, BLOCK)
        self.engine.block_entities[0, POS] = self.data
        self.mill.items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(self.slots[slot])
        self.mill.items.SpawnItemToContainer = self.write
        self.mill.items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        self.engine.GetBlockStates = lambda *args: {}
        self.energy = self.mill.energy_port(0, POS, "west")

    def write(self, replacement, slot, position, dimension):
        self.slots[slot] = deepcopy(replacement) if replacement.get("count") else None
        return True

    def tick(self):
        self.server.Update()
        self.server.events["ServerBlockEntityTickEvent"](dict(
            blockName=BLOCK, dimension=0, posX=8, posY=64, posZ=8))

    def recipe(self, energy, outputs):
        self.mill.recipes.find = Mock(return_value={
            "id": "example:milling", "bonus": "multiply_output", "energy": energy, "outputs": outputs})

    def test_reopen_world_resumes_paid_task_without_rolling_again(self):
        self.energy.receive_energy(80)
        ball = {"GrindingBal": {"PowerUse": 1.0, "BonusMultiplier": 1.0,
                                "OutputMultiplier": 2.0, "Durability": 1000}, "GrindingBallDamage": 0}
        self.data[BLOCK] = dict(self.data[BLOCK], active=json.dumps(ball))
        self.recipe(60, [("minecraft:gravel", 1, 1.0)])
        self.tick()
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 20)
        saved = json.loads(json.dumps(self.data))
        self.data = SmelterBlockEntityData()
        self.data.update(saved)
        self.slots = json.loads(json.dumps(self.slots))
        self.start_world()
        self.mill.recipes.find = Mock(side_effect=AssertionError("saved task was rolled again"))
        self.tick()
        self.tick()
        self.assertEqual(self.slots[:2], [None, item("minecraft:gravel", 2)])
        self.assertEqual(self.energy.get_energy_stored(), 20)
        self.assertEqual(json.loads(self.data[BLOCK]["active"])["GrindingBallDamage"], 60)

    def test_rejected_energy_progress_and_mid_task_ball_break(self):
        self.data.reject_next = lambda key, value: key == BLOCK
        self.assertEqual(self.energy.receive_energy(100), 0)
        self.assertEqual(self.energy.receive_energy(100), 100)
        ball = {"GrindingBal": {"PowerUse": 1.0, "BonusMultiplier": 1.0,
                               "OutputMultiplier": 2.0, "Durability": 15}, "GrindingBallDamage": 0}
        self.data[BLOCK] = dict(self.data[BLOCK], active=json.dumps(ball))
        self.recipe(50, [("minecraft:gravel", 1, 1.0)])
        self.slots[5] = item("minecraft:flint", 2)
        self.data.reject_next = lambda key, value: "task" in value
        self.tick()
        self.assertEqual(self.energy.get_energy_stored(), 100)
        self.assertEqual(json.loads(self.data[BLOCK]["active"]), ball)
        self.tick()
        self.assertEqual(self.energy.get_energy_stored(), 80)
        self.assertNotIn("active", self.data[BLOCK])
        self.assertEqual(self.data[BLOCK]["task"]["outputs"], [item("minecraft:gravel", 2)])
        self.mill.on_menu_action(self.data, "redstone", "never_active")
        self.tick()
        self.assertEqual(self.energy.get_energy_stored(), 80)
        self.mill.on_menu_action(self.data, "redstone", "always_active")
        self.tick()
        self.tick()
        self.assertEqual(self.energy.get_energy_stored(), 50)
        self.assertEqual(self.slots[1], item("minecraft:gravel", 2))
        self.assertEqual(self.slots[5], item("minecraft:flint"))
        self.assertEqual(json.loads(self.data[BLOCK]["active"])["GrindingBal"], self.mill.balls["minecraft:flint"])

    def test_blocked_four_output_task_resumes_partial_native_delivery_without_duplication(self):
        names = ["minecraft:gravel", "minecraft:sand", "minecraft:flint", "minecraft:clay_ball"]
        self.recipe(20, [(name, 1, 1.0) for name in names])
        self.energy.receive_energy(20)
        self.slots[4] = item("minecraft:dirt", 64)
        self.tick()
        self.assertEqual(self.energy.get_energy_stored(), 0)
        self.assertEqual(self.slots[:4], [item("minecraft:coal"), None, None, None])
        self.slots[4] = None

        def refused(stack, slot, pos, dim):
            return False if slot == 3 else self.write(stack, slot, pos, dim)
        self.mill.items.SpawnItemToContainer = refused
        self.tick()
        self.assertIsNone(self.slots[0])
        self.assertEqual(self.slots[1:5], [item(names[0]), item(names[1]), None, None])
        self.assertIsNone(self.mill.item_port(0, POS, "west"))
        for action in ("Put", "Add", "Remove"):
            for slot in range(7):
                event = dict(collectionType="netease_container", collectionName="EnderIO SAG Mill",
                             playerId="player", x=8, y=64, z=8, collectionIndex=slot,
                             itemDict=self.slots[slot], cancel=False)
                self.server.events["PlayerTry" + action + "CustomContainerItemServerEvent"](event)
                self.assertTrue(event["cancel"])

        self.mill.items.SpawnItemToContainer = self.write
        # Reject the cursor save following slot 3. Its native item must not be emitted twice.
        self.data.reject_next = lambda key, value: "delivery" in value
        self.tick()
        self.assertEqual(self.slots[3], item(names[2]))
        self.tick()
        self.assertNotIn("delivery", self.data[BLOCK])
        self.assertNotIn("task", self.data[BLOCK])
        self.assertEqual(self.slots[1:5], list(map(item, names)))
        self.mill.recipes.find.assert_called_once()
        event.update(cancel=False, collectionIndex=2, itemDict=self.slots[2])
        self.server.events["PlayerTryRemoveCustomContainerItemServerEvent"](event)
        self.assertFalse(event["cancel"])

    def test_zero_roll_consumes_input_and_claims_reserve(self):
        self.recipe(20, [("minecraft:gravel", 1, 0.0)])
        self.slots[1:5] = [item("minecraft:dirt", 64)] * 4
        self.slots[5] = item("minecraft:flint")
        self.energy.receive_energy(20)
        self.tick()
        self.assertIsNone(self.slots[0])
        self.assertIsNone(self.slots[5])
        self.assertEqual(self.slots[1:5], [item("minecraft:dirt", 64)] * 4)
        self.assertEqual(json.loads(self.data[BLOCK]["active"])["GrindingBallDamage"], 0)

    def test_output_splits_at_native_stack_limit_and_capacitor_downgrade_keeps_energy(self):
        self.slots[6] = item("enderio:octadic_capacitor")
        self.assertEqual(self.mill.energy_port(0, POS, "north").receive_energy(100000), 100000)
        self.slots[6] = item("enderio:basic_capacitor")
        self.assertEqual(self.energy.get_energy_stored(), 64000)
        self.mill.items.GetItemBasicInfo = lambda name, aux: {"maxStackSize": 16 if name == "minecraft:egg" else 64}
        self.recipe(40, [("minecraft:egg", 4, 1.0)])
        self.slots[1] = item("minecraft:egg", 15)
        self.tick()
        self.assertEqual(self.data[BLOCK]["task"]["spent"], 20)
        self.assertEqual(self.data[BLOCK]["energy"], 99980)
        self.tick()
        self.assertEqual(self.slots[1:3], [item("minecraft:egg", 16), item("minecraft:egg", 3)])
        self.assertEqual(self.data[BLOCK]["energy"], 99960)

    def test_sided_ports_expose_input_ball_and_one_capacitor(self):
        self.slots[6] = None
        port = self.mill.item_port(0, POS, "east")
        balls = item("minecraft:flint", 3)
        caps = item("enderio:octadic_capacitor", 3)
        self.assertEqual(port.insert(5, caps), caps)
        self.assertEqual(port.get_slot_limit(6), 1)
        self.assertEqual(port.insert(6, caps, simulate=True), item(caps["newItemName"], 2))
        self.assertIsNone(self.slots[6])
        self.assertEqual(port.insert(6, caps), item(caps["newItemName"], 2))
        self.assertEqual(port.insert(6, caps), caps)
        self.assertIsNone(port.insert(5, balls))
        self.assertIsNone(port.extract(5, 1))
        self.assertIsNone(port.extract(6, 1))
        self.assertEqual(self.mill.energy_port(0, POS, "east").get_max_energy_stored(), 576000)
        self.data[BLOCK] = {"faces": {"up": "disable", "east": "push", "north": "pull"}}
        self.assertIsNone(self.mill.item_port(0, POS, "up"))
        self.assertIsNone(self.mill.energy_port(0, POS, "up"))
        self.assertEqual(self.mill.item_port(0, POS, "east").get_slots(), (1, 2, 3, 4))
        self.assertEqual(self.mill.item_port(0, POS, "north").get_slots(), (0, 5, 6))
