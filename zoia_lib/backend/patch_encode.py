import json
import math
import struct

from zoia_lib.backend.patch import Patch
from zoia_lib.backend.utilities import meipass
from zoia_lib.common import errors

with open(meipass("zoia_lib/common/schemas/ModuleIndex.json")) as f:
    mod = json.load(f)

class PatchEncoder(Patch):
    """The PatchEncoder class is a child of the Patch class. It is
    responsible for ZOIA patch binary re-encoding.
    """

    def __init__(self):
        """"""
        super().__init__()

    def encode(self, pch, output_path=None, param_order_mode="order", *, terminate_names=False):
        """
        pch: parsed .bin using PatchBinary
        ================================================================
        Patch Structure:

        bytes 0-4 - Preset Size (indicates number of 4-byte chunks in file)
        bytes 5-21 - Preset Name
        bytes 22-25 - Number of Modules
        [] - List of modules
        bytes x-y - Number of connections
        [] - List of connections
        bytes x-y - Number of pages
        [] - List of page names (each is 16 bytes)
        bytes x-y Number of starred parameters
        [] - List of starred parameters
        [] - List of module colors (follows same order as list of modules)

        ================================================================
        """

        file = None
        if output_path:
            file = open(output_path, "w+b")
        color_dict = {
            "Blue": 1,
            "Green": 2,
            "Red": 3,
            "Yellow": 4,
            "Aqua": 5,
            "Magenta": 6,
            "White": 7,
            "Orange": 8,
            "Lima": 9,
            "Surf": 10,
            "Sky": 11,
            "Purple": 12,
            "Pink": 13,
            "Peach": 14,
            "Mango": 15
        }

        file_array = bytearray()
        farray = bytearray()

        patch_size = self.encode_value(pch["size"], 4)
        patch_name = self.encode_text(pch["name"], 16, terminate=terminate_names)
        module_count = self.encode_value(pch["meta"]["n_modules"], 4)

        modules_array = bytearray()
        colors_array = bytearray()

        for module in pch["modules"]:

            module_array = bytearray()

            # Determine module size (in 4-byte words)
            module_size = self.encode_value(module["size"], 4)
            module_type = self.encode_value(module["mod_idx"], 4)
            module_version = self.encode_value(module["version"], 4)
            panel_key = module.get("panel_key")
            module_page = self.encode_value(127 if panel_key is not None else module["page"], 4)
            module_color_id = module.get("header_color_id")
            if module_color_id is None:
                module_color_id = color_dict[module["color"]]
            module_color = self.encode_value(module_color_id, 4)
            key = panel_key if panel_key is not None else min(module["position"])
            module_position = self.encode_value(key, 4)
            module_params_count = self.encode_value(
                module.get("params", len(module["parameters"])), 4
            )
            module_size_bytes = self.encode_value(module["size_of_saveable_data"], 4)

            module_options = bytearray()
            options_list = self._get_options_bytes(module)
            options_padding = 8 - len(options_list)
            for option_byte in options_list:
                module_options.extend(self.encode_byte(option_byte, 1))

            if options_padding == 0:
                pass
            elif options_padding > 0:
                module_options.extend(self.encode_byte(0, options_padding))

            module_params = bytearray()
            params_count = module.get("params", len(module["parameters"]))
            params_raw = module.get("parameters_raw")
            if isinstance(params_raw, list) and len(params_raw) >= params_count:
                for value in params_raw[:params_count]:
                    module_params.extend(self.encode_value(int(value), 4))
            else:
                param_names = self._get_param_order(
                    module, params_count, order_mode=param_order_mode
                )
                for param in param_names:
                    if module["parameters"].get(param) is None:
                        module_params.extend(self.encode_value(0, 4))
                    else:
                        param_value = int(
                            round(module["parameters"][param] * 65535, 0)
                        )
                        module_params.extend(self.encode_value(param_value, 4))

                for i in range(params_count - len(param_names)):
                    module_params.extend(self.encode_value(0, 4))

            module_saved_data = bytearray()
            module_saved_data.extend(
                self._get_saved_data_bytes(module, params_count)
            )

            module_name = self.encode_text(module["name"], 16, terminate=terminate_names)

            module_array.extend(module_size)
            module_array.extend(module_type)
            module_array.extend(module_version)
            module_array.extend(module_page)
            module_array.extend(module_color)
            module_array.extend(module_position)
            module_array.extend(module_params_count)
            module_array.extend(module_size_bytes)
            module_array.extend(module_options)
            module_array.extend(module_params)
            module_array.extend(module_saved_data)
            module_array.extend(module_name)

            # Add the module byte array to the modules byte array, by first
            # appending the size of the module, then the module pch
            modules_array.extend(module_array)

            # Colors array is encoded after modules to preserve original ordering.

        # Connections Encoding Section
        connections_array = bytearray()
        connection_count_array = self.encode_value(pch["meta"]["n_connections"], 4)
        connections_array.extend(connection_count_array)
        for module, color_id in self._iter_colors(pch):
            if isinstance(color_id, str):
                color_value = color_dict[color_id]
            else:
                color_value = color_id
            colors_array.extend(self.encode_value(color_value, 4))

        for connection in pch["connections"]:
            connection_array = bytearray()

            if "strength_raw" in connection:
                source_module = connection.get("source_raw", 0)
                source_block = connection.get("source_block_raw", 0)
                dest_module = connection.get("dest_raw", 0)
                dest_block = connection.get("dest_block_raw", 0)
                strength_value = connection.get("strength_raw", 0)
            else:
                source_values = connection["source"].split(".")
                dest_values = connection["destination"].split(".")

                source_module = int(source_values[0])
                source_block = int(source_values[1])
                dest_module = int(dest_values[0])
                dest_block = int(dest_values[1])
                strength_value = int(round(connection["strength"] * 100, 0))

            source_module_number_array = self.encode_value(int(source_module), 4)
            source_output_number_array = self.encode_value(int(source_block), 4)
            dest_module_number_array = self.encode_value(int(dest_module), 4)
            dest_input_number_array = self.encode_value(int(dest_block), 4)
            connection_strength = self.encode_value(int(strength_value), 4)

            connection_array.extend(source_module_number_array)
            connection_array.extend(source_output_number_array)
            connection_array.extend(dest_module_number_array)
            connection_array.extend(dest_input_number_array)
            connection_array.extend(connection_strength)

            connections_array.extend(connection_array)

        # Build out the byte array for the pages by first calculating the number of pages,
        # then looping over them and pulling out the names
        pages_array = bytearray()
        pages_count = pch.get("pages_count", pch["meta"]["n_pages"])
        pages = pch["pages"][:pages_count]
        # The device can omit trailing unnamed pages. Keep explicit blank
        # records and extend the table when a previously unnamed page is named.
        stored_count = pch.get("page_name_count", len(pages))
        while pages and len(pages) > stored_count and not pages[-1]:
            pages = pages[:-1]
        pages_array.extend(self.encode_value(len(pages), 4))
        for page in pages:
            page_array = self.encode_text(page, 16, terminate=terminate_names)
            pages_array.extend(page_array)

        # Build out the byte array for starred params by first calculating the number
        # of starred params, then looping over them and pulling out the values to be
        # encoded per parameter
        starred_params_array = bytearray()
        starred_params_count_array = self.encode_value(pch["meta"]["n_starred"], 4)
        starred_params_array.extend(starred_params_count_array)
        for starred_param in pch["starred"]:
            starred_module_array = self.encode_value(starred_param["module"], 2)

            if starred_param["midi_cc"] == "None":
                starred_block_midi_array = self.encode_value(starred_param["block"], 2)
            else:
                cc = 128 * (starred_param["midi_cc"]+1) + starred_param["block"]
                starred_block_midi_array = self.encode_value(cc, 2)

            starred_params_array.extend(starred_module_array)
            starred_params_array.extend(starred_block_midi_array)

        # Now we stitch together the byte arrays into one large one which will be
        # analyzed for size, then written out to the binary file
        farray.extend(patch_name)
        farray.extend(module_count)
        farray.extend(modules_array)
        farray.extend(connections_array)
        farray.extend(pages_array)
        farray.extend(starred_params_array)
        farray.extend(colors_array)

        # Patch Size includes itself in the calculation!
        patch_size_array = self.encode_value(int(len(farray) / 4 + 1), 4)

        file_array.extend(patch_size_array)
        file_array.extend(farray)

        # Need some padding to fill the 32kB
        padding_length = 32764 - len(farray)
        padding = bytearray(b"\x00" * int(padding_length))
        file_array.extend(padding)

        if file:
            file.write(file_array)
            file.close()

        return file_array

    @staticmethod
    def _get_options_bytes(module):
        options_binary = module.get("options_binary", {})
        if isinstance(options_binary, (list, tuple)):
            return list(options_binary)[:8]

        options_def = None
        try:
            options_def = mod[str(module.get("mod_idx", 0))]["options"]
        except (KeyError, TypeError):
            options_def = None

        if isinstance(options_def, dict):
            options_order = list(options_def)
        elif isinstance(options_def, list):
            options_order = options_def
        else:
            options_order = list(options_binary)

        return [options_binary.get(opt, 0) for opt in options_order][:8]

    @staticmethod
    def _get_param_order(module, params_count=None, order_mode="order"):
        mod_idx = module.get("mod_idx")
        try:
            defaults = mod[str(mod_idx)].get("param_defaults", {})
        except (KeyError, TypeError):
            defaults = {}

        if order_mode == "blocks":
            blocks = module.get("blocks", {})
            if isinstance(blocks, dict):
                ordered = [name for name, meta in blocks.items() if meta.get("isParam")]
                return ordered[:params_count] if params_count is not None else ordered

        if isinstance(defaults, dict) and defaults:
            items = list(defaults.items())
            if order_mode == "order" and any(
                isinstance(meta, dict) and "order" in meta for _, meta in items
            ):
                items.sort(
                    key=lambda item: item[1].get("order", 0)
                    if isinstance(item[1], dict)
                    else 0
                )
            ordered = [name for name, _ in items]
            blocks = module.get("blocks", {})
            if isinstance(blocks, dict) and blocks:
                ordered = [
                    name
                    for name in ordered
                    if blocks.get(name, {}).get("isParam")
                ]
            return ordered[:params_count] if params_count is not None else ordered

        blocks = module.get("blocks", {})
        if isinstance(blocks, dict):
            params = [
                (name, meta)
                for name, meta in blocks.items()
                if meta.get("isParam")
            ]
            if not params:
                return []

            def _pos(item):
                return item[1].get("position", 0)

            if params_count is None:
                return [name for name, _ in sorted(params, key=_pos)]

            default_params = [item for item in params if item[1].get("isDefault")]
            if default_params:
                default_params = sorted(default_params, key=_pos)
                names = [name for name, _ in default_params]
                if len(names) >= params_count:
                    return names[:params_count]
            else:
                names = []

            remaining = [
                name
                for name, _ in sorted(params, key=_pos)
                if name not in names
            ]
            return (names + remaining)[:params_count]

        params = list(module.get("parameters", {}).keys())
        return params[:params_count] if params_count is not None else params

    def _get_saved_data_bytes(self, module, params_count):
        size_words = module.get("size", 0)
        if not size_words:
            return bytearray()

        data_words = size_words - 4 - 10 - params_count
        if data_words <= 0:
            return bytearray()

        expected_len = data_words * 4
        saved_data = module.get("saved_data", [])
        if isinstance(saved_data, (bytes, bytearray)):
            raw = bytearray(saved_data)
        else:
            raw = bytearray(saved_data)

        if len(raw) < expected_len:
            raw.extend(b"\x00" * (expected_len - len(raw)))
        elif len(raw) > expected_len:
            raw = raw[:expected_len]

        return raw

    @staticmethod
    def _iter_colors(pch):
        colors = pch.get("colors", [])
        modules = pch.get("modules", [])
        if len(colors) == len(modules):
            for module, color_id in zip(modules, colors):
                yield module, color_id
            return

        for module in modules:
            yield module, module.get("color", "")

    @staticmethod
    def round_up_to_nearest_int(n):
        return n + (4 - n) % 4

    @staticmethod
    def encode_text(text, byte_array_length, *, terminate=False):
        # Truncate on a UTF-8 character boundary. ZoiB requires a trailing NUL.
        limit = byte_array_length - int(terminate)
        encoded = (text or "").encode("utf-8")[:limit]
        encoded = encoded.decode("utf-8", errors="ignore").encode("utf-8")
        return bytearray(encoded.ljust(byte_array_length, b"\0"))

    @staticmethod
    def encode_value(value, byte_array_length):
        # Helper function used to handle non-text encoding, which is little-endian
        # and left-aligned

        # Determine the number of bits required to encode the value
        # log of 0 is undefined, so account for the edge case
        if value == 0:
            value_bytes = 2
        else:
            value_bytes = int(math.ceil(math.log(value, 2)) / 8)

        # Determine the data type string to use when requesting the struct library
        # to encode our value in a byte array
        if value_bytes > 8:
            raise errors.BinaryError(None)

        elif value_bytes > 4:
            # long long
            byte_array_format = "Q"
            used_bytes = 8

        elif value_bytes > 2:
            # Unsigned Int
            byte_array_format = "I"
            used_bytes = 4

        else:
            # Unsigned Short
            byte_array_format = "H"
            used_bytes = 2

        # Little-endian encoding is enforced to allow for cross-platform consistency
        format_string = "<{}{}x".format(byte_array_format, byte_array_length - used_bytes)

        return bytearray(struct.pack(format_string, value))

    @staticmethod
    def encode_byte(byte, byte_array_length):
        # Helper function used to handle text encoding,
        # which is sequential and left-aligned
        format_string = "B{}x".format(byte_array_length - 1)

        return bytearray(struct.pack(format_string, byte))

    @staticmethod
    def encode_bool(bool, byte_array_length):
        # Helper function used to handle text encoding,
        # which is sequential and left-aligned
        format_string = "?{}x".format(byte_array_length - 1)

        return bytearray(struct.pack(format_string, bool))
