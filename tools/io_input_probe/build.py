"""Build the input-capture comparison pack from the exact baseline ZIP."""
import json
from pathlib import Path
import sys
from uuid import UUID, uuid5
from zipfile import ZipFile, ZIP_DEFLATED


def probe_uuid(value):
    return str(uuid5(UUID(value), "enderio-io-input-probe"))


def json_bytes(value):
    return json.dumps(value, indent=2, ensure_ascii=False).encode("utf-8")


def build(baseline, destination):
    with ZipFile(baseline) as src, ZipFile(destination, "w", ZIP_DEFLATED) as dst:
        roots = ("behavior_pack_enderio", "resource_pack_enderio")
        ids = {}
        for root in roots:
            manifest = json.loads(src.read(root + "/manifest.json"))
            for entry in [manifest["header"]] + manifest["modules"]:
                ids[entry["uuid"]] = probe_uuid(entry["uuid"])
        for name in src.namelist():
            root, _, path = name.partition("/")
            data = src.read(name)
            if path == "manifest.json":
                manifest = json.loads(data)
                manifest["header"]["name"] += "（B 输入对照）"
                for entry in [manifest["header"]] + manifest["modules"] + manifest.get("dependencies", []):
                    entry["uuid"] = ids.get(entry["uuid"], entry["uuid"])
                data = json_bytes(manifest)
            elif path == "ui/enderio_machine_io.json":
                ui = json.loads(data)
                scene = next(row["scene"] for row in ui["io_overlay"]["controls"] if "scene" in row)
                scene["controls"].append({"drag@enderio_port.picker_input": {"size": ["100%", "100%"], "layer": 12}})
                data = json_bytes(ui)
            elif path == "EnderIOScripts/machines/io_overlay.py":
                needle = b"from EnderIOScripts.machines.io_preview import MachinePreview"
                assert data.count(needle) == 1
                data = data.replace(needle, needle.replace(b"io_preview", b"io_input_probe"))
            dst.writestr(root + "_probe/" + path, data)
        dst.write(Path(__file__).with_name("io_input_probe.py"),
                  roots[0] + "_probe/EnderIOScripts/machines/io_input_probe.py")


if __name__ == "__main__":
    build(*sys.argv[1:])
