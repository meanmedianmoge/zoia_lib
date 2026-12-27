import platform
import re
from html import escape
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import QFontDialog, QApplication, QFileDialog, QRadioButton
import os
import json

from zoia_lib.backend.utilities import meipass


class ZOIALibrarianUtil:
    """The ZOIALibrarianUTIL class is responsible for all
    auxiliary activities that may be required by other ZOIALibrarian
    classes.
    """

    def __init__(self, ui, api, window):
        """Initializes the class with the required parameters.

        ui: The UI component of ZOIALibrarianMain
        window: A reference to the main UI window for icon consistency.
        """

        # Get the ui reference
        self.ui = ui
        self.api = api
        self.window = window

        self.dark = True
        self.row_inversion = False
        self.font = QFont("Verdana", 10)

    @staticmethod
    def welcome_html(changelog, version, image_url):
        """Wrap the current release's HTML section with the welcome header."""
        section = re.search(
            r'<section id="version-' + re.escape(version) + r'">(.*?)</section>',
            changelog, re.DOTALL,
        )
        content = section[1] if section else '<p>Select a patch to view its details.</p>'
        return (
            '<html><body style="margin: 24px;">'
            f'<p align="center"><img src="{escape(image_url, quote=True)}" width="180" height="180"></p>'
            '<h1 align="center">Welcome to ZOIA Librarian!</h1>'
            + content + '</body></html>'
        )

    def show_welcome(self):
        """Show startup content in the PatchStorage detail pane."""
        self.ui.tabs.setCurrentIndex(0)
        self.ui.table_PS.clearSelection()
        for button in self.ui.table_PS.findChildren(QRadioButton):
            button.setAutoExclusive(False)
            button.setChecked(False)
            button.setAutoExclusive(True)
        root = Path(__file__).resolve().parents[2]
        try:
            changelog = Path(meipass(root / 'documentation' / 'resources' / 'welcome-changelog.html')).read_text(encoding='utf-8')
        except OSError:
            changelog = ''
        image_path = meipass(root / 'zoia_lib' / 'interface' / 'resources' / 'splash.png')
        self.ui.text_browser_PS.setHtml(self.welcome_html(
            changelog, self.window._version, QUrl.fromLocalFile(str(image_path)).toString()
        ))
        self.ui.text_browser_PS.verticalScrollBar().setValue(0)

    def change_font(self, name):
        """Changes the font used throughout the application.
        Currently triggered via a menu action.

        name: Used to specify whether the font should be resized or
              changed to a different font family.
        """

        # Get the context.
        if name == "":
            # Case 1: Default Change Font menu option.
            ok, f = QFontDialog.getFont(self.window)
            start = False
        elif name == "+" or name == "-":
            # Case 2: Increase/Decrease font size menu option.
            f = self.ui.table_PS.font()
            f_size = f.pointSize() + 2 if name == "+" else f.pointSize() - 2
            f = f.toString().split(",")[0]
            f = QFont(f, f_size)
            ok, start = True, False
        else:
            if type(name) == str:
                # Case 3.1: Init with pref.json
                f = name.split("%")
                f = QFont(f[0], int(f[1]))
            else:
                # Case 3.2: Init without pref.json (first launch).
                f = name
            ok, start = True, True
        if ok:
            # Change the font for everything (within reason).
            self.font = f
            new_font = f
            big_font = QFont(f.toString().split(",")[0], f.pointSize() + 6)

            # self.ui.tabs.setFont(new_font)

            self.window.live_editor.set_app_font(new_font)

            # PS tab
            self.ui.table_PS.setFont(new_font)
            self.ui.table_PS.horizontalHeader().setFont(new_font)
            self.ui.text_browser_PS.setFont(big_font)
            self.ui.refresh_pch_btn.setFont(new_font)
            self.ui.btn_dwn_all.setFont(new_font)

            # Local tab
            self.ui.table_local.setFont(new_font)
            self.ui.table_local.horizontalHeader().setFont(new_font)
            self.ui.text_browser_local.setFont(big_font)
            self.ui.back_btn_local.setFont(new_font)
            self.ui.check_for_updates_btn.setFont(new_font)
            self.ui.split_version.setFont(new_font)
            self.ui.update_patch_notes.setFont(new_font)
            self.ui.upload_patch.setFont(new_font)
            self.ui.btn_show_routing.setFont(new_font)
            self.ui.page_label.setFont(new_font)
            self.ui.back_btn.setFont(new_font)
            self.ui.new_patch_btn.setFont(new_font)
            self.ui.edit_patch.setFont(new_font)
            self.ui.btn_next_page.setFont(new_font)
            self.ui.btn_prev_page.setFont(new_font)

            # SD tab
            self.ui.sd_tree.setFont(new_font)
            self.ui.table_sd_left.setFont(new_font)
            self.ui.table_sd_left.horizontalHeader().setFont(new_font)
            self.ui.table_sd_left.verticalHeader().setFont(new_font)
            self.ui.table_sd_right.setFont(new_font)
            self.ui.table_sd_right.horizontalHeader().setFont(new_font)
            self.ui.table_sd_right.verticalHeader().setFont(new_font)
            self.ui.delete_folder_sd_btn.setFont(new_font)
            self.ui.set_export_dir_btn.setFont(new_font)
            self.ui.import_all_btn.setFont(new_font)
            self.ui.import_all_ver_btn.setFont(new_font)

            # Folders tab
            self.ui.table_bank_local.setFont(new_font)
            self.ui.table_bank_local.horizontalHeader().setFont(new_font)
            self.ui.table_bank_left.setFont(new_font)
            self.ui.text_browser_viz.setFont(new_font)
            self.ui.table_bank_left.horizontalHeader().setFont(new_font)
            self.ui.table_bank_left.verticalHeader().setFont(new_font)
            self.ui.table_bank_right.setFont(new_font)
            self.ui.table_bank_right.horizontalHeader().setFont(new_font)
            self.ui.table_bank_right.verticalHeader().setFont(new_font)
            self.ui.back_btn_bank.setFont(new_font)
            self.ui.btn_save_bank.setFont(new_font)
            self.ui.btn_load_bank.setFont(new_font)
            self.ui.btn_clear_bank.setFont(new_font)
            self.ui.btn_export_bank.setFont(new_font)
            self.ui.text_browser_bank.setFont(big_font)

            if not start:
                for i in range(self.ui.table_PS.rowCount()):
                    self.ui.table_PS.cellWidget(i, 0).setFont(new_font)
                    self.ui.table_PS.cellWidget(i, 4).setFont(new_font)
                if self.ui.table_local.cellWidget(0, 0) is not None:
                    for i in range(self.ui.table_local.rowCount()):
                        self.ui.table_local.cellWidget(i, 0).setFont(new_font)
                        self.ui.table_local.cellWidget(i, 4).setFont(new_font)
                        self.ui.table_local.cellWidget(i, 5).setFont(new_font)
                for i in range(32):
                    # Need trys here in case the table does not have a
                    # cell widget there yet.
                    try:
                        self.ui.table_sd_left.cellWidget(i, 1).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_sd_left.cellWidget(i, 2).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_sd_right.cellWidget(i, 1).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_sd_right.cellWidget(i, 2).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_bank_left.cellWidget(i, 1).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_bank_left.cellWidget(i, 2).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_bank_right.cellWidget(i, 1).setFont(new_font)
                    except AttributeError:
                        pass
                    try:
                        self.ui.table_bank_right.cellWidget(i, 2).setFont(new_font)
                    except AttributeError:
                        pass
                if self.ui.table_bank_local.cellWidget(0, 0) is not None:
                    for i in range(self.ui.table_bank_local.rowCount()):
                        self.ui.table_bank_local.cellWidget(i, 0).setFont(new_font)

    def save_pref(self, w, h, sd, exp, path):
        """Saves and writes the state of a UI window to pref.json

        w: The width of the main window.
        h: The height of the main window.
        sd: The path to the root of a specified SD card.
        exp: The path to the export dir.
        path: The path to the backend .ZoiaLibraryApp directory.
        """

        # Capture the necessary specs on exit.
        window = {
            "width": w,
            "height": h,
            "font": self.ui.table_PS.horizontalHeader().font().toString().split(",")[0],
            "font_size": self.ui.table_PS.horizontalHeader().font().pointSize(),
            "sd_root": "" if sd is None else sd,
            "export_dir": "" if sd is None or exp is None else exp,
            "api_token": self.api.api_token,
            "api_user": self.api.api_usr
        }
        ps_sizes = {
            "col_0": self.ui.table_PS.columnWidth(0),
            "col_1": self.ui.table_PS.columnWidth(1),
            "col_2": self.ui.table_PS.columnWidth(2),
            "col_3": self.ui.table_PS.columnWidth(3),
            "split_left": self.ui.splitter_PS.sizes()[0],
            "split_right": self.ui.splitter_PS.sizes()[1],
        }
        local_sizes = {
            "col_0": self.ui.table_local.columnWidth(0),
            "col_1": self.ui.table_local.columnWidth(1),
            "col_2": self.ui.table_local.columnWidth(2),
            "col_3": self.ui.table_local.columnWidth(3),
            "col_4": self.ui.table_local.columnWidth(4),
            "col_5": self.ui.table_local.columnWidth(5),
            "split_left": self.ui.splitter_local.sizes()[0],
            "split_right": self.ui.splitter_local.sizes()[1],
            "split_top": self.ui.splitter_local_hori.sizes()[0],
            "split_bottom": self.ui.splitter_local_hori.sizes()[1],
        }
        sd_sizes = {
            "col_0": self.ui.table_sd_left.columnWidth(0),
            "col_1": self.ui.table_sd_left.columnWidth(1),
            "col_2": self.ui.table_sd_right.columnWidth(0),
            "col_3": self.ui.table_sd_right.columnWidth(1),
            "split_top": self.ui.splitter_sd_vert.sizes()[0],
            "split_bottom": self.ui.splitter_sd_vert.sizes()[1],
            "split_left": self.ui.splitter_sd_hori.sizes()[0],
            "split_right": self.ui.splitter_sd_hori.sizes()[1],
        }
        bank_sizes = {
            "col_0": self.ui.table_bank_left.columnWidth(0),
            "col_1": self.ui.table_bank_right.columnWidth(0),
            "col_2": self.ui.table_bank_local.columnWidth(0),
            "col_3": self.ui.table_bank_local.columnWidth(1),
            "col_4": self.ui.table_bank_local.columnWidth(2),
            "col_5": self.ui.table_bank_local.columnWidth(3),
            "split_left": self.ui.splitter_bank.sizes()[0],
            "split_middle": self.ui.splitter_bank.sizes()[1],
            "split_right": self.ui.splitter_bank.sizes()[2],
            "split_bank_left": self.ui.splitter_bank_tables.sizes()[0],
            "split_bank_right": self.ui.splitter_bank_tables.sizes()[1],
        }
        dark_mode = {"enabled": not self.dark}
        row_invert = {"enabled": not self.row_inversion}

        # Write the data to pref.json for subsequent launches.
        with open(os.path.join(path, "pref.json"), "w") as f:
            f.write(
                json.dumps(
                    [
                        window,
                        ps_sizes,
                        local_sizes,
                        sd_sizes,
                        bank_sizes,
                        dark_mode,
                        row_invert,
                    ]
                )
            )

    def toggle_dark(self):
        """Toggles the theme for the application.
        Currently triggered via a menu action.
        """

        app = QApplication.instance()
        # Pick the right stylesheet based on the OS.
        sheet = {
            ("darwin", True): "osx-light.css",
            ("windows", True): "light.css",
            ("linux", True): "light.css",
            ("darwin", False): "osx-dark.css",
            ("windows", False): "dark.css",
            ("linux", False): "dark.css",
        }[(platform.system().lower(), self.dark)]

        with open(meipass("zoia_lib/interface/resources/{}".format(sheet)), "r") as f:
            data = f.read()

        self.dark = not self.dark
        app.setStyleSheet(data)
        self.change_font(self.font)

    def row_invert(self):
        """Either enables of disables alternating row colours for
        tables depending on the previous state of the tables.
        Currently triggered via a menu action.
        """

        if self.row_inversion:
            self.ui.table_PS.setAlternatingRowColors(True)
            self.ui.table_local.setAlternatingRowColors(True)
            self.ui.table_sd_left.setAlternatingRowColors(False)
            self.ui.table_sd_right.setAlternatingRowColors(False)
            self.ui.table_bank_local.setAlternatingRowColors(False)
            self.ui.table_bank_left.setAlternatingRowColors(False)
            self.ui.table_bank_right.setAlternatingRowColors(False)
        else:
            self.ui.table_PS.setAlternatingRowColors(False)
            self.ui.table_local.setAlternatingRowColors(False)
            self.ui.table_sd_left.setAlternatingRowColors(False)
            self.ui.table_sd_right.setAlternatingRowColors(False)
            self.ui.table_bank_local.setAlternatingRowColors(False)
            self.ui.table_bank_left.setAlternatingRowColors(False)
            self.ui.table_bank_right.setAlternatingRowColors(False)

        self.row_inversion = not self.row_inversion

    def set_row_inversion(self, value):
        """Setter method to specify whether alternating rows is enabled."""
        self.row_inversion = value

    def set_dark(self, value):
        """Setter method to specify whether dark mode is enabled."""
        self.dark = value

    def set_font(self, f):
        """Setter method to specify the font to be used for the app."""
        self.font = f

    def open_local_backend(self):
        """Reveal the backend directory that this app instance uses."""

        QDesktopServices.openUrl(QUrl.fromLocalFile(self.window.path))

    def reset_api_token(self):
        """Resets the saved API token."""

        self.api.api_token = None
        self.api.api_usr = None

    def documentation(self):
        """Passes documentation to the front-end PS tab."""

        with open(meipass("documentation/resources/manual.html"), "r", errors="ignore") as f:
            manual = f.read()

        self.ui.text_browser_PS.setText(
            """
            {}
        """.format(
                manual
            )
        )

    def faq(self):
        """Passes FAQ to the front-end PS tab."""

        with open(meipass("documentation/resources/faq.html"), "r", errors="ignore") as f:
            faq = f.read()

        self.ui.text_browser_PS.setText(
            """
            {}
        """.format(
                faq
            )
        )

    def tips(self):
        """Passes Tips & Tricks to front-end PS tab."""

        with open(meipass("documentation/resources/tips.html"), "r", errors="ignore") as f:
            tips = f.read()

        self.ui.text_browser_PS.setText(
            """
            {}
        """.format(
                tips
            )
        )

    def mod_idx(self):
        """Passes Module Index to front-end PS tab."""

        with open(meipass("documentation/resources/mod.html"), "r", errors="ignore") as f:
            mod = f.read()

        self.ui.text_browser_PS.setText(
            """
            {}
        """.format(
                mod
            )
        )

    def firmware(self):
        """Passes firmware changelog to front-end PS tab."""

        with open(meipass("documentation/resources/changelog.html"), "r", errors="ignore") as f:
            logs = f.read()

        self.ui.text_browser_PS.setText(
            """
            {}
        """.format(
                logs
            )
        )

    @staticmethod
    def multi_drag_drop(rows_left, rows_right, table_1, table_2, f1):
        """Attempts to move multiple rows from one table at the same
        time. This can be within the same table or to a companion table.

        rows_left: An array containing the rows currently stored in the
                   left table.
        rows_right: And array containing the rows currently stored in
                    the right table.
        table_1: The left table associated with the multi drag/drop.
        table_2: The right table associated with the multi drag/drop.
        f1: A function to move the useful data associated with the rows.
        """

        first_item = None
        first_item_index = -1

        # Figure out which rows var to use depending on whether we
        # originate from the left or right.
        if len(rows_left) > 1 and len(rows_right) == 0:
            curr_rows = rows_left
            main_table = table_1
            other_table = table_2
        else:
            curr_rows = rows_right
            main_table = table_2
            other_table = table_1

        # Find the first entry for the current set of rows.
        for i in sorted(curr_rows):
            i = i.row()
            i = int("%d" % i)
            temp = main_table.item(i, 0)
            if temp is not None and temp.text() != "":
                first_item = temp
                first_item_index = i
                if main_table == table_2:
                    first_item_index += 32
                break
        first_item_text = first_item.text()
        dest_start = None
        for i in range(64):
            if i < 32:
                temp = table_1.item(i, 0)
            else:
                temp = table_2.item(i - 32, 0)
            if temp is not None and temp.text() == first_item_text:
                dest_start = i
                break
        if dest_start is not None:
            src_list = [int(x.row()) for x in sorted(curr_rows)]
            if curr_rows == rows_right:
                src_list = [32 + x for x in src_list]
            f1(src_list, dest_start, insert=True)

        # Delete phantom rows from row insertions.
        table_1.setRowCount(32)
        table_2.setRowCount(32)
