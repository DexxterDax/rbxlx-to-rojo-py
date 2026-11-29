import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import rbx_dom


def binary_string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded


def transform_int(value: int) -> int:
    return value * 2 if value >= 0 else (-value * 2) - 1


def interleaved_u32_be(values: list[int]) -> bytes:
    rows = [value.to_bytes(4, "big") for value in values]
    return bytes(row[byte_index] for byte_index in range(4) for row in rows)


def referents(values: list[int]) -> bytes:
    previous = 0
    deltas = []
    for value in values:
        deltas.append(transform_int(value - previous))
        previous = value
    return interleaved_u32_be(deltas)


def chunk(name: bytes, data: bytes) -> bytes:
    return name + struct.pack("<III", 0, len(data), 0) + data


class TestNativeBinaryParser(unittest.TestCase):
    def test_lz4_literal_only_block_decompresses(self):
        self.assertEqual(rbx_dom._decompress_lz4_block(b"\x50hello", 5), b"hello")

    def test_lz4_overlapping_match_decompresses(self):
        self.assertEqual(
            rbx_dom._decompress_lz4_block(b"\x3babc\x03\x00\x50TAIL!", 23),
            b"abc" * 6 + b"TAIL!",
        )

    def test_native_binary_parser_reads_scripts_without_rbxmk(self):
        header = (
            b"<roblox!\x89\xff\r\n\x1a\n"
            + struct.pack("<Hii", 0, 1, 1)
            + b"\x00" * 8
        )
        inst_chunk = (
            struct.pack("<I", 0)
            + binary_string("Script")
            + b"\x00"
            + struct.pack("<I", 1)
            + referents([1])
        )
        name_chunk = (
            struct.pack("<I", 0)
            + binary_string("Name")
            + b"\x01"
            + binary_string("ClientRunner")
        )
        source_chunk = (
            struct.pack("<I", 0)
            + binary_string("Source")
            + b"\x01"
            + binary_string("print('client')")
        )
        run_context_chunk = (
            struct.pack("<I", 0)
            + binary_string("RunContext")
            + b"\x12"
            + interleaved_u32_be([2])
        )
        parent_chunk = (
            b"\x00"
            + struct.pack("<I", 1)
            + referents([1])
            + referents([-1])
        )
        payload = (
            header
            + chunk(b"INST", inst_chunk)
            + chunk(b"PROP", name_chunk)
            + chunk(b"PROP", source_chunk)
            + chunk(b"PROP", run_context_chunk)
            + chunk(b"PRNT", parent_chunk)
            + chunk(b"END\x00", b"</roblox>")
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.rbxl"
            path.write_bytes(payload)
            with mock.patch.object(rbx_dom.shutil, "which", return_value=None), mock.patch.object(
                rbx_dom.subprocess, "run", side_effect=AssertionError("External parser was invoked")
            ):
                dom = rbx_dom.from_path_default_binary(path)

        root = dom.get_by_ref(dom.root_ref())
        script = dom.get_by_ref(root.get_children()[0])

        self.assertEqual(script.class_name, "Script")
        self.assertEqual(script.name, "ClientRunner")
        self.assertEqual(script.get_property("Source"), "print('client')")
        self.assertEqual(script.get_property("RunContext"), 2)


if __name__ == "__main__":
    unittest.main()
