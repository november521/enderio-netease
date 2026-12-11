# -*- coding: utf-8 -*-
import json

from EnderIOScripts.item_stack import item_name


FILTER_ITEM = "enderio:basic_item_filter"
FILTER_FIELDS = ("insert_filter", "extract_filter")
SAMPLE_COUNT = 9
DATA_PREFIX = "enderio:filter:1:"
FILTER_CONFIG_HINT = u"装入导管后，点击齿轮配置"
FILTER_MODE_LABELS = {False: u"白名单", True: u"黑名单"}
FILTER_DESCRIPTIONS = {deny: (u"§7" + FILTER_CONFIG_HINT + u"§r\n" + label).encode("utf-8")
                       for deny, label in FILTER_MODE_LABELS.items()}
INSTANCE_NAME_LINE = b"%name%\n"


def sample_item(stack):
    name = item_name(stack)
    if name not in (None, "minecraft:air") and stack.get("count", 0) > 0:
        return [name, stack.get("newAuxValue", stack.get("auxValue", 0))]
    return None


def filter_settings(stack):
    if item_name(stack) != FILTER_ITEM:
        return None
    extra = stack.get("extraId") or ""
    if isinstance(extra, (str, type(u""))) and extra.startswith(DATA_PREFIX):
        try:
            settings = json.loads(extra[len(DATA_PREFIX):])
            if isinstance(settings, dict) and type(settings.get("deny")) is bool:
                samples = settings.get("samples")
                if isinstance(samples, list) and len(samples) == SAMPLE_COUNT:
                    return {"deny": settings["deny"], "samples": [valid_sample(sample) for sample in samples]}
        except (TypeError, ValueError):
            pass
    return {"deny": False, "samples": [None] * SAMPLE_COUNT}


def is_filter_item(stack):
    return item_name(stack) == FILTER_ITEM and stack.get("count") == 1


def valid_sample(sample):
    if (isinstance(sample, list) and len(sample) == 2 and isinstance(sample[0], (str, type(u"")))
            and type(sample[1]) is int):
        return sample
    return None


def configure_filter(stack, settings):
    updated = dict(stack, extraId=DATA_PREFIX + json.dumps(settings, separators=(",", ":")))
    return with_filter_tips(updated, settings)


def with_filter_tips(stack, settings):
    tips = stack.get("customTips")
    if isinstance(tips, type(u"")):
        tips = tips.encode("utf-8")
    # Component descriptions are appended. An itemDict override formats the whole tooltip.
    if not tips or any(tips in (body, INSTANCE_NAME_LINE + body) for body in FILTER_DESCRIPTIONS.values()):
        return dict(stack, customTips=INSTANCE_NAME_LINE + FILTER_DESCRIPTIONS[settings["deny"]])
    return stack


def compile_filter(stack):
    settings = filter_settings(stack)
    if settings is not None:
        return settings["deny"], frozenset(sample[0] for sample in settings["samples"] if sample)
    return None


def accepts(rule, stack):
    deny, matches = rule
    return (item_name(stack) in matches) != deny
