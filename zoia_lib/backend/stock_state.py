"""Native saved state for newly created ZOIA stock modules (firmware 5.41)."""

from struct import pack


# Widths are unpadded byte counts. Keep them in sync with ZoiB PATCH's
# private_size() and let PatchEncoder add any word alignment padding.
_ZERO_STATE_SIZES = {
    14: 1, 15: 1, 16: 1, 21: 1, 44: 1, 45: 1, 58: 1, 73: 1, 97: 1, 98: 1,
    10: 4, 77: 4, 88: 4, 89: 4, 90: 4, 91: 4,
    5: 8, 29: 8, 41: 8, 43: 8, 49: 8, 69: 8, 70: 8, 71: 8, 75: 8,
    84: 8, 85: 8, 107: 8,
    83: 12,
    37: 168,
}

_FIXED_STATE = {
    13: pack("<i", -1),  # Delay Line has no captured tap interval yet.
    28: b"\x01",  # Quantizer scale is enabled by default.
    59: pack("<I", 1),  # Pitch Shifter mode.
    86: pack("<I", 8192),  # MIDI Pitch Bend starts centered.
    102: bytes(256) + pack("<3I", 3, 3, 3) + bytes(256),  # Empty path and default knob modes.
    106: pack("<3I", 49500, 1, 1),  # Reverse Delay starts at the midpoint of its tap range.
}


def default_stock_state(module_type, options):
    """Build missing saved state from the options that will be written to the file."""
    if module_type == 4:
        steps_per_page = options.get("number_of_steps", 0) + 1
        pages = options.get("number_of_pages", 0) + 1
        tracks = options.get("num_of_tracks", 0) + 1
        extra_steps = max(0, steps_per_page * pages - 32)
        state = bytearray(572 + 2 * extra_steps * tracks)
        state[513] = 1  # Current Sequencer layout, including any extra step data.
        state[516:548] = pack("<8I", *range(1, 9))
        state[556:564] = b"\x01" * 8  # Default mode for each track.
        return bytes(state)
    if module_type == 6:
        # Each present envelope control starts in the stock knob mode (1).
        sustain = not options.get("str", 0)
        return pack(
            "<7I",
            bool(options.get("initial_delay", 0)),
            1,
            bool(options.get("hold_attack_decay", 0)),
            1,
            sustain,
            sustain and bool(options.get("hold_sustain_release", 0)),
            sustain,
        )
    if module_type == 76:
        channels = options.get("channels", 0) + 2
        pan_channels = channels if options.get("panning", 0) else 0
        gains = [1] * channels + [0] * (8 - channels)
        pans = [1] * pan_channels + [0] * (8 - pan_channels)
        return pack("<16I", *gains, *pans)
    if module_type == 104:
        channels = options.get("num_channels", 0) + 1
        return pack("<8I", *([1] * channels + [0] * (8 - channels)))
    if module_type in _FIXED_STATE:
        return _FIXED_STATE[module_type]
    return bytes(_ZERO_STATE_SIZES.get(module_type, 0))
