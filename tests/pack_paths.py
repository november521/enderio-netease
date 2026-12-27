import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "behavior_pack_enderio"
RESOURCES = ROOT / "resource_pack_enderio"


def registrations(folder, kind):
    files, visible = {}, []
    for path in (BEHAVIOR / folder).glob("*.json"):
        desc = json.loads(path.read_bytes())["minecraft:" + kind]["description"]
        name = desc["identifier"].split(":", 1)[1]
        if name in files:
            raise ValueError("Duplicate registration: " + name)
        files[name] = path
        if desc.get("category") == "enderio":
            visible.append(desc["identifier"])
    return files, visible


ITEM_FILES, _ITEMS = registrations("netease_items_beh", "item")
BLOCK_FILES, _BLOCKS = registrations("netease_blocks", "block")


def creative_items():
    return _ITEMS + _BLOCKS
