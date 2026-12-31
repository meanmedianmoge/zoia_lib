"""Synthetic ZPK v4 module fixtures for catalogue and SD tests."""
import struct
from zlib import adler32

from zoia_lib.backend.zoib_release import BUILD_ID


def module_package(name, fid):
    # Minimal ZPK v4 with one import, TEXT and DATA, and one fixup.
    data = bytearray(88 + 12 + 3 * 12 + 32 + 128)
    struct.pack_into("<4I16s4I8sI2H8s", data, 0, 0x024B505A, 4, len(data), 160,
                     bytes.fromhex(BUILD_ID), 0, 2, 1, 0, name, 3, 0, 1, b"module")
    struct.pack_into("<8sHH6I", data, 88, b"ZMOD", 2, 9, 1, 0, 32, 2, 32, 128)
    data[-128] = 250
    struct.pack_into("<II", data, len(data) - 128 + 0x5C, 0x444F4D5A, fid)
    struct.pack_into("<I", data, 32, adler32(data[36:], adler32(data[:32])))
    return data
