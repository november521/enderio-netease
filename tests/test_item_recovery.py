from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from test_conduit_connections import Container


BEHAVIOR = Path(__file__).resolve().parents[1] / "behavior_pack_enderio"
with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.item_transfer import transfer_component
    from EnderIOScripts.item_recovery import ItemRecovery, MAX_RETURNS_PER_SOURCE, RECOVERY_UPDATES_PER_CYCLE
    from EnderIOScripts.conduits.item_config import read_item_config
    from EnderIOScripts.conduits.item_routing import ItemEndpoint


class WorldData:
    def __init__(self):
        self.values = {}
        self.reject_write = lambda key, value: False
        self.reads = 0

    def GetWholeExtraData(self):
        self.reads += 1
        return deepcopy(self.values)

    def SetExtraData(self, key, value):
        if self.reject_write(key, value):
            return False
        self.values[key] = deepcopy(value)
        return True


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.world = WorldData()
        self.location = (0, (6, 64, 8))
        self.source = Container(self.location[1], 0)
        self.stack = {"newItemName": "minecraft:apple", "count": 8, "extraId": "marked"}
        self.recovery = ItemRecovery(self.world)
        self.key = self.recovery.key(*self.location)

    def resolve(self, dimension, position, face):
        if (dimension, position) == self.location and face == 5:
            return self.source
        return None

    def stash(self):
        self.recovery.stash(self.location, self.source, 5, 0, self.stack)

    def test_failed_completion_survives_restart_without_replaying_the_write(self):
        self.stash()
        self.world.reject_write = lambda key, value: value == {}
        self.recovery.update(self.resolve)
        self.assertEqual(self.source.inventory[0], self.stack)
        self.assertTrue(self.world.values[self.key]["returns"][0]["in_flight"])

        self.world.reject_write = lambda key, value: False
        restarted = ItemRecovery(self.world)
        resolve = Mock(wraps=self.resolve)
        restarted.update(resolve)
        resolve.assert_not_called()
        self.assertEqual(self.source.total(), 8)
        self.assertTrue(restarted.can_transfer(self.location))
        self.assertEqual(self.world.values[self.key]["returns"][0]["stack"], self.stack)

        self.recovery.update(self.resolve)
        self.assertEqual(self.world.values[self.key], {})
        self.assertEqual(self.source.total(), 8)

    def test_failure_to_stage_a_return_never_writes_the_inventory(self):
        self.stash()
        self.world.reject_write = lambda key, value: any(record.get("in_flight") for record in value["returns"])
        self.recovery.update(self.resolve)
        self.assertEqual(self.source.total(), 0)
        self.assertFalse(self.recovery.can_transfer(self.location))
        self.assertNotIn("in_flight", self.world.values[self.key]["returns"][0])

        self.world.reject_write = lambda key, value: False
        self.recovery.update(self.resolve)
        self.recovery.update(self.resolve)
        self.assertEqual(self.source.inventory[0], self.stack)
        self.assertEqual(self.world.values[self.key], {})

    def test_partial_return_preserves_the_exact_remainder_and_item_data(self):
        self.stash()
        self.source.write_limit = 3
        self.recovery.update(self.resolve)
        self.assertEqual(self.source.total(), 3)
        self.assertEqual(self.world.values[self.key]["returns"][0]["stack"], dict(self.stack, count=5))

        self.source.write_limit = 64
        restarted = ItemRecovery(self.world)
        restarted.update(self.resolve)
        self.assertEqual(self.source.inventory[0], self.stack)
        self.assertEqual(self.world.values[self.key], {})

    def test_old_record_returns_via_a_compatible_face_only(self):
        self.world.values[self.key] = {"slot": 0, "stack": self.stack, "face": 5,
                                       "slot_key": repr(self.source.get_slot_key(0))}
        self.recovery = ItemRecovery(self.world)
        other_inventory = Container((6, 63, 8), 0)
        extract_face = Mock(wraps=self.source)
        extract_face.insert.side_effect = lambda slot, stack, simulate=False: stack
        faces = {0: other_inventory, 5: extract_face}
        resolve = lambda dimension, position, face: faces.get(face)

        self.recovery.update(resolve)
        self.assertEqual((self.source.total(), other_inventory.total()), (0, 0))
        self.assertTrue(self.recovery.can_transfer(self.location))
        self.assertEqual(self.world.values[self.key]["stack"], self.stack)

        faces[1] = self.source
        self.recovery.update(resolve)
        self.assertEqual((self.source.total(), other_inventory.total()), (8, 0))
        self.assertEqual(self.world.values[self.key], {})

    def test_pending_records_do_not_exceed_per_source_capacity(self):
        for _ in range(MAX_RETURNS_PER_SOURCE):
            self.assertTrue(self.recovery.can_transfer(self.location))
            self.stash()
        self.assertFalse(self.recovery.can_transfer(self.location))
        self.assertTrue(self.recovery.can_transfer((1, self.location[1])))
        self.assertEqual(len(self.world.values[self.key]["returns"]), MAX_RETURNS_PER_SOURCE)

        self.recovery.update(self.resolve)
        self.recovery.update(lambda *_: None)
        self.assertTrue(self.recovery.can_transfer(self.location))

    def test_unreturnable_remainder_does_not_stop_later_deliveries(self):
        conduit = (7, 64, 8)
        target = Container((8, 64, 8), 60)
        target.write_limit = 62
        self.source.inventory[0] = dict(self.stack, count=10)
        target.inventory[0]["extraId"] = self.stack["extraId"]
        self.source.reject_returns = True
        sources = [ItemEndpoint(conduit, self.location[1], 5, self.source, read_item_config({}))]
        targets = {"green": [ItemEndpoint(conduit, target.position, 4, target, read_item_config({}))]}
        transfer_component(self.recovery, {}, 0, {conduit: {}}, sources, targets)
        self.assertEqual((self.source.total(), target.total()), (6, 62))
        self.assertEqual(self.world.values[self.key]["returns"][0]["stack"], dict(self.stack, count=2))

        self.recovery.update(self.resolve)
        target.write_limit = 64
        transfer_component(self.recovery, {}, 0, {conduit: {}}, sources, targets)
        self.assertEqual((self.source.total(), target.total()), (0, 68))
        self.assertEqual(self.world.values[self.key]["returns"][0]["stack"], dict(self.stack, count=2))

    def test_update_has_a_global_limit_and_idle_needs_no_provider_calls(self):
        resolve = Mock(return_value=None)
        self.recovery.update(resolve)
        resolve.assert_not_called()
        for x in range(RECOVERY_UPDATES_PER_CYCLE + 2):
            position = (x, 64, 8)
            self.recovery.stash((0, position), Container(position, 0), 5, 0, self.stack)

        self.recovery.update(resolve)
        self.assertEqual({call.args[1][0] for call in resolve.call_args_list}, set(range(RECOVERY_UPDATES_PER_CYCLE)))
        self.assertEqual(resolve.call_count, 6 * RECOVERY_UPDATES_PER_CYCLE)
        resolve.reset_mock()
        self.recovery.update(resolve)
        self.assertIn((0, (RECOVERY_UPDATES_PER_CYCLE + 1, 64, 8), 5), [call.args for call in resolve.call_args_list])
        self.assertEqual(self.world.reads, 1)

    def test_target_slots_are_read_only_when_reached_and_reused_within_a_cycle(self):
        conduit = (7, 64, 8)
        sources = [ItemEndpoint(conduit, position, 5, Container(position, 7), read_item_config({}))
                   for position in (self.location[1], (7, 64, 7))]
        primary = Mock(wraps=Container((8, 64, 8), 0))
        fallback = Mock(wraps=Container((7, 63, 8), 0))
        targets = {"green": [
            ItemEndpoint(conduit, (8, 64, 8), 4, primary, read_item_config({"priority": 1})),
            ItemEndpoint(conduit, (7, 63, 8), 1, fallback, read_item_config({})),
        ]}
        transfer_component(self.recovery, {}, 0, {conduit: {}}, sources, targets)
        primary.get_slots.assert_called_once_with()
        self.assertEqual(primary.get_slot_key.call_count, 27)
        fallback.get_slots.assert_not_called()
        self.assertEqual(primary.total(), 14)

        sources[0].port.inventory[0]["count"] = 5
        transfer_component(self.recovery, {}, 0, {conduit: {}}, sources, targets)
        self.assertEqual(primary.get_slots.call_count, 2)
        self.assertEqual(primary.total(), 19)
