"""Confirm custom module requirements before modifying any SD slots."""

from PySide6.QtWidgets import QMessageBox

from zoia_lib.backend.zoib_release import (
    MODULE_RECOVERY, MODULE_SIGNAL_WARNING, VERSION, check_module_files, module_label,
)


def confirm_sd_export(window, export, patches, root):
    try:
        ids = export.custom_modules(patches)
    except (OSError, ValueError) as error:
        QMessageBox.warning(window, "Could Not Check Patches", str(error))
        return False
    if not ids:
        return True

    names = ", ".join(module_label(fid) for fid in sorted(ids))
    issues = check_module_files(root, ids)
    details = [
        "Stock firmware can show only the patch name and an empty grid. "
        "If ZoiB isn’t running, boot ZOIA with the ZoiB SD card inserted before importing.",
        f"Custom modules by ID in ZoiB {VERSION}: {names}",
    ]
    if issues:
        details.insert(0, f"Mute monitoring before loading the patch. {MODULE_SIGNAL_WARNING}")
        details.append("Check this card before the next boot. A module may still be active in memory.\n"
                       + "\n".join(issues))
    details.extend([
        "If ZoiB shows “unknown fn”, don’t save the patch. " + MODULE_RECOVERY,
        "Export anyway?",
    ])
    return QMessageBox.warning(
        window, "ZoiB Required", "\n\n".join(details),
        QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
    ) == QMessageBox.Yes
