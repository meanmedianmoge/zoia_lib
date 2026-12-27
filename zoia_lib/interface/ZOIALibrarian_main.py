import json
import os
import platform
import stat
import requests
import hashlib
import re
from difflib import SequenceMatcher
from os.path import expanduser
from pathlib import Path

from PySide6 import QtCore
from PySide6.QtCore import QEvent, Qt, QThread, QTimer
from PySide6.QtGui import QAction, QIcon, QFont, QScreen
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMenu,
    QMessageBox,
    QInputDialog,
    QTableWidgetItem,
    QRadioButton,
    QFileDialog,
)

import zoia_lib.interface.ZOIALibrarian as ui_main
import zoia_lib.backend.utilities as util
import zoia_lib.common.errors as errors
from zoia_lib.interface.ZOIALibrarian_bank import ZOIALibrarianBank
from zoia_lib.interface.ZOIALibrarian_editor import ZOIALibrarianEditor
from zoia_lib.interface.ZOIALibrarian_local import ZOIALibrarianLocal
from zoia_lib.interface.ZOIALibrarian_midi import LiveEditorTab, PatchUpload
from zoia_lib.interface.ZOIALibrarian_ps import ZOIALibrarianPS
from zoia_lib.interface.ZOIALibrarian_sd import ZOIALibrarianSD
from zoia_lib.interface.ZOIALibrarian_util import ZOIALibrarianUtil
from zoia_lib.backend.api import PatchStorage
from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_delete import PatchDelete
from zoia_lib.backend.patch_export import PatchExport
from zoia_lib.backend.patch_save import PatchSave

api = PatchStorage()
save = PatchSave()
export = PatchExport()
delete = PatchDelete()
binary = PatchBinary()


class ZOIALibrarianMain(QMainWindow):
    """The ZOIALibrarian_Main class represents the frontend for the
    application. It allows users to interact with the various backend
    functions available. These include searching, downloading, sorting,
    and exporting patches; among other functions.
    Any changes made to the .ui file will not be reflected unless the
    following command is run from the UI directory:
        pyside6-uic.exe ZOIALibrarian.ui -o ZOIALibrarian.py
    Known issues:
     - Certain UI elements do not like font changes (headers, tabs, etc).
     - Deleting items in the Folders table will always delete the first entry
       if the item appears more than once.
    """

    def __init__(self):
        """Initializes the UI for the application. Currently, upon
        being launched for the first time, it uses ZOIALibrarianPS to query
        the PS API for all ZOIA patches and gets the metadata.
        Upon subsequent launches, it will search for previously stored
        metadata, compare it to the # of patches currently on PS,
        and either begin using the cached data, or get the most recent patches
        and add them to the cache; and subsequently start the application.

        Initialization consists of creating the helper UI classes, loading
        previously saved preferences regarding the application, and finally
        displaying the UI to the user beginning on the PatchStorage tab.
        """

        super().__init__()
        # Setup the UI using ZOIALibrarian.py
        self.ui = ui_main.Ui_MainWindow()
        self.ui.setupUi(self)
        self.path = save.get_backend_path()
        self._library_imported = False
        self._legacy_import_prompted = Path(self.path).parent / ".zoia-legacy-import-prompted"
        self._sandbox_library = (
            platform.system() == "Darwin"
            and "/Library/Containers/com.zoialibrarian.desktop/Data/" in self.path
        )

        # Message box init
        self.icon = QIcon(
            util.meipass(os.path.join(os.getcwd(), "zoia_lib", "interface", "resources", "logo.ico"))
        )
        self.msg = QMessageBox()
        self.msg.setWindowIcon(self.icon)

        # Helper classes init
        self.util = ZOIALibrarianUtil(self.ui, api, self)
        self.sd = ZOIALibrarianSD(
            self.ui, save, self.msg, delete, self.util, self._select_ps_metadata_link
        )
        self.bank = ZOIALibrarianBank(
            self.ui, self.path, self.sd, self.msg, self.util, self
        )
        self.ps = ZOIALibrarianPS(
            self.ui, api, self.path, self.msg, save, self.sort_and_set
        )
        self.local = ZOIALibrarianLocal(
            self.ui,
            api,
            self.path,
            self.sd,
            self.msg,
            self,
            export,
            delete,
            self.sort_and_set,
        )
        self.editor = ZOIALibrarianEditor(
            self.ui,
            self.path,
            self.msg,
            save,
            self,
            self.local
        )
        self.live_editor = LiveEditorTab(self.ui.tabs, package_backups=Path(self.path) / "Editor" / "ZoiB Backups")
        self.live_editor.patch_read.connect(self.editor.open_device_patch)
        self.live_editor.guide_finished.connect(self._show_live_editor)
        self.ui.tabs.insertTab(self.ui.tabs.indexOf(self.ui.tab_sd) + 1, self.live_editor, "Live Editor")
        self.ui.tabs.setAccessibleDescription(
            "Switch between PatchStorage, Local Storage, SD Card, Live Editor, and Banks."
        )

        # Instance variables.
        self.patch_cache = []
        self.prev_sort = None
        self.search_data_PS = None
        self.search_data_local = None
        self.search_data_bank = None
        self.search_data_local_version = None
        self.search_data_bank_version = None
        self.table_title_size = None
        self.last_folder_json = None
        self.table_local_title_size = None
        self.table_bank_local_title_size = None
        self.ps_sizes = None
        self.local_sizes = None
        self.sd_sizes = None
        self.bank_sizes = None
        self.local_pch_count = -1
        self.tab_1 = -1
        self.tab_3 = -1
        # self.add_rating = None
        # self.add_download_date = None
        self._version = '2.2'

        # Threads
        self.worker_mass = ImportMassWorker(self)
        self.worker_mass.signal.connect(self._mass_import_done)
        self.worker_mass_sd = ImportMassSDWorker(self)
        self.worker_mass_sd.signal.connect(self._mass_import_done)

        self.worker_version = ImportVersionWorker(self)
        self.worker_version.signal.connect(self._version_import_done)
        self.worker_version_sd = ImportVersionSDWorker(self)
        self.worker_version_sd.signal.connect(self._version_import_done)

        # self.worker_expander = DisplayExpandedRouting(self)
        # self.worker_expander.signal.connect(self.expand_patch_done)

        # Get the data necessary for the PS tab.
        self.ps.metadata_init()

        # Set the window icon
        self.setWindowIcon(QIcon(self.icon))

        # Disabling widgets the user doesn't have access to on startup.
        self.ui.tab_sd.setEnabled(False)
        self.ui.update_patch_notes.setEnabled(False)
        self.ui.edit_patch.setEnabled(False)
        self.ui.new_patch_btn.setEnabled(True)
        self.ui.upload_patch.setEnabled(False)
        self.ui.import_all_btn.setEnabled(False)
        self.ui.import_all_ver_btn.setEnabled(False)
        self.ui.back_btn_local.setEnabled(False)
        self.ui.back_btn_bank.setEnabled(False)
        self.ui.btn_save_bank.setEnabled(False)
        self.ui.btn_clear_bank.setEnabled(False)
        self.ui.btn_export_bank.setEnabled(False)
        self.ui.delete_folder_sd_btn.setEnabled(False)
        self.ui.set_export_dir_btn.setEnabled(True)
        self.ui.btn_load_bank.setEnabled(
            not len(os.listdir(os.path.join(self.path, "Folders"))) == 0
        )

        # Load preferences from previous sessions (if they exist)
        while os.path.exists(os.path.join(self.path, "pref.json")):
            # SD Card previously specified.
            with open(os.path.join(self.path, "pref.json"), "r") as f:
                data = json.loads(f.read())
            if data[0]["sd_root"] != "" and os.path.exists(data[0]["sd_root"]):
                self.sd.set_sd_root(data[0]["sd_root"])
                if ("export_dir" in data[0] and data[0]["sd_root"] != "" and
                    os.path.exists(data[0]["export_dir"])
                ):
                    self.sd.set_export_path(data[0]["export_dir"])
                else:
                    self.sd.set_export_path(os.path.join(self.sd.sd_root, "to_zoia"))
                self.ui.tab_sd.setEnabled(True)
                self.sd.sd_path(True, self.width())

            # Set API token as last saved
            if "api_token" in data[0]:
                api.api_token = data[0]["api_token"]

            if "api_user" in data[0]:
                api.api_usr = data[0]["api_user"]

            self.resize(data[0]["width"], data[0]["height"])

            # Font
            self.util.set_font(QFont(
                data[0].get("font") or self.util.font.family(),
                data[0].get("font_size") or self.util.font.pointSize(),
            ))

            self.ps_sizes = data[1]
            self.local_sizes = data[2]
            self.sd_sizes = data[3]
            self.bank_sizes = data[4]

            # Version check
            if "col_5" not in self.local_sizes or "col_5" not in self.bank_sizes:
                os.remove(os.path.join(self.path, "pref.json"))
                # self.add_rating = True
                self.reset_ui()
                break

            # PS Table
            # self.ui.splitter_PS.setSizes([self.ps_sizes["split_left"],
            #                               self.ps_sizes["split_right"]])
            self.ui.table_PS.setColumnWidth(0, self.ps_sizes["col_0"])
            self.ui.table_PS.setColumnWidth(1, self.ps_sizes["col_1"])
            self.ui.table_PS.setColumnWidth(2, self.ps_sizes["col_2"])
            self.ui.table_PS.setColumnWidth(3, self.ps_sizes["col_3"])

            # Local Table
            # self.ui.splitter_local.setSizes([self.local_sizes["split_left"],
            #                                  self.local_sizes["split_right"]])
            # self.ui.splitter_local_hori.setSizes([self.local_sizes["split_top"],
            #                                       self.local_sizes["split_bottom"]])
            self.ui.table_local.setColumnWidth(0, self.local_sizes["col_0"])
            self.ui.table_local.setColumnWidth(1, self.local_sizes["col_1"])
            self.ui.table_local.setColumnWidth(2, self.local_sizes["col_2"])
            self.ui.table_local.setColumnWidth(3, self.local_sizes["col_3"])
            self.ui.table_local.setColumnWidth(4, self.local_sizes["col_4"])
            self.ui.table_local.setColumnWidth(5, self.local_sizes["col_5"])

            # SD Tables
            # self.ui.splitter_sd_vert.setSizes([self.sd_sizes["split_top"],
            #                                    self.sd_sizes["split_bottom"]])
            # self.ui.splitter_sd_hori.setSizes([self.sd_sizes["split_left"],
            #                                    self.sd_sizes["split_right"]])
            self.ui.table_sd_left.setColumnWidth(0, self.sd_sizes["col_0"])
            self.ui.table_sd_left.setColumnWidth(1, self.sd_sizes["col_1"])
            self.ui.table_sd_right.setColumnWidth(0, self.sd_sizes["col_2"])
            self.ui.table_sd_right.setColumnWidth(1, self.sd_sizes["col_3"])

            # Folder Tables
            # self.ui.splitter_bank_tables.setSizes([self.bank_sizes["split_bank_left"],
            #                                        self.bank_sizes["split_bank_right"]])
            # self.ui.splitter_bank.setSizes([self.bank_sizes["split_left"],
            #                                 self.bank_sizes["split_middle"],
            #                                 self.bank_sizes["split_right"]])
            self.ui.table_bank_left.setColumnWidth(0, self.bank_sizes["col_0"])
            self.ui.table_bank_right.setColumnWidth(0, self.bank_sizes["col_1"])
            self.ui.table_bank_local.setColumnWidth(0, self.bank_sizes["col_2"])
            self.ui.table_bank_local.setColumnWidth(1, self.bank_sizes["col_3"])
            self.ui.table_bank_local.setColumnWidth(2, self.bank_sizes["col_4"])
            self.ui.table_bank_local.setColumnWidth(3, self.bank_sizes["col_5"])

            self.util.set_dark(data[5]["enabled"])
            self.util.set_row_inversion(data[6]["enabled"])
            break
        else:
            # No pref.json, use default values.
            # self.add_rating = True
            self.reset_ui()

        # Update local patches if necessary
        self.local.alpha_to_beta()
        self.local.metadata_init()

        # Connect buttons and items to methods.
        self.ui.tabs.currentChanged.connect(self.tab_switch)
        self.ui.actionAlternating_Row_Colours.triggered.connect(self.util.row_invert)
        self.ui.actionSort_by_title_A_Z.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_title_Z_A.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_date_new_old.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_date_old_new.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_likes_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_likes_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_views_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_views_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_downloads_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_downloads_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_author_A_Z.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_author_Z_A.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_rating_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_rating_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_category_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_category_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_tag_high_low.triggered.connect(self.sort_and_set)
        self.ui.actionSort_by_tag_low_high.triggered.connect(self.sort_and_set)
        self.ui.actionSpecify_SD_Card_Location.triggered.connect(
            lambda: self.sd.sd_path(False, self.width())
        )
        self.ui.actionFont.triggered.connect(lambda: self.util.change_font(""))
        self.ui.actionIncrease_Font_Size.triggered.connect(
            lambda: self.util.change_font("+")
        )
        self.ui.actionDecrease_Font_Size.triggered.connect(
            lambda: self.util.change_font("-")
        )
        self.ui.actionQuit.triggered.connect(self._try_quit)
        midi_menu = QMenu("MIDI", self)
        guide_action = midi_menu.addAction("Getting Started with Live Editor…", self.live_editor.show_guide)
        midi_menu.addAction("MIDI Test…", self._open_midi_test)
        self.ui.menubar.insertMenu(self.ui.menuHelp.menuAction(), midi_menu)
        self.ui.check_for_updates_btn.clicked.connect(
            self.local.update_local_patches_thread
        )
        self.ui.actionImport_Multiple_Patches.triggered.connect(
            self.import_multiple_menu
        )
        self.ui.actionImport_Version_History_directory.triggered.connect(
            self.import_version_menu
        )
        self.ui.actionNavigate_to_local_backend.triggered.connect(self.util.open_local_backend)
        self.import_library_action = QAction("Import Existing Library", self)
        self.import_library_action.setShortcut("Ctrl+L")
        self.ui.menuFile.insertAction(
            self.ui.actionNavigate_to_local_backend, self.import_library_action
        )
        self.import_library_action.triggered.connect(self.import_existing_library)
        self.import_library_action.setVisible(self._sandbox_library)
        self.welcome_action = QAction("Welcome", self)
        self.welcome_action.setShortcut("Ctrl+W")
        self.ui.menuHelp.insertAction(self.ui.actionDocumentation, self.welcome_action)
        self.welcome_action.triggered.connect(self.util.show_welcome)
        self.ui.menuHelp.insertAction(self.ui.actionDocumentation, guide_action)
        self.ui.actionReset_API_Token.triggered.connect(self.util.reset_api_token)
        self.ui.refresh_pch_btn.clicked.connect(self.ps.reload_ps_thread)
        self.ui.update_patch_notes.clicked.connect(self.local.update_patch_notes)
        self.ui.upload_patch.clicked.connect(self.local.upload_patch)
        self.ui.split_version.clicked.connect(self.local.split_version_history)
        self.ui.actionImport_A_Patch.triggered.connect(self.import_patch)
        self.ui.actionReset_Sizes.triggered.connect(self.reset_ui)
        self.ui.actionCheck_for_Updates.triggered.connect(self.check_for_updates)
        self.ui.actionDocumentation.triggered.connect(self.util.documentation)
        self.ui.actionFAQ.triggered.connect(self.util.faq)
        self.ui.actionTips_Tricks.triggered.connect(self.util.tips)
        self.ui.actionModule_Index.triggered.connect(self.util.mod_idx)
        self.ui.actionFirmware_Files.triggered.connect(self.util.firmware)
        self.ui.table_local.cellDoubleClicked.connect(
            self.local.handle_title_double_click
        )
        self.ui.table_local.installEventFilter(self)
        self.ui.table_sd_left.installEventFilter(self)
        self.ui.table_sd_right.installEventFilter(self)
        self.ui.table_bank_local.installEventFilter(self)
        self.ui.table_bank_left.installEventFilter(self)
        self.ui.table_bank_right.installEventFilter(self)
        self.ui.searchbar_PS.returnPressed.connect(self.search)
        self.ui.searchbar_local.returnPressed.connect(self.search)
        self.ui.searchbar_bank.returnPressed.connect(self.search)
        self.ui.searchbar_PS.installEventFilter(self)
        self.ui.searchbar_local.installEventFilter(self)
        self.ui.searchbar_bank.installEventFilter(self)
        self.ui.sd_tree.clicked.connect(self.sd.prepare_sd_view)
        self.ui.import_all_btn.clicked.connect(self._mass_import_thread_sd)
        self.ui.import_all_ver_btn.clicked.connect(self._version_import_thread_sd)
        self.ui.back_btn_local.clicked.connect(self.local.go_back)
        self.ui.new_patch_btn.clicked.connect(self.editor.new_patch)
        self.ui.edit_patch.clicked.connect(self.editor.edit_patch)
        self.ui.back_btn_bank.clicked.connect(self.local.go_back)
        self.ui.btn_load_bank.clicked.connect(self.bank.load_bank)
        self.ui.btn_save_bank.clicked.connect(lambda: self.bank.save_bank(self))
        self.ui.btn_clear_bank.clicked.connect(self.bank.clear_bank)
        self.ui.btn_export_bank.clicked.connect(
            lambda: self.bank.export_bank(self.sd, export, self)
        )
        self.ui.delete_folder_sd_btn.clicked.connect(self.sd.delete_sd_item)
        self.ui.set_export_dir_btn.clicked.connect(self.sd.export_path)
        self.ui.actionToggle_Dark_Mode_2.triggered.connect(self.util.toggle_dark)
        self.ui.btn_dwn_all.clicked.connect(self.ps.download_all_thread)
        self.ui.btn_show_routing.clicked.connect(self.local.setup_exp)
        self.ui.back_btn.clicked.connect(self.local.viz_reset)
        self.ui.btn_next_page.clicked.connect(self.local.viz_page)
        self.ui.btn_prev_page.clicked.connect(self.local.viz_page)
        for i in range(40):
            btn = self.local.get_btn(i)
            btn.clicked.connect(self.local.viz_display)

        # Apply the theme and the saved or default font.
        self.util.toggle_dark()

        # Set the rows
        self.util.row_invert()

        # Modify the display sizes for some widgets.
        if self.ps_sizes is None:
            self.ui.splitter_PS.setSizes([self.width() * 0.55, self.width() * 0.45])
        else:
            self.ui.splitter_PS.setSizes(
                [self.ps_sizes["split_left"], self.ps_sizes["split_right"]]
            )
        if self.local_sizes is None:
            self.ui.splitter_local.setSizes([self.width() * 0.6, self.width() * 0.4])
            self.ui.splitter_local_hori.setSizes(
                [self.height() * 0.65, self.height() * 0.35]
            )
        else:
            self.ui.splitter_local.setSizes(
                [self.local_sizes["split_left"], self.local_sizes["split_right"]]
            )
            self.ui.splitter_local_hori.setSizes(
                [self.local_sizes["split_top"], self.local_sizes["split_bottom"]]
            )
        if self.sd_sizes is None:
            self.ui.splitter_sd_hori.setSizes([self.width() * 0.5, self.width() * 0.5])
            self.ui.splitter_sd_vert.setSizes(
                [self.height() * 0.4, self.height() * 0.6]
            )
        else:
            self.ui.splitter_sd_vert.setSizes(
                [self.sd_sizes["split_top"], self.sd_sizes["split_bottom"]]
            )
            self.ui.splitter_sd_hori.setSizes(
                [self.sd_sizes["split_left"], self.sd_sizes["split_right"]]
            )
        if self.bank_sizes is None:
            self.ui.splitter_bank.setSizes(
                [self.width() * 0.535, self.width() * 0.465, self.width() * 0]
            )
            self.ui.splitter_bank_tables.setSizes(
                [self.width() * 0.5, self.width() * 0.5]
            )
        else:
            self.ui.splitter_bank.setSizes(
                [
                    self.bank_sizes["split_left"],
                    self.bank_sizes["split_middle"],
                    self.bank_sizes["split_right"],
                ]
            )
            self.ui.splitter_bank_tables.setSizes(
                [
                    self.bank_sizes["split_bank_left"],
                    self.bank_sizes["split_bank_right"],
                ]
            )

        # Sort and set the data.
        self.sort_and_set()

        # Center the application on launch.
        self.util.show_welcome()
        frame = self.frameGeometry()
        center = QScreen.availableGeometry(QApplication.primaryScreen()).center()
        frame.moveCenter(center)
        self.move(frame.topLeft())

        # Check for any app updates
        self.check_for_updates()
        if self._sandbox_library and not self._legacy_import_prompted.exists():
            QTimer.singleShot(0, self._offer_existing_library)

    def _offer_existing_library(self):
        self._legacy_import_prompted.touch()
        source = util.legacy_library_path()
        try:
            if not stat.S_ISDIR(source.stat().st_mode):
                return
        except FileNotFoundError:
            return
        except OSError as error:
            QMessageBox.critical(self, "Cannot read existing library", str(error))
            return
        choice = QMessageBox.question(
            self,
            "Import existing library?",
            "Would you like to import your existing ZOIA Librarian library? "
            "This will replace the library in this app's sandbox. "
            "You can do this later from File > Import Existing Library.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if choice == QMessageBox.Yes:
            self.import_existing_library()

    def import_existing_library(self):
        source = util.legacy_library_path()
        try:
            if not stat.S_ISDIR(source.stat().st_mode):
                raise FileNotFoundError(f"No existing library was found at {source}.")
            next(source.iterdir(), None)
        except OSError as error:
            QMessageBox.critical(
                self,
                "Cannot read existing library",
                f"Cannot read the existing library at {source}: {error}",
            )
            return
        if QMessageBox.question(
            self,
            "Replace sandbox library?",
            "Copy the existing local library into this app's sandbox, replacing "
            "its patches, folders, metadata, and preferences? "
            "The existing local library will not be changed.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            util.import_library(source, self.path)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "Import failed", str(error))
            return
        self._library_imported = True
        QMessageBox.information(
            self, "Import complete", "The library was imported. Relaunch the app to load it."
        )
        self.close()

    def tab_switch(self):
        """Actions performed whenever a tab is switched to within the
        application.
        """

        # Reset the previous tag/cat (if it existed).
        self.local.set_prev_tag_cat(None)
        current_tab = self.ui.tabs.currentWidget()
        if current_tab in (self.ui.tab_ls, self.ui.tab_bank):
            # Defer sizing until the tab layout is finalized.
            QTimer.singleShot(0, lambda: self.reset_ui(tab=1))
            # Only reload the table data if we need to (new # of patches).
            if (
                (
                    current_tab is self.ui.tab_ls
                    and self.ui.table_local.rowCount() == 1
                )
                or (
                    current_tab is self.ui.tab_bank
                    and self.ui.table_bank_local.rowCount() == 1
                )
                or self.local_pch_count == -1
                or self.local_pch_count != len(os.listdir(self.path))
                or self.tab_1 != self.tab_3
            ):
                # tab toggle to allow other table to refresh
                if (
                    self.local_pch_count != len(os.listdir(self.path))
                    and self.local_pch_count != -1
                ) or self.tab_1 != self.tab_3:
                    if current_tab is self.ui.tab_ls:
                        self.tab_1 = 0
                    if current_tab is self.ui.tab_bank:
                        self.tab_3 = 0

                    if self.tab_1 == self.tab_3:
                        self.tab_1 = -1
                        self.tab_3 = -1

                self.local.get_local_patches()
                self.local_pch_count = len(os.listdir(self.path))
            # Context cleanup
            if current_tab is self.ui.tab_bank:
                self.ui.text_browser_bank.setText("")
            else:
                self.ui.text_browser_local.setText("")
                self.ui.page_label.setText("")
                self.ui.update_patch_notes.setEnabled(False)
                self.ui.upload_patch.setEnabled(False)
                self.ui.text_browser_viz.setText("")
                self.ui.btn_prev_page.setEnabled(False)
                self.ui.btn_next_page.setEnabled(False)
                self.local.viz_disable()
        elif current_tab is self.ui.tab_sd:
            # SD card tab, need to check if an SD card has been specified.
            if self.sd.get_sd_root() is None:
                self.msg.setWindowTitle("No SD Path")
                self.msg.setIcon(QMessageBox.Information)
                self.msg.setText("Please specify your SD card path.")
                self.msg.setStandardButtons(QMessageBox.Ok)
                self.msg.exec_()
                self.sd.sd_path(False, self.width())
                if self.sd.get_sd_root() is None:
                    # user cancelled without providing a path
                    self.ui.tabs.setCurrentWidget(self.ui.tab_ls)
        elif current_tab is self.ui.tab_ps and self.ui.table_PS.rowCount() == 1:
            # We started the app with no internet, need to check if there
            # is a connection now and retry to get the patches.
            api_2 = PatchStorage()
            self.ps = ZOIALibrarianPS(
                self.ui, api_2, self.path, self.msg, save, self.sort_and_set
            )
            self.ps.metadata_init()

        self.sort_and_set()

    @staticmethod
    def _join_named_items(items, index):
        """Formats a list of named metadata items into readable text."""

        names = [item.get("name", "") for item in items if item.get("name", "")]
        length = len(names)
        if length > 2:
            return ", ".join(names[:-1]) + ", and " + names[-1]
        if length == 2:
            return names[0] + " and " + names[1]
        if length == 1:
            return names[0]
        return "No " + index

    @staticmethod
    def _compact_tags_text(items, max_tags=8):
        """Returns a compact tags preview to prevent oversized table rows."""

        names = [item.get("name", "") for item in items if item.get("name", "")]
        if not names:
            return "No tags"
        if len(names) <= max_tags:
            return ZOIALibrarianMain._join_named_items(items, "tags")

        visible = names[:max_tags]
        remaining = len(names) - max_tags
        return ", ".join(visible) + ", +" + str(remaining) + " more"

    def set_data(self, search=False, version=False):
        """Sets the data for the various patch tables. This is done
        when the app begins, whenever a tab is returned to, whenever a
        search is initiated within a tab, or whenever a version history
        is expanded.
        This is for use with table_PS, table_local, and table_bank. For
        other tables, please see set_data_sd().

        search: True if we need are setting the data after a search has
                initiated, False otherwise. Defaults to False.
        version: True if we are using patch version data,
                 False otherwise. Defaults to False.
        """

        # Figure out what table we are working with.
        current_tab = self.ui.tabs.currentWidget()

        # Get the current table.
        curr_table = {
            self.ui.tab_ps: self.ui.table_PS,
            self.ui.tab_ls: self.ui.table_local,
            self.ui.tab_bank: self.ui.table_bank_local,
        }.get(current_tab)
        if curr_table is None:
            return

        # Clear the contents of the table
        curr_table.clearContents()

        # Figure out the data we are using.
        data = {
            (self.ui.tab_ps, True, False): self.search_data_PS,
            (self.ui.tab_ps, False, False): self.ps.get_data_ps(),
            (self.ui.tab_ls, True, True): self.search_data_local_version,
            (self.ui.tab_ls, False, True): self.local.get_data_local_version(),
            (self.ui.tab_ls, True, False): self.search_data_local,
            (self.ui.tab_ls, False, False): self.local.get_data_local(),
            (self.ui.tab_bank, True, True): self.search_data_bank_version,
            (self.ui.tab_bank, False, True): self.local.get_data_bank_version(),
            (self.ui.tab_bank, True, False): self.search_data_bank,
            (self.ui.tab_bank, False, False): self.local.get_data_bank(),
        }[(current_tab, search, version)]

        data_length = len(data)

        # Set the rows for the table.
        curr_table.setRowCount(data_length)

        # Iterate through the data so that we can set each row.
        for i in range(data_length):
            idx = str(data[i]["id"])
            title = data[i]["title"]
            # Button for the header "Title"
            btn_title = QRadioButton(title, self)
            # Wrap the title if it exceeds 24 characters in length.
            if len(title) > 24:
                temp = title.split(" ")
                count = 0
                title = ""
                for text in temp:
                    title += text + " "
                    count += len(text) + 1
                    if count > 24:
                        count = 0
                        title += "\n"
                btn_title.setText(title.rstrip())
            # Check to see if we are in a version directory.
            if (current_tab is self.ui.tab_ls and self.ui.back_btn_local.isEnabled()) or (
                current_tab is self.ui.tab_bank and self.ui.back_btn_bank.isEnabled()
            ):
                btn_title.setObjectName("{}_v{}".format(idx, str(data[i]["revision"])))
                btn_title.setText(
                    data[i]["files"][0]["filename"]
                    .split(".")[0]
                    .split("_zoia_")[-1]
                    .replace("_", " ")
                )
            # Check to see if we need to add the version text outside of
            # a version directory to show you can enter one.
            elif (current_tab is self.ui.tab_ls and not self.ui.back_btn_local.isEnabled()) or (
                current_tab is self.ui.tab_bank and not self.ui.back_btn_bank.isEnabled()
            ):
                if self.local.has_multiple_versions(idx):
                    btn_title.setText(title.rstrip() + "\n[Multiple Versions]")
                btn_title.setObjectName(idx)
            else:
                btn_title.setObjectName(idx)
            # Connect the button and insert into the table.
            btn_title.toggled.connect(self.display_patch_info)
            btn_title.setFont(self.ui.table_PS.font())
            if current_tab is self.ui.tab_ls:
                btn_title.setProperty("row", i)
                btn_title.installEventFilter(self.local)
            curr_table.setCellWidget(i, 0, btn_title)

            # Text for the headers "Tags" and "Categories"
            for j in range(2):
                index = "tags" if j == 0 else "categories"
                full_text = self._join_named_items(data[i][index], index)
                display_text = (
                    self._compact_tags_text(data[i][index])
                    if index == "tags"
                    else full_text
                )

                text_item = QTableWidgetItem(display_text)
                text_item.setTextAlignment(Qt.AlignCenter)
                if display_text != full_text:
                    text_item.setToolTip(full_text)
                # Can only edit tags/cats in Local Storage View.
                if (
                    current_tab is self.ui.tab_ls
                    and not self.ui.back_btn_local.isEnabled()
                    and self.local.has_multiple_versions(idx)
                ):
                    text_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                curr_table.setItem(i, j + 1, text_item)

            # Text for the header "Date Modified"
            if current_tab is self.ui.tab_ps or current_tab is self.ui.tab_ls:
                date = QTableWidgetItem(data[i]["updated_at"][:10])
                date.setTextAlignment(Qt.AlignCenter)
                date.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                curr_table.setItem(i, 3, date)

            # If we are on tab index 0, we need a "Download" header item.
            if current_tab is self.ui.tab_ps:
                self.ps.create_dwn_btn(i, idx)

            # If we are on tab index 1, we need "Rating", "Export",
            # and "Delete" header items.
            if current_tab is self.ui.tab_ls:
                self.local.create_rating_ticker(i, data[i]["rating"])
                self.local.create_expt_and_del_btns(
                    btn_title, i, idx, str(data[i]["revision"])
                )

            # Numerical rating for "Rating" header, which is
            # different in the Folders tab (non-editable).
            if current_tab is self.ui.tab_bank:
                index = "rating"
                try:
                    if data[i][index] < 0 or data[i][index] > 5:
                        raise errors.SortingError(data[i][index], 901)
                    text = "{}".format(data[i][index])
                except KeyError:
                    text = ""

                text_item = QTableWidgetItem(text)
                text_item.setTextAlignment(Qt.AlignCenter)
                text_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                curr_table.setItem(i, 3, text_item)

                # Also need a "Add to Folder" header item.
                self.bank.create_add_btn(btn_title, i, idx)

        # Also set the title size and resize the columns.
        # Only use defaults if pref.json doesn't exist.
        if current_tab is self.ui.tab_ps and self.ps_sizes is None:
            curr_table.resizeColumnsToContents()
            curr_table.setColumnWidth(0, self.width() * 0.165)
            curr_table.setColumnWidth(1, self.width() * 0.135)
            curr_table.setColumnWidth(2, self.width() * 0.075)
            curr_table.setColumnWidth(3, self.width() * 0.075)
            self.ui.splitter_PS.setSizes([self.width() * 0.55, self.width() * 0.45])
            self.ps_sizes = {
                "col_0": curr_table.columnWidth(0),
                "col_1": curr_table.columnWidth(1),
                "col_2": curr_table.columnWidth(2),
                "col_3": curr_table.columnWidth(3),
                "split_left": self.ui.splitter_PS.sizes()[0],
                "split_right": self.ui.splitter_PS.sizes()[1],
            }

        elif current_tab is self.ui.tab_ls and self.local_sizes is None:
            curr_table.resizeColumnsToContents()
            curr_table.setColumnWidth(0, self.width() * 0.165)
            curr_table.setColumnWidth(1, self.width() * 0.125)
            curr_table.setColumnWidth(2, self.width() * 0.065)
            curr_table.setColumnWidth(3, self.width() * 0.075)
            curr_table.setColumnWidth(4, self.width() * 0.045)
            curr_table.setColumnWidth(5, self.width() * 0.065)
            self.local_sizes = {
                "col_0": curr_table.columnWidth(0),
                "col_1": curr_table.columnWidth(1),
                "col_2": curr_table.columnWidth(2),
                "col_3": curr_table.columnWidth(3),
                "col_4": curr_table.columnWidth(4),
                "col_5": curr_table.columnWidth(5),
                "split_left": self.ui.splitter_local.sizes()[0],
                "split_right": self.ui.splitter_local.sizes()[1],
                "split_top": self.ui.splitter_local_hori.sizes()[0],
                "split_bottom": self.ui.splitter_local_hori.sizes()[1],
            }

        elif current_tab is self.ui.tab_sd and self.sd_sizes is None:
            curr_table.resizeColumnsToContents()
            curr_table.setColumnWidth(0, self.width() * 0.25)
            curr_table.setColumnWidth(1, self.width() * 0.125)
            curr_table.setColumnWidth(2, self.width() * 0.25)
            curr_table.setColumnWidth(3, self.width() * 0.125)
            self.ui.splitter_sd_hori.setSizes([self.width() * 0.5, self.width() * 0.5])
            self.ui.splitter_sd_vert.setSizes([self.width() * 0.4, self.width() * 0.6])

            self.sd_sizes = {
                "col_0": curr_table.columnWidth(0),
                "col_1": curr_table.columnWidth(1),
                "col_2": curr_table.columnWidth(2),
                "col_3": curr_table.columnWidth(3),
                "split_top": self.ui.splitter_sd_hori.sizes()[0],
                "split_bottom": self.ui.splitter_sd_hori.sizes()[1],
                "split_left": self.ui.splitter_sd_vert.sizes()[0],
                "split_right": self.ui.splitter_sd_vert.sizes()[1],
            }

        elif current_tab is self.ui.tab_bank and self.bank_sizes is None:
            curr_table.resizeColumnsToContents()
            curr_table.setColumnWidth(0, self.width() * 0.16)
            curr_table.setColumnWidth(1, self.width() * 0.11)
            curr_table.setColumnWidth(2, self.width() * 0.0625)
            curr_table.setColumnWidth(3, self.width() * 0.035)
            self.ui.splitter_bank.setSizes(
                [self.width() * 0.535, self.width() * 0.465, self.width() * 0]
            )
            self.ui.splitter_bank_tables.setSizes(
                [self.width() * 0.5, self.width() * 0.5]
            )

            self.bank_sizes = {
                "col_0": curr_table.columnWidth(0),
                "col_1": curr_table.columnWidth(1),
                "col_2": curr_table.columnWidth(2),
                "col_3": curr_table.columnWidth(3),
                "col_4": curr_table.columnWidth(4),
                "col_5": curr_table.columnWidth(5),
                "split_left": self.ui.splitter_bank.sizes()[0],
                "split_middle": self.ui.splitter_bank.sizes()[1],
                "split_right": self.ui.splitter_bank.sizes()[2],
                "split_bank_left": self.ui.splitter_bank_tables.sizes()[0],
                "split_bank_right": self.ui.splitter_bank_tables.sizes()[1],
            }

        curr_table.resizeRowsToContents()

    def reset_ui(self, tab=None):
        """Resets the UI panels and tables to their default positions.
        Upon closing the application, pref.json will include the defaults.
        Currently triggered via a menu action.
        """

        if not tab:
            # Reset PS sizes
            self.ui.splitter_PS.setSizes([self.width() * 0.55, self.width() * 0.45])
            self.ui.table_PS.resizeColumnsToContents()
            self.ui.table_PS.setColumnWidth(0, self.width() * 0.165)
            self.ui.table_PS.setColumnWidth(1, self.width() * 0.135)
            self.ui.table_PS.setColumnWidth(2, self.width() * 0.075)
            self.ui.table_PS.setColumnWidth(3, self.width() * 0.075)

            # Reset local sizes
            self.ui.splitter_local.setSizes([self.width() * 0.6, self.width() * 0.4])
            self.ui.splitter_local_hori.setSizes(
                [self.height() * 0.65, self.height() * 0.35]
            )
            self.ui.table_local.resizeColumnsToContents()
            self.ui.table_local.setColumnWidth(0, self.width() * 0.165)
            self.ui.table_local.setColumnWidth(1, self.width() * 0.125)
            self.ui.table_local.setColumnWidth(2, self.width() * 0.065)
            self.ui.table_local.setColumnWidth(3, self.width() * 0.075)
            self.ui.table_local.setColumnWidth(4, self.width() * 0.045)
            self.ui.table_local.setColumnWidth(5, self.width() * 0.065)

            # Reset SD sizes
            self.ui.splitter_sd_hori.setSizes([self.width() * 0.5, self.width() * 0.5])
            self.ui.splitter_sd_vert.setSizes([self.height() * 0.4, self.height() * 0.6])
            self.ui.table_sd_left.setColumnWidth(0, self.width() * 0.25)
            self.ui.table_sd_left.setColumnWidth(1, self.width() * 0.125)
            self.ui.table_sd_right.setColumnWidth(0, self.width() * 0.25)
            self.ui.table_sd_right.setColumnWidth(1, self.width() * 0.125)

            # Reset bank sizes
            self.ui.splitter_bank.setSizes(
                [self.width() * 0.535, self.width() * 0.465, self.width() * 0]
            )
            self.ui.splitter_bank_tables.setSizes([self.width() * 0.5, self.width() * 0.5])
            self.ui.table_bank_left.setColumnWidth(0, self.width() * 0.14)
            self.ui.table_bank_right.setColumnWidth(0, self.width() * 0.14)
            self.ui.table_bank_local.setColumnWidth(0, self.width() * 0.16)
            self.ui.table_bank_local.setColumnWidth(1, self.width() * 0.11)
            self.ui.table_bank_local.setColumnWidth(2, self.width() * 0.0625)
            self.ui.table_bank_local.setColumnWidth(3, self.width() * 0.035)

        else:
            # Reset local sizes
            self.ui.splitter_local.setSizes([self.width() * 0.6, self.width() * 0.4])
            self.ui.splitter_local_hori.setSizes(
                [self.height() * 0.65, self.height() * 0.35]
            )
            self.ui.table_local.resizeColumnsToContents()
            self.ui.table_local.setColumnWidth(0, self.width() * 0.165)
            self.ui.table_local.setColumnWidth(1, self.width() * 0.125)
            self.ui.table_local.setColumnWidth(2, self.width() * 0.065)
            self.ui.table_local.setColumnWidth(3, self.width() * 0.075)
            self.ui.table_local.setColumnWidth(4, self.width() * 0.045)
            self.ui.table_local.setColumnWidth(5, self.width() * 0.065)

            # Reset bank sizes
            self.ui.splitter_bank.setSizes(
                [self.width() * 0.535, self.width() * 0.465, self.width() * 0]
            )
            self.ui.splitter_bank_tables.setSizes([self.width() * 0.5, self.width() * 0.5])
            self.ui.table_bank_left.setColumnWidth(0, self.width() * 0.14)
            self.ui.table_bank_right.setColumnWidth(0, self.width() * 0.14)
            self.ui.table_bank_local.setColumnWidth(0, self.width() * 0.16)
            self.ui.table_bank_local.setColumnWidth(1, self.width() * 0.11)
            self.ui.table_bank_local.setColumnWidth(2, self.width() * 0.0625)
            self.ui.table_bank_local.setColumnWidth(3, self.width() * 0.035)

        self.showMaximized()

    def display_patch_info(self):
        """Queries the PS API for additional patch information whenever
        a patch is selected in the PS table or local table. Information
        is displayed via HTML.
        Should the patch contain multiple versions, a call to
        display_patch_versions() is ran instead.
        Currently triggered via a radio button selection.
        """

        current_tab = self.ui.tabs.currentWidget()
        if current_tab not in (self.ui.tab_ps, self.ui.tab_ls, self.ui.tab_bank):
            return
        skip = False

        # The "sender" here is every radio button, so we need to see
        # which one is actually checked.
        if self.sender().isChecked():
            if (
                current_tab in (self.ui.tab_ls, self.ui.tab_bank)
                and "_" not in self.sender().objectName()
                and self.local.has_multiple_versions(self.sender().objectName())
            ):
                # We are pointing to a version directory.
                self.display_patch_versions(current_tab is self.ui.tab_ls)
                return
            # Get the name/version (if applicable).
            name = self.sender().objectName()
            ver = ""
            if "_" in name:
                name, ver = name.split("_")
            curr_browser = None
            # Special case, we are on the PS tab. We have a rolling patch cache
            # to reference so a user can't log multiple views on a patch.
            if current_tab is self.ui.tab_ps:
                curr_browser = self.ui.text_browser_PS
                content = None
                # Try to find the selected item in the patch cache.
                for pch in self.patch_cache:
                    if str(pch["id"]) == name:
                        # Found it, no query needed.
                        content = pch
                        skip = True
                        break
                if content is None:
                    try:
                        # Didn't find it, need to query.
                        content = api.get_patch_meta(name)
                        # Add it to the cache for next time.
                        self.patch_cache.append(content)
                    except Exception as e:
                        # Let the user know the API failed.
                        self.ui.statusbar.showMessage(
                            "API connection failed.", timeout=5000
                        )
                        self.msg.setWindowTitle("API Error")
                        self.msg.setIcon(QMessageBox.Information)
                        self.msg.setText(
                            "Failed to retrieve the patch metadata "
                            "from PatchStorage."
                        )
                        self.msg.setDetailedText(str(e))
                        self.msg.setStandardButtons(QMessageBox.Ok)
                        self.msg.exec_()
                        self.msg.setDetailedText("")
            else:
                # Get the context.
                viz_browser = None
                if current_tab is self.ui.tab_ls:
                    curr_browser = self.ui.text_browser_local
                    viz_browser = self.ui.page_label
                    self.ui.update_patch_notes.setEnabled(True)
                    self.ui.edit_patch.setEnabled(True)
                    if not self.ui.back_btn_local.isEnabled():
                        # Only enable for single version patches.
                        self.ui.upload_patch.setEnabled(True)
                    self.ui.text_browser_viz.setText("")
                elif current_tab is self.ui.tab_bank:
                    curr_browser = self.ui.text_browser_bank
                patch_dir = os.path.join(self.path, name)

                # Resolve a real patch stem from disk so edge cases like a
                # single remaining version file (e.g. id_v4.json) are handled.
                patch_stem = None
                if ver != "":
                    version_stem = "{}_{}".format(name, ver)
                    if os.path.isfile(os.path.join(patch_dir, version_stem + ".json")):
                        patch_stem = version_stem
                if patch_stem is None and os.path.isfile(
                    os.path.join(patch_dir, name + ".json")
                ):
                    patch_stem = name
                if patch_stem is None and os.path.isdir(patch_dir):
                    candidates = []
                    for entry in os.listdir(patch_dir):
                        if not entry.endswith(".json"):
                            continue
                        stem = entry[:-5]
                        if not stem.startswith(name + "_v"):
                            continue
                        suffix = stem.split("_v")[-1]
                        ver_num = int(suffix) if suffix.isdigit() else -1
                        candidates.append((ver_num, stem))
                    if candidates:
                        candidates.sort(reverse=True)
                        patch_stem = candidates[0][1]
                if patch_stem is None:
                    raise FileNotFoundError(
                        "No metadata file found for patch {}".format(name)
                    )

                self.local.set_local_selected(patch_stem)
                with open(os.path.join(patch_dir, patch_stem + ".json")) as f:
                    content = json.loads(f.read())
                # We are on the Local Storage View, so set the viz up.
                if viz_browser is not None:
                    self.local.clear_viz()
                    bin_path = os.path.join(patch_dir, patch_stem + ".bin")
                    if not os.path.isfile(bin_path):
                        fallback_bin = os.path.join(patch_dir, name + ".bin")
                        if os.path.isfile(fallback_bin):
                            bin_path = fallback_bin
                    try:
                        with open(bin_path, "rb") as f:
                            viz = binary.parse_data(f.read())
                        self.local.setup_viz(viz)
                        self.ui.btn_show_routing.setEnabled(True)
                    except Exception as exc:
                        # Leave info view usable even if a binary is malformed.
                        self.local.clear_viz()
                        self.ui.text_browser_viz.setPlainText(
                            f"Could not visualize this patch: {exc}"
                        )

            # HTML code for the patch preview.
            if not skip:
                if content["preview_url"] == "":
                    content["preview_url"] = "None provided"
                else:
                    content["preview_url"] = (
                        "<a href=" + content["preview_url"] + ">Click here</a>"
                    )

                # Direct link to PS
                if "link" not in content and "url" in content:
                    obj = "url"
                elif "link" in content and "url" not in content:
                    obj = "link"
                else:
                    obj = "link"
                if (
                    obj not in content
                    or content[obj] is None
                    or content[obj] == ""
                ):
                    content["self"] = content["title"]
                else:
                    content["self"] = """<a href="{}">{}</a>""".format(
                        content[obj], content["title"]
                    )

            if (
                "license" not in content
                or content["license"] is None
                or content["license"]["name"] == ""
            ):
                legal = "None provided"
            else:
                legal = content["license"]["name"]

            content["content"] = content["content"].replace("\n", "<br/>")

            # Artwork
            img_html = ""
            if content.get("artwork"):
                img_dir = os.path.join(self.path, "art_cache")
                os.makedirs(img_dir, exist_ok=True)
                img_hash = hashlib.md5(content["artwork"]["url"].encode()).hexdigest()
                img_path = os.path.join(img_dir, img_hash + ".png")
                try:
                    if not os.path.exists(img_path):
                        import urllib.request
                        urllib.request.urlretrieve(content["artwork"]["url"], img_path)
                except Exception:
                    img_path = None
                if img_path is not None and os.path.exists(img_path):
                    img_src = img_path.replace("\\", "/")
                    img_html = f'<img src="{img_src}" width="220" style="float:right; margin:8px; border-radius:8px; box-shadow:0 2px 8px #888;">'

            html = f"""
            <html>
            <head>
            <style>
                .patch-header {{ font-size: 1.5em; font-weight: bold; margin-bottom: 4px; }}
                .patch-meta {{ color: #666; font-size: 1em; margin-bottom: 8px; }}
                .patch-label {{ font-weight: bold; }}
                .patch-notes {{ margin-top: 12px; font-size: 1.05em; line-height: 1.5; }}
                .patch-table td {{ padding: 2px 8px; vertical-align: top; }}
            </style>
            </head>
            <body>
            <div style="overflow:auto;">
                {img_html}
                <div class="patch-header">{content['self']}</div>
                <table class="patch-table">
                    <tr><td class="patch-label">Author:</td><td>{content['author']['name']}</td></tr>
                    <tr><td class="patch-label">Likes:</td><td>{content['like_count']}</td></tr>
                    <tr><td class="patch-label">Downloads:</td><td>{content['download_count']}</td></tr>
                    <tr><td class="patch-label">Views:</td><td>{content['view_count']}</td></tr>
                    <tr><td class="patch-label">License:</td><td>{legal}</td></tr>
                    <tr><td class="patch-label">Preview:</td><td>{content['preview_url']}</td></tr>
                </table>
                <div class="patch-notes"><span class="patch-label">Patch Notes:</span><br>{content['content']}</div>
            </div>
            </body>
            </html>
            """
            curr_browser.setHtml(html)

            # curr_browser.setHtml(
            #     """<html>
            #     <h3>{}</h3>
            #     <br/><u> Author:</u> {}
            #     <br/><u> Likes:</u> {}
            #     <br/><u> Downloads:</u> {}
            #     <br/><u> Views:</u> {}
            #     <br/><u> License:</u> {}
            #     <br/><u> Preview:</u> {}
            #     <br/><br/><u> Patch Notes:</u><br/> {}
            # </html>""".format(
            #         content["self"],
            #         content["author"]["name"],
            #         str(content["like_count"]),
            #         str(content["download_count"]),
            #         str(content["view_count"]),
            #         legal,
            #         content["preview_url"],
            #         content["content"],
            #     )
            # )

    def display_patch_versions(self, context):
        """Displays the contents of a patch that has multiple versions.
        Currently triggered via a button press.

        context: True for the Local Storage View tab, False for the
                 Folders tab.
        """
        if context:
            # Clean up the tab.
            self.local.set_prev_search(self.ui.searchbar_local.text())
            self.ui.text_browser_local.setText("")
            self.ui.page_label.setText("")
            self.ui.searchbar_local.setText("")
            self.ui.update_patch_notes.setEnabled(False)
            self.ui.upload_patch.setEnabled(False)
            self.ui.split_version.setEnabled(True)
            self.ui.back_btn_local.setEnabled(True)
            self.ui.new_patch_btn.setEnabled(False)
            self.ui.back_btn.setEnabled(False)
            self.ui.btn_prev_page.setEnabled(False)
            self.ui.btn_next_page.setEnabled(False)
            self.local.viz_disable()
            # Prepare the table.
            self.local.get_version_patches(True, self.sender().objectName())
        else:
            # Clean up the tab.
            self.local.set_prev_search(self.ui.searchbar_bank.text())
            self.ui.text_browser_bank.setText("")
            self.ui.searchbar_bank.setText("")
            self.ui.split_version.setEnabled(False)
            self.ui.back_btn_bank.setEnabled(True)
            # Prepare the table.
            self.local.get_version_patches(False, self.sender().objectName())

    def search(self):
        """Initiates a data search for the metadata that is retrieved
        via the PS API or that is stored locally. The search will then
        set the table to display the returned query matches.
        Currently triggered via a button press.
        """

        # Case 1: PS tab
        if self.ui.tabs.currentWidget() is self.ui.tab_ps and self.ui.searchbar_PS.text() != "":
            self.search_data_PS = util.search_patches(
                self.ps.get_data_ps(), self.ui.searchbar_PS.text()
            )
            self.set_data(True)
        # Case 2: Local tab
        elif self.ui.tabs.currentWidget() is self.ui.tab_ls and self.ui.searchbar_local.text() != "":
            # Case 2.1: No version
            # TODO: combine search results by adding the local + versions
            if not self.ui.back_btn_local.isEnabled():
                self.search_data_local = util.search_patches(
                    self.local.get_data_local(), self.ui.searchbar_local.text()
                )
                self.set_data(True)
            # Case 2.2: Version
            else:
                self.search_data_local_version = util.search_patches(
                    self.local.get_data_local_version(), self.ui.searchbar_local.text()
                )
                self.set_data(True, True)
        # Case 3: Bank tab
        elif self.ui.tabs.currentWidget() is self.ui.tab_bank and self.ui.searchbar_bank.text() != "":
            # Case 3.1: No version
            if not self.ui.back_btn_bank.isEnabled():
                self.search_data_bank = util.search_patches(
                    self.local.get_data_bank(), self.ui.searchbar_bank.text()
                )
                self.set_data(True)
            # Case 3.2: Version
            else:
                self.search_data_bank_version = util.search_patches(
                    self.local.get_data_bank_version(), self.ui.searchbar_bank.text()
                )
                self.set_data(True, True)

    def sort_and_set(self):
        """Sorts and sets the metadata in a table depending on the
        option selection via the menu.
        Currently triggered via a menu action.
        """

        # Determine how to sort the data.
        try:
            curr_sort = {
                "refresh_pch_btn": (6, True),
                "tabs": (6, True),
                "actionSort_by_title_A_Z": (1, False),
                "actionSort_by_title_Z_A": (1, True),
                "actionSort_by_date_new_old": (6, True),
                "actionSort_by_date_old_new": (6, False),
                "actionSort_by_likes_high_low": (3, True),
                "actionSort_by_likes_low_high": (3, False),
                "actionSort_by_views_high_low": (5, True),
                "actionSort_by_views_low_high": (5, False),
                "actionSort_by_downloads_high_low": (4, True),
                "actionSort_by_downloads_low_high": (4, False),
                "actionSort_by_author_A_Z": (2, False),
                "actionSort_by_author_Z_A": (2, True),
                "actionSort_by_rating_high_low": (8, True),
                "actionSort_by_rating_low_high": (8, False),
                "actionSort_by_category_high_low": (9, False),
                "actionSort_by_category_low_high": (9, True),
                "actionSort_by_tag_high_low": (10, False),
                "actionSort_by_tag_low_high": (10, True),
            }[self.sender().objectName()]
            self.prev_sort = curr_sort
        except KeyError:
            curr_sort = self.prev_sort
        except AttributeError:
            if self.prev_sort is None:
                curr_sort = (6, True)
                self.prev_sort = curr_sort
            else:
                curr_sort = self.prev_sort

        current_tab = self.ui.tabs.currentWidget()

        # Determine the context in which to perform the sort.
        # Case 1: A user forces a reload of the PS patch list.
        if (
            self.sender() is not None
            and self.sender().objectName() == "refresh_pch_btn"
        ):
            util.sort_metadata(curr_sort[0], self.ps.get_data_ps(), curr_sort[1])
            self.set_data(self.ui.searchbar_PS.text() != "")
        # Case 2: Sorting on the PatchStorage tab.
        # ->Case 2.1: Sorting on the PS tab with the search bar empty.
        elif current_tab is self.ui.tab_ps and self.ui.searchbar_PS.text() == "":
            util.sort_metadata(curr_sort[0], self.ps.get_data_ps(), curr_sort[1])
            self.set_data()
        # ->Case 2.2: Sorting on the PS tab with the search bar containing
        #             text.
        elif current_tab is self.ui.tab_ps and self.ui.searchbar_PS.text() != "":
            if self.search_data_PS is None:
                self.search_data_PS = self.ps.get_data_ps()
            util.sort_metadata(curr_sort[0], self.search_data_PS, curr_sort[1])
            self.set_data(True)
        # Case 3: Sorting on the Local Storage View tab.
        # ->Case 3.1: Sorting on the Local tab, no version, and an empty
        #             search bar
        elif (
            current_tab is self.ui.tab_ls
            and self.ui.searchbar_local.text() == ""
            and not self.ui.back_btn_local.isEnabled()
        ):
            util.sort_metadata(curr_sort[0], self.local.get_data_local(), curr_sort[1])
            self.set_data()
        # ->Case 3.2: Local tab, no version, text in the search bar.
        elif (
            current_tab is self.ui.tab_ls
            and self.ui.searchbar_local.text() != ""
            and not self.ui.back_btn_local.isEnabled()
        ):
            if self.search_data_local is None:
                self.search_data_local = self.local.get_data_local()
            util.sort_metadata(curr_sort[0], self.search_data_local, curr_sort[1])
            self.set_data(True)
        # ->Case 3.3: Local tab, it is a version, no text in the search bar.
        elif (
            current_tab is self.ui.tab_ls
            and self.ui.searchbar_local.text() == ""
            and self.ui.back_btn_local.isEnabled()
        ):
            util.sort_metadata(7, self.local.get_data_local_version(), True)
            self.set_data(version=True)
        # ->Case 3.4: Local tab, it is a version, and text is in the search
        #             bar.
        elif (
            current_tab is self.ui.tab_ls
            and self.ui.searchbar_local.text() != ""
            and self.ui.back_btn_local.isEnabled()
        ):
            if self.search_data_local_version is None:
                self.search_data_local_version = self.local.get_data_local_version()
            util.sort_metadata(7, self.search_data_local_version, True)
            self.set_data(True, True)
        # Case 4: Sorting on the Folders tab.
        # ->Case 4.1: Sorting on the Folders tab, no version, and an empty search
        #             bar.
        elif (
            current_tab is self.ui.tab_bank
            and self.ui.searchbar_bank.text() == ""
            and not self.ui.back_btn_bank.isEnabled()
        ):
            util.sort_metadata(curr_sort[0], self.local.get_data_bank(), curr_sort[1])
            self.set_data()
        # ->Case 4.2: Bank tab, no version, text in the search bar.
        elif (
            current_tab is self.ui.tab_bank
            and self.ui.searchbar_bank.text() != ""
            and not self.ui.back_btn_bank.isEnabled()
        ):
            if self.search_data_bank is None:
                self.search_data_bank = self.local.get_data_bank()
            util.sort_metadata(curr_sort[0], self.search_data_bank, curr_sort[1])
            self.set_data(True)
        # ->Case 4.3: Bank tab, it is a version, no text in the search bar.
        elif (
            current_tab is self.ui.tab_bank
            and self.ui.searchbar_bank.text() == ""
            and self.ui.back_btn_bank.isEnabled()
        ):
            util.sort_metadata(7, self.local.get_data_bank_version(), True)
            self.set_data(version=True)
        # ->Case 4.4: Bank tab, it is a version, and text is in the search bar.
        elif (
            current_tab is self.ui.tab_bank
            and self.ui.searchbar_bank.text() != ""
            and self.ui.back_btn_bank.isEnabled()
        ):
            if self.search_data_bank_version is None:
                self.search_data_bank_version = self.local.get_data_bank_version()
            util.sort_metadata(7, self.search_data_bank_version, True)
            self.set_data(True, True)

    def import_patch(self):
        """Attempts to import a patch into the librarian.
        Currently triggered via a menu action.
        """

        pch = QFileDialog.getOpenFileName(
            self, "Select a file", expanduser("~"),
            filter="PatchFiles (*.bin *.zip)",
            options=QFileDialog.DontUseNativeDialog
        )[0]
        # Didn't make a selection.
        if pch == "":
            return
        try:
            proceed, ps_metadata_id = self._select_ps_metadata_link(pch)
            if not proceed:
                self.ui.statusbar.showMessage("Import cancelled.", timeout=5000)
                return

            save.import_to_backend(
                pch, ps_metadata_id=ps_metadata_id, disable_auto_ps_link=True
            )
            self.ui.statusbar.showMessage("Import complete.", timeout=5000)
            # self.msg.setWindowTitle("Import Complete")
            # self.msg.setText("The patch has been successfully imported.")
            # self.msg.exec_()
            # Reload the tables if we are currently displaying them.
            self.tab_switch()
            # if (
            #     self.ui.tabs.currentWidget() is self.ui.tab_ls
            #     and not self.ui.back_btn_local.isEnabled()
            # ) or (
            #     self.ui.tabs.currentWidget() is self.ui.tab_bank
            #     and not self.ui.back_btn_bank.isEnabled()
            # ):
            #     self.local.get_local_patches()
        # Let the user know of any errors that occurred.
        except errors.BadPathError:
            self.ui.statusbar.showMessage("Import failed.", timeout=5000)
            self.msg.setWindowTitle("No Patch Found")
            self.msg.setText("Incorrect file selected, importing failed.")
            self.msg.exec_()
        except errors.SavingError as e:
            e = str(e).split("(")[1].split(")")[0].split(",")[0].replace("'", "")
            # Prepare a message box.
            self.ui.statusbar.showMessage("Import not applicable.", timeout=5000)
            self.msg.setWindowTitle("Patch Already In Library")
            self.msg.setIcon(QMessageBox.Information)
            self.msg.setText(
                "That patch exists within your locally "
                "saved patches as {}. \nNo importing has occurred.".format(e)
            )
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()

    def _select_ps_metadata_link(self, path, context_label=None):
        """Allow a user to choose which PatchStorage metadata to link.

        path: The patch path being imported.
        context_label: Optional. Extra context for the chooser prompt,
                       e.g. "Patch 2/10".

        return: Tuple of (proceed, selected_patchstorage_id).
                selected_patchstorage_id is None when no link is chosen.
        """

        candidates = self._get_ps_metadata_candidates(path)
        if len(candidates) == 0:
            return True, None

        options = ["Do not link PatchStorage metadata"]
        label_to_id = {}
        for pch in candidates:
            label = "{} ({})".format(
                pch.get("title", ""),
                pch.get("author", {}).get("name", ""),
            )
            options.append(label)
            label_to_id[label] = pch.get("id")

        import_name = os.path.basename(path) if path else ""
        import_name = import_name.split(".")[0].split("_zoia")[1].replace("_", " ").strip().title()
        prompt = "Choose PatchStorage metadata to link to this imported patch: {}".format(
            import_name
        )
        if context_label:
            prompt = "{}\n{}".format(context_label, prompt)

        selection, ok = QInputDialog.getItem(
            self,
            "Link to PatchStorage Metadata",
            prompt,
            options,
            0,
            False,
        )
        if not ok:
            return False, None
        if selection == options[0]:
            return True, None

        ps_id = label_to_id.get(selection)
        try:
            ps_id = int(ps_id)
        except (ValueError, TypeError):
            ps_id = None
        return True, ps_id

    def _get_ps_metadata_candidates(self, path):
        """Build candidate PatchStorage metadata matches for an import path."""

        if not path:
            return []

        import_title = self._normalize_match_title(path, from_path=True)
        if import_title == "":
            return []
        import_tokens = self._tokenize_match_title(import_title)

        data_path = os.path.join(self.path, "data.json")
        if not os.path.exists(data_path):
            return []

        with open(data_path, "r") as f:
            data = json.loads(f.read())

        ranked = []
        for pch in data:
            candidate_title = self._normalize_match_title(pch.get("title", ""))
            if candidate_title == "":
                continue

            score = self._score_match(import_title, import_tokens, candidate_title)
            # Keep only plausible candidates.
            if score >= 0.42:
                ranked.append((score, pch))

        ranked.sort(
            key=lambda item: (
                item[0],
                item[1].get("download_count", 0),
                item[1].get("like_count", 0),
            ),
            reverse=True,
        )
        return [pch for _, pch in ranked[:20]]

    @staticmethod
    def _normalize_match_title(text, from_path=False):
        """Normalize a patch title or filename for fuzzy matching."""

        if not text:
            return ""

        title = os.path.basename(text) if from_path else str(text)
        title = os.path.splitext(title)[0]
        title = title.lower().strip()

        # Common local filename prefixes used for slot/index ordering.
        title = re.sub(r"^\d{1,3}(?:[\s._-]+|$)", "", title)
        # Remove frequent import/vendor prefixes.
        title = re.sub(r"^(?:_?zoia_|zoia[\s._-]+|empress[\s._-]+)", "", title)
        # Normalize separators/punctuation.
        title = re.sub(r"[_\-./]+", " ", title)
        title = re.sub(r"[^a-z0-9\s]+", " ", title)
        title = re.sub(r"\s+", " ", title).strip()
        # Remove trailing version/index suffixes that commonly appear in file exports.
        # Examples: "loom 1 1", "loom v2", "loom rev 3", "loom version 10".
        title = re.sub(
            r"(?:\s+(?:v|ver|rev|version)?\s*\d+)+$",
            "",
            title,
        ).strip()
        return title

    @staticmethod
    def _tokenize_match_title(title):
        stop_words = {"zoia", "patch", "empress", "the", "a", "an", "for", "and"}
        tokens = []
        for tok in title.split(" "):
            if not tok or tok in stop_words:
                continue
            # Numeric tokens are usually slot/revision noise from filenames.
            if tok.isdigit():
                continue
            tokens.append(tok)
        return tokens

    def _score_match(self, import_title, import_tokens, candidate_title):
        """Return a 0..1 score for import title vs PatchStorage title."""

        candidate_tokens = self._tokenize_match_title(candidate_title)
        if not candidate_tokens:
            return 0.0

        ratio = SequenceMatcher(None, import_title, candidate_title).ratio()

        import_set = set(import_tokens)
        candidate_set = set(candidate_tokens)
        inter = len(import_set.intersection(candidate_set))
        coverage = inter / max(len(import_set), 1)
        jaccard = inter / max(len(import_set.union(candidate_set)), 1)

        contains = 0.0
        if len(import_title) >= 4 and (
            import_title in candidate_title or candidate_title in import_title
        ):
            contains = 1.0

        # Weight sequence similarity highest, then token coverage.
        return (0.55 * ratio) + (0.25 * coverage) + (0.12 * jaccard) + (0.08 * contains)

    def check_for_updates(self):
        """Checks Github to see if there has been an app update."""

        try:
            url = 'https://github.com/meanmedianmoge/zoia_lib/releases/latest'
            r = requests.get(url, timeout=5)
            r.raise_for_status()
            latest = r.url.split('/')[-1]
            update_available = float(self._version) < float(latest)
        except (requests.RequestException, ValueError) as e:
            self.ui.statusbar.showMessage("Github connection failed.", timeout=5000)
            self.msg.setWindowTitle("Github Error")
            self.msg.setIcon(QMessageBox.Information)
            self.msg.setText(
                "Failed to retrieve the repo metadata from Github."
            )
            self.msg.setDetailedText(str(e))
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()
            self.msg.setDetailedText("")
            return

        curr_os = platform.system().lower()
        choices = {"windows": "Windows", "darwin": "Mac", "linux": "Linux"}

        if update_available:
            self.msg.setWindowTitle("App Update")
            self.msg.setIcon(QMessageBox.Information)
            self.msg.setText(
                "A new version of the app is available. "
                "Would you like to download it?"
            )
            self.msg.setStandardButtons(
                QMessageBox.Yes | QMessageBox.No
            )
            value = self.msg.exec_()
            if value == QMessageBox.Yes:
                if choices.get(curr_os) == 'Mac':
                    filename = "ZOIALibrarian-{}-{}-{}.zip".format('{}', choices.get(curr_os), float(latest))
                    if platform.machine() == 'arm64':
                        filename = filename.format('ARM')
                    else:
                        filename = filename.format('Intel')
                else:
                    filename = "ZOIALibrarian-{}-{}.zip".format(choices.get(curr_os), float(latest))
                r = requests.get(url + "/download/{}".format(filename))

                path = os.path.join(os.path.expanduser('~'), 'Downloads', filename)
                with open(path, "wb") as f:
                    f.write(r.content)
        else:
            self.ui.statusbar.showMessage("You are already using the latest version!", timeout=5000)

    def directory_select(self):
        """Allows the user to select a directory via their OS specific
        file explorer.

        return: The path of the directory chosen, as a string.
                Will be None if no directory is chosen.
        """

        # Let the user specify a directory.
        input_dir = QFileDialog.getExistingDirectory(
            None, "Select a directory", expanduser("~"),
            options=QFileDialog.DontUseNativeDialog
        )
        if input_dir == "":
            return None
        elif not os.path.isdir(input_dir):
            self.msg.setWindowTitle("Invalid Selection")
            self.msg.setIcon(QMessageBox.Information)
            self.msg.setText("Please select a directory.")
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()
        return input_dir

    def _mass_import_thread(self):
        """Initializes a Worker thread to manage the importing of
        patches as individual patches into the backend.
        Currently triggered via a menu action.
        """

        input_dir = self.worker_mass.input_dir
        if not input_dir:
            return

        import_paths = self._get_importable_bin_paths(input_dir)
        proceed, links = self._select_ps_metadata_links_bulk(import_paths)
        if not proceed:
            self.ui.statusbar.showMessage("Import cancelled.", timeout=5000)
            return

        self.worker_mass.ps_metadata_links = links
        self.worker_mass.start()

    def _mass_import_thread_sd(self):
        """Initializes a Worker thread to manage the importing of
        patches as individual patches into the backend.
        Currently triggered via a button press.
        """

        input_dir = self.sd.get_sd_path()
        if not input_dir:
            return

        import_paths = self._get_importable_bin_paths(input_dir)
        proceed, links = self._select_ps_metadata_links_bulk(import_paths)
        if not proceed:
            self.ui.statusbar.showMessage("Import cancelled.", timeout=5000)
            return

        self.worker_mass_sd.ps_metadata_links = links
        self.worker_mass_sd.start()

    def _mass_import_done(self, imp_cnt, fail_cnt, fails):
        """Notifies the user once the mass import has completed.
        Will also notify the user with the number of patches that were
        successfully imported and the number of patches that were not
        imported.

        imp_cnt: The number of patches that were imported, as an int.
        fail_cnt: The number of patches that failed to import, as an
                  int.
        fails: The list of patches which failed to import.
        """

        # Prepare a popup for the user.
        self.msg.setWindowTitle("Import Complete")
        self.msg.setIcon(QMessageBox.Information)
        if imp_cnt > 0:
            self.ui.statusbar.showMessage("Import complete.", timeout=5000)
            self.msg.setText("Successfully imported {} patches.".format(imp_cnt))
        else:
            self.ui.statusbar.showMessage("Import failed.", timeout=5000)
            self.msg.setText("Did not import any patches.")
        if fail_cnt > 0:
            self.ui.statusbar.showMessage("Import partially complete.", timeout=5000)
            word = "was" if fail_cnt == 1 else "were"
            self.msg.setInformativeText(
                "{} {} already saved in the library and {} not imported.".format(
                    fail_cnt, word, word
                )
            )
            temp = "List of patches that failed to import: \n"
            for x in fails:
                temp += x + "\n"
            self.msg.setDetailedText(temp.strip("\n"))
        self.msg.setStandardButtons(QMessageBox.Ok)
        self.msg.exec_()
        self.msg.setInformativeText("")
        self.msg.setDetailedText("")
        self.tab_switch()
        # if (
        #     self.ui.tabs.currentWidget() is self.ui.tab_ls and not self.ui.back_btn_local.isEnabled()
        # ) or (
        #     self.ui.tabs.currentWidget() is self.ui.tab_bank and not self.ui.back_btn_bank.isEnabled()
        # ):
        #     # Reload the table to show the new patches.
        #     self.local.get_local_patches()

    def _version_import_thread(self):
        """Initializes a Worker thread to manage the importing of
        patches as a version directory into the backend.
        Currently triggered via a menu action.
        """

        self.last_folder_json = None
        self.worker_version.start()

    def _version_import_thread_sd(self):
        """Initializes a Worker thread to manage the importing of
        patches as a version directory into the backend.
        Currently triggered via a button press.
        """

        self.last_folder_json = None
        self.worker_version_sd.start()

    def _version_import_done(self, count, fail_cnt, fails):
        """Notifies the user once the version import has completed.
        Will also notify the user with the number of patches that failed
        to be imported if they already existed within the Librarian.
        Should be expanded to list which patches failed to import.

        count: The number of patches attempted to be imported, as an int.
        fail_cnt: The number of patches that failed to import, as an int.
        fails: The list of patches which failed to import.
        """

        # Prepare a popup for the user.
        if fail_cnt == 0:
            self.ui.statusbar.showMessage("Import complete.", timeout=5000)
            self.msg.setWindowTitle("Success")
            self.msg.setText("Successfully created a Version History.")
            self.msg.setIcon(QMessageBox.Information)
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()
        elif count > fail_cnt >= 1:
            self.ui.statusbar.showMessage("Import partially complete.", timeout=5000)
            self.msg.setWindowTitle("Warning")
            word = "was" if fail_cnt == 1 else "were"
            self.msg.setText(
                "Certain patches in the specified Version "
                "History already existed in the Librarian. "
                "Please delete them before attempting to "
                "import a version history if you would like "
                "them to appear."
            )
            self.msg.setInformativeText(
                "Successfully created a partial Version History. "
                "{} {} already saved in the library and {} not imported.".format(
                    fail_cnt, word, word
                )
            )
            temp = "List of patches that failed to import: \n"
            for x in fails:
                temp += x + "\n"
            self.msg.setDetailedText(temp.strip("\n"))
            self.msg.setIcon(QMessageBox.Warning)
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()
            self.msg.setInformativeText("")
            self.msg.setDetailedText("")
        else:
            self.ui.statusbar.showMessage("Import failed.", timeout=5000)
            self.msg.setWindowTitle("Warning")
            word = "was" if fail_cnt == 1 else "were"
            self.msg.setText(
                "All patches in the specified Version "
                "History already existed in the Librarian. "
                "Please delete them before attempting to "
                "import a version history if you would like "
                "them to appear."
            )
            self.msg.setInformativeText(
                "Did not create a Version History. "
                "{} {} already saved in the library and {} not imported.".format(
                    fail_cnt, word, word
                )
            )
            temp = "List of patches that failed to import: \n"
            for x in fails:
                temp += x + "\n"
            self.msg.setDetailedText(temp.strip("\n"))
            self.msg.setIcon(QMessageBox.Warning)
            self.msg.setStandardButtons(QMessageBox.Ok)
            self.msg.exec_()
            self.msg.setInformativeText("")
            self.msg.setDetailedText("")
        if self.last_folder_json:
            self.ui.statusbar.showMessage(
                "Folder saved as {}.".format(self.last_folder_json), timeout=5000
            )
            self.last_folder_json = None
        self.tab_switch()
        # if (
        #     self.ui.tabs.currentWidget() is self.ui.tab_ls and not self.ui.back_btn_local.isEnabled()
        # ) or (
        #     self.ui.tabs.currentWidget() is self.ui.tab_bank and not self.ui.back_btn_bank.isEnabled()
        # ):
        #     # Reload the table to show the new patches.
        #     self.local.get_local_patches()

    # def expand_patch_thread(self):
    #     """Initializes a Worker thread to load the expanded display
    #     of a given binary patch.
    #     """
    #
    #     # Disable the necessary buttons and start the thread.
    #     self.ui.btn_show_routing.setEnabled(False)
    #     self.ui.check_for_updates_btn.setEnabled(False)
    #     self.ui.refresh_pch_btn.setEnabled(False)
    #     self.ui.btn_dwn_all.setEnabled(False)
    #     self.ui.statusbar.showMessage("Generating the expanded view...")
    #     self.worker_expander.start()
    #
    # def expand_patch_done(self, msg):
    #     """"""
    #
    #     # Re-enable the buttons now that the thread is done.
    #     self.ui.btn_show_routing.setEnabled(True)
    #     self.ui.check_for_updates_btn.setEnabled(True)
    #     self.ui.refresh_pch_btn.setEnabled(True)
    #     self.ui.btn_dwn_all.setEnabled(True)

    def eventFilter(self, o, e):
        """Deals with events that originate from various widgets
        present in the GUI.

        o: The source object that triggered the event.
        e: The event that was triggered.
        """

        # SD card tab swap/move
        if o.objectName() == "table_sd_left" or o.objectName() == "table_sd_right":
            self.sd.events(o, e)
        # Bank tab swap/move
        elif (
            o.objectName() == "table_bank_local"
            or o.objectName() == "table_bank_left"
            or o.objectName() == "table_bank_right"
        ):
            self.bank.events(o, e)
        # Searching via searchbar
        elif (
            o.objectName() == "searchbar_PS"
            or o.objectName() == "searchbar_local"
            or o.objectName() == "searchbar_bank"
        ):
            if e.type() == QEvent.KeyRelease:
                if (
                    self.ui.searchbar_local.text() == ""
                    and self.ui.tabs.currentWidget() is self.ui.tab_ls
                    and not self.ui.back_btn_local.isEnabled()
                ):
                    self.local.get_local_patches()
                elif (
                    self.ui.searchbar_PS.text() == ""
                    and self.ui.tabs.currentWidget() is self.ui.tab_ps
                ):
                    self.sort_and_set()
                elif (
                    self.ui.searchbar_local.text() == ""
                    and self.ui.tabs.currentWidget() is self.ui.tab_ls
                    and self.ui.back_btn_local.isEnabled()
                ):
                    self.local.get_version_patches(True)
                elif (
                    self.ui.searchbar_bank.text() == ""
                    and self.ui.tabs.currentWidget() is self.ui.tab_bank
                    and not self.ui.back_btn_bank.isEnabled()
                ):
                    self.local.get_local_patches()
                elif (
                    self.ui.searchbar_bank.text() == ""
                    and self.ui.tabs.currentWidget() is self.ui.tab_bank
                    and self.ui.back_btn_bank.isEnabled()
                ):
                    self.local.get_version_patches(False)
                return True
        # Update tags/categories on Local tab.
        elif o.objectName() == "table_local":
            self.local.events(e)
        return False

    def import_multiple_menu(self):
        input_dir = self.directory_select()

        if not input_dir:
            return

        self.worker_mass.input_dir = input_dir
        self._mass_import_thread()

    def import_version_menu(self):
        input_dir = self.directory_select()
        if not input_dir:
            return

        self.worker_version.input_dir = input_dir
        self.worker_version.start()

    @staticmethod
    def _get_importable_bin_paths(input_dir):
        """Return absolute paths for direct .bin files in a directory."""

        if not input_dir or not os.path.isdir(input_dir):
            return []

        paths = []
        for pch in os.listdir(input_dir):
            full_path = os.path.join(input_dir, pch)
            if os.path.isfile(full_path) and pch.lower().endswith(".bin"):
                paths.append(os.path.abspath(full_path))
        return sorted(paths)

    def _select_ps_metadata_links_bulk(self, import_paths):
        """Collect PatchStorage metadata choices for a list of import paths.

        return: Tuple of (proceed, mapping), where mapping is
                {abs_import_path: selected_patchstorage_id_or_None}.
        """

        mapping = {}
        total = len(import_paths)
        for i, path in enumerate(import_paths, start=1):
            proceed, ps_metadata_id = self._select_ps_metadata_link(
                path, context_label="Patch {} of {}".format(i, total)
            )
            if not proceed:
                return False, {}
            mapping[os.path.abspath(path)] = ps_metadata_id
        return True, mapping

    def _open_midi_test(self):
        patch = self.local.get_viz() if self.ui.tabs.currentWidget() is self.ui.tab_ls else None
        self.show_midi_test(patch)

    def show_midi_test(self, patch):
        self._show_live_editor()
        self.live_editor.show_midi_test(patch)

    def read_patch_from_zoia(self, editor=None):
        if not self.live_editor.has_patch_connection:
            self._show_live_editor()
        self.live_editor.read_from_zoia(origin=editor)

    def send_patch_to_zoia(self, name, image, editor=None):
        backup_directory = Path(self.path) / "Editor" / "MIDI Backups"
        if not self.live_editor.has_patch_connection:
            self._show_live_editor()
        self.live_editor.send_to_zoia(PatchUpload(name, image, backup_directory), origin=editor)

    def _show_live_editor(self):
        self.ui.tabs.setCurrentWidget(self.live_editor)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        """Override the default close operation so certain application
        settings can be saved.
        """

        if self.live_editor.installing_packages:
            event.ignore()
            QMessageBox.information(self, "Installing ZoiB packages",
                                    "Keep ZOIA connected and wait for the transfer to finish before quitting.")
            return
        self.live_editor.shutdown()
        if not self._library_imported:
            self.util.save_pref(
                self.width(), self.height(), self.sd.get_sd_root(), self.sd.get_export_path(), self.path
            )

    def _try_quit(self):
        """Forces the application to close.
        Currently triggered via a menu action.
        """

        self.close()


class ImportMassWorker(QThread):
    """The ImportMassWorker class runs as a separate thread in the
    application to prevent application snag. This thread will attempt
    to import specified binary files into the backend as individual
    patches.
    """

    # UI communication
    signal = QtCore.Signal(int, int, list)

    def __init__(self, window):
        """Initializes the thread."""

        QThread.__init__(self)
        self.window = window
        self.input_dir = None
        self.ps_metadata_links = {}

    def run(self):
        """Attempts to mass import any patches found within a target
        directory. Unlike import_patch, failing to import a patch will
        not create a message box. A message box will be displayed at the
        end indicating how many patches were and were not imported.
        Currently triggered via a button press or a menu action.
        """

        imp_cnt = 0
        fail_cnt = 0
        fails = []

        input_dir = self.input_dir

        for pch in os.listdir(input_dir):
            if pch.lower().endswith(".bin"):
                # Try to save the binary.
                try:
                    import_path = os.path.abspath(os.path.join(input_dir, pch))
                    save.import_to_backend(
                        import_path,
                        ps_metadata_id=self.ps_metadata_links.get(import_path),
                        disable_auto_ps_link=True,
                    )
                    imp_cnt += 1
                except errors.SavingError as e:
                    fail_cnt += 1
                    e = (
                        str(e)
                        .split("(")[1]
                        .split(")")[0]
                        .split(",")[0]
                        .replace("'", "")
                    )
                    fails.append(e)

        self.signal.emit(imp_cnt, fail_cnt, fails)


class ImportVersionWorker(QThread):
    """The ImportVersionWorker class runs as a separate thread in the
    application to prevent application snag. This thread will attempt
    to import specified binary files into the backend as a version
    history.
    """

    # UI communication
    signal = QtCore.Signal(int, int, list)

    def __init__(self, window):
        """Initializes the thread."""

        QThread.__init__(self)
        self.window = window
        self.input_dir = None

    def run(self):
        """Attempts to import a directory of patches as a version
        history within the application. Should any non-bin files be
        encountered, they will simply be ignored.
        Currently triggered via a button press or a menu action.
        """

        input_dir = self.input_dir
        count, fail_cnt, fails = save.import_to_backend(input_dir, True)
        self.signal.emit(count, fail_cnt, fails)


class ImportMassSDWorker(QThread):
    """The ImportMassSDWorker class runs as a separate thread in the
    application to prevent application snag. This thread will attempt
    to import specified binary files into the backend as individual
    patches that reside on an SD card.
    """

    # UI communication
    signal = QtCore.Signal(int, int, list)

    def __init__(self, window):
        """Initializes the thread."""

        QThread.__init__(self)
        self.window = window
        self.ps_metadata_links = {}

    def run(self):
        """Attempts to mass import any patches found within a target
        directory. Unlike import_patch, failing to import a patch will
        not create a message box. A message box will be displayed at the
        end indicating how many patches were and were not imported.
        Currently triggered via a button press or a menu action.
        """

        imp_cnt = 0
        fail_cnt = 0
        fails = []

        input_dir = self.window.sd.get_sd_path()

        for pch in os.listdir(input_dir):
            if pch.lower().endswith(".bin"):
                # Try to save the binary.
                try:
                    import_path = os.path.abspath(os.path.join(input_dir, pch))
                    save.import_to_backend(
                        import_path,
                        ps_metadata_id=self.ps_metadata_links.get(import_path),
                        disable_auto_ps_link=True,
                    )
                    imp_cnt += 1
                except errors.SavingError as e:
                    fail_cnt += 1
                    e = (
                        str(e)
                        .split("(")[1]
                        .split(")")[0]
                        .split(",")[0]
                        .replace("'", "")
                    )
                    fails.append(e)

        self.signal.emit(imp_cnt, fail_cnt, fails)


class ImportVersionSDWorker(QThread):
    """The ImportVersionSDWorker class runs as a separate thread in the
    application to prevent application snag. This thread will attempt
    to import specified binary files into the backend as a version
    history that are located on an SD card.
    """

    # UI communication
    signal = QtCore.Signal(int, int, list)

    def __init__(self, window):
        """Initializes the thread."""

        QThread.__init__(self)
        self.window = window

    def run(self):
        """Attempts to import a directory of patches as a version
        history within the application. Should any non-bin files be
        encountered, they will simply be ignored.
        Currently triggered via a button press or a menu action.
        """

        input_dir = self.window.sd.get_sd_path()
        count, fail_cnt, fails = save.import_to_backend(input_dir, True)
        self.window.last_folder_json = self._save_version_folder_json(input_dir)
        self.signal.emit(count, fail_cnt, fails)

    @staticmethod
    def _save_version_folder_json(input_dir):
        """Saves a Folder json for a newly imported version history."""

        back_path = save.get_backend_path()
        if back_path is None or input_dir is None:
            return None

        patch_id = save._generate_patch_id(input_dir)
        patch_dir = os.path.join(back_path, str(patch_id))
        if not os.path.isdir(patch_dir):
            return None

        version_ids = []
        for entry in os.listdir(patch_dir):
            if entry.endswith(".json"):
                version_ids.append(entry[:-5])

        if not version_ids:
            return None

        def version_key(item):
            if "_v" in item:
                try:
                    return int(item.split("_v")[-1])
                except ValueError:
                    return 0
            return 0

        version_ids = sorted(set(version_ids), key=version_key, reverse=True)[:64]

        folder_name = os.path.basename(os.path.normpath(input_dir))
        if not folder_name:
            folder_name = str(patch_id)

        folder_dir = os.path.join(back_path, "Folders")
        if not os.path.isdir(folder_dir):
            os.mkdir(folder_dir)

        folder_path = os.path.join(folder_dir, "{}.json".format(folder_name))
        if os.path.exists(folder_path):
            suffix = 1
            while os.path.exists(
                os.path.join(folder_dir, "{}_{}.json".format(folder_name, suffix))
            ):
                suffix += 1
            folder_path = os.path.join(
                folder_dir, "{}_{}.json".format(folder_name, suffix)
            )

        bank_data = [
            {"slot": i, "id": version_id} for i, version_id in enumerate(version_ids)
        ]
        with open(folder_path, "w") as f:
            json.dump(bank_data, f)

        return os.path.basename(folder_path)


# class DisplayExpandedRouting(QThread):
#     """The DisplayExpandedRouting class runs as a separate thread in the
#     application to prevent application snag. This thread will attempt
#     to display the expanded routing for a given binary file on the
#     Local Storage tab.
#     """
#
#     # UI communication
#     signal = QtCore.Signal(str)
#
#     def __init__(self, window):
#         """Initializes the thread."""
#
#         QThread.__init__(self)
#         self.window = window
#
#     def run(self):
#         """Attempts to display the expanded patch for a given binary file.
#         Currently triggered by a button press.
#         """
#
#         curr_viz = self.window.local.get_viz()
#         setup_exp(curr_viz)
#         self.signal.emit()
