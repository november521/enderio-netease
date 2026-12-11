from EnderIOScripts import redstone_control


CHANNELS = (
    "green", "brown", "blue", "purple", "cyan", "light_gray", "gray", "pink",
    "lime", "yellow", "light_blue", "magenta", "orange", "white", "black", "red",
)
CHANNEL_FIELDS = ("insert_channel", "extract_channel")
IO_FIELDS = ("insert", "extract")
EXTRACTION_TOGGLES = ("round_robin", "self_feed")
EXTRACT_REDSTONE_CONTROL = "extract_redstone_control"
REDSTONE_CHANNEL = "extract_redstone_channel"
PRIORITY_LIMIT = 9999
PRIORITY_STEPS = (1, 10, 100)
DEFAULT_ITEM_CONFIG = {
    "insert": False,
    "extract": True,
    "insert_channel": "green",
    "extract_channel": "green",
    EXTRACT_REDSTONE_CONTROL: redstone_control.ALWAYS_ACTIVE,
    REDSTONE_CHANNEL: "red",
    "priority": 0,
    "round_robin": False,
    "self_feed": False,
}


def read_item_config(saved):
    # Version 1 saves may only have the two I/O switches.
    return {field: saved.get(field, default) for field, default in DEFAULT_ITEM_CONFIG.items()}


def can_extract(config, has_redstone_signal):
    if not config["extract"]:
        return False
    mode = config[EXTRACT_REDSTONE_CONTROL]
    has_signal = redstone_control.is_signal_sensitive(mode) and has_redstone_signal()
    return redstone_control.is_active(mode, has_signal)


def item_config_change(saved, option, value):
    if option in IO_FIELDS + EXTRACTION_TOGGLES and type(value) is bool:
        return option, value
    if option in CHANNEL_FIELDS + (REDSTONE_CHANNEL,) and value in CHANNELS:
        return option, value
    if option == EXTRACT_REDSTONE_CONTROL and value in redstone_control.MODES:
        return option, value
    if option == "priority_step" and type(value) is int and abs(value) in PRIORITY_STEPS:
        priority = saved.get("priority", DEFAULT_ITEM_CONFIG["priority"]) + value
        return "priority", max(-PRIORITY_LIMIT, min(PRIORITY_LIMIT, priority))
    return None
