#!/usr/bin/env python3
"""Verify standalone conversions without external parsing tools on PATH."""

import argparse
from compression import zstd
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


SOURCE = "print('standalone conversion: café')\n"
SCRIPTS = (
    ("Script", "Server", ".server"),
    ("LocalScript", "Client", ".client"),
    ("ModuleScript", "Module", ""),
)


def string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded


def integers(values: list[int]) -> bytes:
    rows = [value.to_bytes(4, "big") for value in values]
    return bytes(row[index] for index in range(4) for row in rows)


def referents(values: list[int]) -> bytes:
    previous = 0
    deltas = []
    for value in values:
        delta = value - previous
        deltas.append((delta << 1) ^ (delta >> 31))
        previous = value
    return integers(deltas)


def chunk(name: bytes, data: bytes, compression: str) -> bytes:
    if compression == "zstd":
        payload = zstd.compress(data)
    elif compression == "lz4":
        # A valid raw LZ4 block containing a single literal sequence.
        length = len(data)
        prefix = bytes([min(length, 15) << 4])
        if length >= 15:
            extra = length - 15
            prefix += b"\xff" * (extra // 255) + bytes([extra % 255])
        payload = prefix + data
    else:
        payload = data
    compressed_length = len(payload) if compression != "none" else 0
    return name + struct.pack("<III", compressed_length, len(data), 0) + payload


def binary_fixture(compression: str) -> bytes:
    payload = b"<roblox!\x89\xff\r\n\x1a\n" + struct.pack("<HII", 0, 4, 4) + b"\0" * 8
    classes = (("ReplicatedStorage", "ReplicatedStorage", ""),) + SCRIPTS
    for class_id, (class_name, name, _) in enumerate(classes):
        inst = struct.pack("<I", class_id) + string(class_name)
        inst += b"\0" + struct.pack("<I", 1) + referents([class_id + 1])
        payload += chunk(b"INST", inst, compression)
        prop = struct.pack("<I", class_id) + string("Name") + b"\x01" + string(name)
        payload += chunk(b"PROP", prop, compression)
        if class_id:
            prop = struct.pack("<I", class_id) + string("Source") + b"\x01" + string(SOURCE)
            payload += chunk(b"PROP", prop, compression)
        if class_name == "Script":
            prop = struct.pack("<I", class_id) + string("RunContext") + b"\x12" + integers([2])
            payload += chunk(b"PROP", prop, compression)
    parents = b"\0" + struct.pack("<I", 4) + referents([1, 2, 3, 4]) + referents([-1, 1, 1, 1])
    return payload + chunk(b"PRNT", parents, compression) + chunk(b"END\0", b"</roblox>", "none")


def xml_fixture() -> bytes:
    root = ET.Element("roblox", version="4")
    service = ET.SubElement(root, "Item", {"class": "ReplicatedStorage", "referent": "service"})
    properties = ET.SubElement(service, "Properties")
    ET.SubElement(properties, "string", name="Name").text = "ReplicatedStorage"
    for class_name, name, _ in SCRIPTS:
        item = ET.SubElement(service, "Item", {"class": class_name, "referent": name})
        properties = ET.SubElement(item, "Properties")
        ET.SubElement(properties, "string", name="Name").text = name
        ET.SubElement(properties, "ProtectedString", name="Source").text = SOURCE
        if class_name == "Script":
            ET.SubElement(properties, "token", name="RunContext").text = "2"
    return ET.tostring(root, encoding="utf-8")


def smoke_test(executable: Path) -> None:
    executable = executable.resolve(strict=True)
    env = os.environ.copy()
    env["PATH"] = ""
    subprocess.run([str(executable), "--help"], env=env, check=True, timeout=60)

    cases = [("rbxlx", "xml", xml_fixture()), ("rbxmx", "xml", xml_fixture())]
    cases += [
        (extension, compression, binary_fixture(compression))
        for extension in ("rbxl", "rbxm")
        for compression in ("none", "lz4", "zstd")
    ]
    with tempfile.TemporaryDirectory(prefix="rbxlx-to-rojo-smoke-") as temporary:
        root = Path(temporary)
        for extension, compression, payload in cases:
            source = root / f"sample-{compression}.{extension}"
            source.write_bytes(payload)
            output = root / f"output-{extension}-{compression}"
            subprocess.run(
                [str(executable), "--no-gui", str(source), str(output)],
                env=env, check=True, timeout=60,
            )
            project_root = output / source.stem
            project = json.loads((project_root / "default.project.json").read_text(encoding="utf-8"))
            if project["tree"]["ReplicatedStorage"]["$className"] != "ReplicatedStorage":
                raise AssertionError("ReplicatedStorage class was not preserved")
            scripts_root = project_root / "src" / "ReplicatedStorage"
            for _, name, suffix in SCRIPTS:
                actual = (scripts_root / f"{name}{suffix}.luau").read_text(encoding="utf-8")
                if actual != SOURCE:
                    raise AssertionError(f"Script source was not preserved: {name}")
            meta = json.loads((scripts_root / "Server.meta.json").read_text(encoding="utf-8"))
            if meta["properties"]["RunContext"] != "Client":
                raise AssertionError("Script RunContext was not preserved")
            print(f"PASS: {extension} ({compression})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, help="Built executable or release ZIP archive")
    args = parser.parse_args()
    artifact = args.artifact.resolve(strict=True)
    if artifact.suffix.lower() != ".zip":
        smoke_test(artifact)
        return

    with tempfile.TemporaryDirectory(prefix="rbxlx-to-rojo-extracted-") as temporary:
        root = Path(temporary)
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/ditto", "-x", "-k", str(artifact), str(root)], check=True)
            executable = root / "rbxlx-to-rojo.app" / "Contents" / "MacOS" / "rbxlx-to-rojo"
        else:
            shutil.unpack_archive(artifact, root)
            name = "rbxlx-to-rojo.exe" if sys.platform == "win32" else "rbxlx-to-rojo"
            executable = root / "rbxlx-to-rojo" / name
        smoke_test(executable)


if __name__ == "__main__":
    main()
