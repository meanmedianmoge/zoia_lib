"""Resolve and remap patch cable endpoints without changing cable gains."""


def _endpoint(connection, name, raw_prefix):
    # The editor and older presets store the intended endpoints as text.
    # Native indices are a fallback when no valid text pair is available.
    try:
        module, jack = map(int, connection[name].split("."))
        if module >= 0 and jack >= 0:
            return module, jack
    except (AttributeError, KeyError, ValueError):
        pass
    try:
        module = int(connection[f"{raw_prefix}_raw"])
        jack = int(connection[f"{raw_prefix}_block_raw"])
        if module >= 0 and jack >= 0:
            return module, jack
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    raise ValueError(f"Cannot resolve cable {name} endpoint.")


def connection_endpoints(connection):
    return _endpoint(connection, "source", "source"), _endpoint(connection, "destination", "dest")


def remap_connection(connection, translate=None, *, preserve_unchanged=False):
    """Return a copy with matching endpoint fields, or None for a dropped cable."""
    source, target = connection_endpoints(connection)
    if translate is not None:
        mapped_source, mapped_target = translate(*source), translate(*target)
        if mapped_source is None or mapped_target is None:
            return None
        if preserve_unchanged and (mapped_source, mapped_target) == (source, target):
            return connection.copy()
        source, target = mapped_source, mapped_target

    source_module, source_jack = source
    target_module, target_jack = target
    return dict(
        connection,
        source=f"{source_module}.{source_jack}",
        destination=f"{target_module}.{target_jack}",
        source_raw=source_module,
        source_block_raw=source_jack,
        dest_raw=target_module,
        dest_block_raw=target_jack,
    )


def remap_connections(connections, translate, *, preserve_unchanged=False):
    result = []
    for connection in connections:
        mapped = remap_connection(connection, translate, preserve_unchanged=preserve_unchanged)
        if mapped is not None:
            result.append(mapped)
    return result


def paste_connections(connections, start, module_count):
    def translate(module, jack):
        if not 0 <= module < module_count:
            raise ValueError("Invalid supermodule cable: endpoint is outside the group.")
        return start + module, jack

    return remap_connections(connections, translate)


def shift_connections(connections, start_index, delta):
    if not connections or delta == 0:
        return

    def translate(module, jack):
        if delta < 0 and start_index <= module < start_index - delta:
            return None
        return (module + delta if module >= start_index else module), jack

    connections[:] = remap_connections(connections, translate)
