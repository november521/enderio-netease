"""Grinding-ball data and transitions for the SAG Mill's saved machine state."""
from collections import namedtuple

from EnderIOScripts.item_stack import item_name, stack_count


CONFIG_PATH = "modconfigs/enderio_grinding_ball.json"
IDENTITY = {"OutputMultiplier": 1.0, "BonusMultiplier": 1.0, "PowerUse": 1.0, "Durability": 0}
BALL_BONUSES = ("multiply_output", "chance_only")
RecipeModifiers = namedtuple("RecipeModifiers", "output_multiplier bonus_multiplier power_use")


def recipe_modifiers(active, bonus_type):
    """Capture these when creating a task. A ball breaking mid-task affects later tasks."""
    data = active.get("GrindingBal", IDENTITY)
    return RecipeModifiers(
        data["OutputMultiplier"] if bonus_type == "multiply_output" else 1.0,
        data["BonusMultiplier"] if bonus_type in BALL_BONUSES else 1.0,
        data["PowerUse"],
    )


def apply_wear(active, bonus_type, energy_spent):
    """Called after a paid progress step. An empty compound means no active ball."""
    if not active or bonus_type not in BALL_BONUSES or energy_spent <= 0:
        return active
    damage = active.get("GrindingBallDamage", 0) + energy_spent
    if damage >= active["GrindingBal"]["Durability"]:
        return {}
    return dict(active, GrindingBallDamage=damage)


def claim_after_output(active, bonus_type, reserve, definitions):
    """Return the machine state and reserve stack to commit with successful recipe output."""
    if active or bonus_type not in BALL_BONUSES or stack_count(reserve) <= 0:
        return active, reserve
    data = definitions.get(item_name(reserve), IDENTITY)
    if data == IDENTITY:
        return active, reserve
    count = reserve["count"] - 1
    remainder = dict(reserve, count=count) if count else None
    # The Java save key really is "GrindingBal". Save the four values as they were at claim time.
    return {"GrindingBal": dict(data), "GrindingBallDamage": 0}, remainder


def remaining_fraction(active):
    durability = active.get("GrindingBal", IDENTITY)["Durability"]
    if durability <= 0:
        return 0.0
    return 1.0 - active.get("GrindingBallDamage", 0) / float(durability)
