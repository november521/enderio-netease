"""JSON I/O for model generators. Keep numeric vectors on one line."""
import json
import re


def block_file(pack, name):
    """Find one visible block by its stable name, independent of its registration number."""
    path, = (pack / "netease_blocks").glob("[0-9][0-9][0-9][0-9]_" + name + ".json")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2)
    content = re.sub(r"\[\n\s*(-?\d+(?:\.\d+)?(?:,\n\s*-?\d+(?:\.\d+)?)+)\n\s*\]",
                     lambda match: "[" + " ".join(match[1].split()) + "]", content)
    path.write_text(content + "\n", encoding="utf-8")
