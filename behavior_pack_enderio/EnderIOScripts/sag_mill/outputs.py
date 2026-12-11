# -*- coding: utf-8 -*-
from collections import OrderedDict
from random import random


def roll_outputs(outputs, modifiers, draw=random):
    """Roll resolved (item_id, count, chance) entries for one grinding task."""
    counts = OrderedDict()
    rounds = modifiers.output_multiplier
    while rounds > 0:
        if draw() < rounds:
            for item_id, count, chance in outputs:
                if item_id and draw() < chance * modifiers.bonus_multiplier:
                    counts[item_id] = counts.get(item_id, 0) + count
        rounds -= 1
    return counts
