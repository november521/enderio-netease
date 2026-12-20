import sys
import unittest
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR
from server_fixture import Container


with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.conduits.item_config import read_item_config
    from EnderIOScripts.conduits.item_routing import ItemEndpoint, collect_endpoints
    from EnderIOScripts.conduits.item_transfer import transfer_component
    from EnderIOScripts.conduits.ports import EXTRACT


class TierTests(unittest.TestCase):
    def setUp(self):
        self.segments = {(x, 64, 0): {} for x in range(3)}
        self.first = (0, 64, 0)
        self.last = (2, 64, 0)
        self.origin = Container((-1, 64, 0), 18)
        self.origin.inventory[1] = dict(newItemName="minecraft:apple", count=64)
        self.target = Container((3, 64, 0), 0)
        self.source = ItemEndpoint(self.first, self.origin.position, 5, self.origin, read_item_config({}))
        self.destination = ItemEndpoint(self.last, self.target.position, 4, self.target, read_item_config({}))
        self.recovery = Mock()
        self.recovery.can_transfer.return_value = True

    def transfer(self, tiers, fast_only, extra=()):
        transfer_component(self.recovery, {}, 0, self.segments, [self.source],
                           {"green": [self.destination] + list(extra)}, lambda pos: tiers[pos[0]], fast_only)

    def test_three_tiers_and_extra_half_second_cycle(self):
        for tiers, expected, fast in (((1, 2, 3), 32, False), ((2, 3, 3), 64, False),
                                      ((3, 3, 3), 64, True), ((1, 1, 1), 0, True), ((2, 2, 2), 0, True)):
            with self.subTest(tiers=tiers, fast=fast):
                self.setUp()
                self.transfer(tiers, fast)
                self.assertEqual(self.target.total(), expected)
                self.assertEqual(self.origin.total() + self.target.total(), 82)

    def test_path_limit_is_shared_between_source_slots_and_adjusted_to_source_interval(self):
        for tiers, expected in (((3, 1, 3), 16), ((3, 2, 3), 32), ((2, 1, 2), 32)):
            with self.subTest(tiers=tiers):
                self.setUp()
                self.transfer(tiers, False)
                self.assertEqual(self.target.total(), expected)
                self.transfer(tiers, True)
                self.assertEqual(self.target.total(), expected * (2 if tiers[0] == 3 else 1))

    def test_remaining_source_budget_can_follow_another_path(self):
        alternate = Container((0, 64, 1), 0)
        closer = ItemEndpoint(self.first, alternate.position, 2, alternate, read_item_config({"priority": -1}))
        self.transfer((3, 1, 3), True, [closer])
        self.assertEqual((self.target.total(), alternate.total()), (16, 48))

    def test_one_source_slot_uses_only_its_first_successful_path_per_cycle(self):
        self.origin.inventory.pop(1)
        alternate = Container((0, 64, 1), 0)
        closer = ItemEndpoint(self.first, alternate.position, 2, alternate, read_item_config({"priority": -1}))
        self.transfer((3, 1, 3), True, [closer])
        self.assertEqual((self.target.total(), alternate.total(), self.origin.total()), (16, 0, 2))
        self.transfer((3, 1, 3), True, [closer])
        self.assertEqual((self.target.total(), alternate.total(), self.origin.total()), (18, 0, 0))

    def test_signal_is_queried_by_both_position_and_colour(self):
        sides = {"east": {"extract_redstone_control": "active_with_signal", "extract_redstone_channel": "blue"},
                 "west": {"extract_redstone_control": "active_with_signal", "extract_redstone_channel": "red"}}
        sources, _ = collect_endpoints({self.first: sides}, lambda *_: [(4, EXTRACT, self.origin),
                                                                       (5, EXTRACT, self.target)],
                                       lambda _: False, lambda pos, color: color == "blue")
        self.assertEqual([source.port for source in sources], [self.target])
