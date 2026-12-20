from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "behavior_pack_enderio"
RESOURCES = ROOT / "resource_pack_enderio"


def creative_panel(layout, mode):
    return layout[mode]["controls"][1]["enderio_ordered_slots"]
