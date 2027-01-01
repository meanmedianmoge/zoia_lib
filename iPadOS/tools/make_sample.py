"""Build the two-page stereo tremolo demo independently of the codec under test."""
from pathlib import Path
import struct


def words(*values):
    return struct.pack(f"<{len(values)}i", *values)


def label(text):
    return text.encode("ascii").ljust(16, b"\0")


def module(kind, page, color, position, option, name, *knobs):
    return (words(14 + len(knobs), kind, 0, page, color, position, len(knobs), 0,
                  option, 0, *knobs) + label(name))


def demo():
    body = label("Stereo Pulse") + words(4)
    body += module(1, 0, 5, 1, 0, "Stereo In")
    body += module(7, 0, 8, 17, 1, "Pulse", 32768)
    body += module(2, 0, 12, 36, 0, "Stereo Out")
    body += module(5, 1, 2, 10, 1, "Rate", 8192)
    body += words(5, 0, 0, 1, 0, 10000, 0, 1, 1, 1, 10000,
                  1, 3, 2, 0, 10000, 1, 4, 2, 1, 10000, 3, 3, 1, 2, 3725)
    body += words(2) + label("Audio") + label("Modulation")
    body += words(2) + struct.pack("<4h", 3, 128 * 22, 1, 2) + words(5, 8, 12, 2)
    return (words(1 + len(body) // 4) + body).ljust(32768, b"\0")


if __name__ == "__main__":
    (Path(__file__).resolve().parents[1] / "Resources/StereoPulse.bin").write_bytes(demo())
