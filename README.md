# ZOIA Librarian
Patch manager/librarian for the Empress Effects ZOIA pedal-format modular effects unit.

To learn more about ZOIA and its community, join our [Discord](https://discordapp.com/invite/HG5GesY),
[Subreddit](https://reddit.com/r/zoia), and/or [Facebook group](https://facebook.com/groups/EmpressZOIAUsers).

If you would like to leave a tip, we are accepting donations here
[![Donate](https://img.shields.io/badge/Donate-PayPal-blue.svg)](https://www.paypal.com/cgi-bin/webscr?cmd=_donations&business=UUQ3SW5VMV3X4&currency_code=USD&source=url).
Thank you for your support!

This project depends heavily on the PatchStorage API, developed by Blokas: https://patchstorage.com/docs/api/beta/.

This software is distributed under GNU General Public License 3.0.
Please familiarize yourself with the Terms & Conditions of copyleft licenses like GPL (and others) here:
https://www.gnu.org/licenses/gpl-3.0.en.html.
ZOIA and its patch binary format are a trademark of Empress Effects, Inc. and are used with permission.

This app does not collect or transmit personal data or usage information to its developers. The developers do not receive data from your use of the app.

Neither the developers nor Empress Effects, Inc. are liable for any issues caused or raised by the use or
modification of this application. By installing the application you agree to these terms.

## How to Install
- For general users - Use the pre-bundled build; available on Mac and Windows here:
https://github.com/meanmedianmoge/zoia_lib/releases/latest.

- For Linux x86-64 - [Build the experimental Flatpak](tools/flatpak/README.md) from this checkout, including MIDI and the ZoiB Live Editor library.

- For developers/contributors - Build from source; requires Python 3.11+.
    ```
    # Download source code
    git clone https://github.com/meanmedianmoge/zoia_lib.git
    cd zoia_lib

    # Install dependencies
    sh tools/env.sh

    # Load the application
    python -m zoia_lib.backend.startup
    ```

## Documentation
- Version 1.0 video: https://www.youtube.com/watch?v=JLOUrWtG1Pk
- Version 1.1 video: https://www.youtube.com/watch?v=nP9oRLtXMUE
- Version 1.2 video: https://www.youtube.com/watch?v=zR8XSI_Unlk
- Version 1.3 video: https://www.youtube.com/watch?v=Y4ILhtxdIvs
- Version 1.4 video: https://www.youtube.com/watch?v=ymLvRhC1GmI
- Version 2.0 video: https://www.youtube.com/watch?v=j6mz4DIdEpU
- Version 2.1 video: https://www.youtube.com/watch?v=VkhidyALOXM
- Version 2.2 video: https://www.youtube.com/watch?v=IEwjAuaVA1I
- Version 3.0 video:
- You'll find the following in `documentation`: <br>
    - [User manual](documentation/User%20Manual.pdf)
    - [Changelog](documentation/Changelog.txt)
    - Initial app frameworks and discussions among the dev team

## Features
- Browse PatchStorage uploads and local patches
- Search for specific patches, authors, tags, and more
- Sort the results by author, title, date modified, likes, views, or downloads
- Download & upload patches from/to PatchStorage
- Import patches from local storage or SD card
- Version control and patch merging
- Create and modify patches with the patch editor
- Preview patches with the patch visualizer
- Test ZOIA MIDI connections (starred CCs, tempo, and bypass)
- Read and send the active patch over MIDI with ZoiB
- Install alternate firmware(s) with custom modules and options
- Inspect audio paths, modulation and feedback in the Block diagram
- View and edit patch notes
- Customized category and tag labels for all patches
- Manage your SD card folders quickly
- Drag & drop patches into folders, configured automatically into a ZOIA-readable format
- Organize sample files for patches using the Sampler module
- Help toolbar for app documentation and ZOIA resources
- Dark and light themes

## Patch editor

In **Local Storage**, select a patch and click **Edit** beside the page controls
to open **Block**. **New Patch** opens in **Classic**. Switch tabs to work on the same patch without ending live editing.
The five tabs share the active patch, selection and edit history.
The top bar groups patch read, send, export and MIDI test controls with Undo and Redo.

- **Classic** keeps Available Modules, Patch Modules and Module Details
  side by side. Scroll through options, parameters and connections together. Direct changes to the
  Classic module structure, options or connections start a new routing history.
- **Block** draws each connected module once. Orange arrows trace audio and
  teal arrows trace modulation. Branches rejoin at their destination and
  return arrows show feedback. Hover over a block to trace its connections
  or an arrow to see jack names and gains for all cables it represents.
  Choose **Audio Only** or **Modulation Only** to fit those paths to the window.
  Both filters keep the two ends of each cable visible. Block colors follow
  the module, so an audio effect stays orange under modulation and an
  envelope follower stays teal when you trace its audio input.
  **Show All** restores the full diagram. Scroll to zoom, drag to pan, or choose
  **Fit** to refit the current view.
  Click an arrow to adjust its strength or disconnect it. If it represents several
  cables, choose one from the menu. To create a cable, open **Connections**,
  choose an output and input, set the strength and click **Connect**.
  The lists include unconnected modules. With **Connections** open, click a block
  to pick a jack. Close **Connections** to open modules in Classic again.
- **Rack** opens at 80% zoom and groups modules by page. Drag between compatible jacks to patch
  at the **New connections** gain. Audio cables are orange and CV cables
  are teal. Click a cable to adjust or disconnect it. Drag a title within
  a page to reorder the display or onto another highlighted page to move
  the module in the patch. Rack keeps the pad position if it fits, then
  tries the first available space. Use **Add Module…** on any page to add a
  module there. In Live mode the last empty row creates a new page.
- **Pads** shows a scrollable grid for each page.
  Drag any cell of a module to move it within a page or across pages.
  Use **Add Module…** on any grid. In Live mode, add or drop a module on
  the empty grid at the bottom to create a page. Click an output and a
  destination to connect them. In Async mode, you
  can also rename pages, add a page or remove the last empty page.
- The picker includes Classic’s saved supermodules and applies your
  overrides to individual modules. A supermodule keeps its own settings
  and internal cables. The full group must fit on the selected page.
  Use Async for saved module names, stars or additional saved data.
- Right-click a module title in **Rack** or any occupied cell in **Pads**
  to edit that module’s options or remove it. Removal asks for confirmation.
- Choose **Copy Module** on a Rack title or occupied pad, then **Paste Module**
  on an empty pad or in empty Rack space. The copy keeps options, knob values
  and color without duplicating cables or starred assignments. Live copies use
  device defaults for names and extra saved data. Fixed panel modules stay in place.
- Right-click an empty **Pads** cell to start a module at that exact spot.
  Right-click empty space in a **Rack** row to add at the first free position
  on that page. Both menus include supermodules and saved overrides.
- Hold a module near the top or bottom of **Pads** or **Rack** to scroll.
  The closer you get to the edge, the faster it scrolls. This also works
  when dragging a cable in Rack.
- **Routing** contains **Matrix** and **Tracker**. Matrix separates CV and
  audio. Set the gain before clicking **+** or select a connected cell to
  adjust its gain. Tracker lists cables and lets you choose **From** and
  **To** for a new connection. Unresolved cables are read-only.

Use **Modules → Add Module…** from any tab to search by name or category.
Choose a page and check the first free position. Select a module or one
of its jacks, then open **Modules** to edit options or remove that module.
The menu names the selected module. The options dialog previews pad usage
and lets you apply changes together. Disconnect or unstar a jack before
choosing an option that removes it. Custom options require a matching layout.

When opening a local patch, Librarian checks saved ZoiB function IDs, options,
parameter counts and jack references against bundled layouts. Matching modules
appear by name in the routing views without a MIDI connection. A file cannot
confirm which packages are installed. Use **Read From ZOIA** to verify the
active layout or investigate unresolved connections in Tracker.

In Rack, drag a knob vertically and hold Shift for finer adjustments.
Release to commit a single edit. Press Escape during a drag to cancel.
Right-click a connected jack to follow a cable. Patches with more than 32
connections open with **Selected jacks** to reduce clutter. Choose
**All cables** to see every resolved connection. Drag a module title onto
another module on the same page to rearrange the rack for this session.
This leaves the hardware layout and exported patch unchanged.

Connection gain uses dB, with 0 dB at unity. Lowering gain to −100 dB keeps
the cable connected. The base value is normalized from 0 to 1.

In **Async** mode, use **Review Changes** to inspect or discard local
edits. **Export Patch** saves through the usual library workflow.
**Send to ZOIA** backs up the active slot and asks before replacing the
whole patch. Reopen the active patch after a send to start live editing.

For **Live edits (ZoiB)**, connect both MIDI ports in **Live Editor** and
choose **Open in Editor**. On a fresh read, enable **Live edits (ZoiB)**. Librarian checks the slot and patch
and saves a native backup under `Editor/MIDI Backups` in its data directory.
Start live editing on the patch grid. Release a slider to send one edit. **Read CV**
samples a supported input before the base value is added.

**Live Editor** checks the slot and DSP on connection. With a compatible
PatchMid, **Quick refresh** reads the counters directly every 2.5 seconds
while the tab is visible and MIDI Test is closed. On older versions, including
ZoiB 2.5.0, **Auto-refresh** scans the whole patch and starts off. Use
**Read Slot and DSP** for a single reading. Turn off polling if you hear
clicks. The grid meter and latest audio block can both miss brief spikes.

**ZoiB 2.6.0 uses ZPK v4.** Open **Getting Started** in **Live Editor**
to download the release or select `zoib-v2.6.0.zip` with **Open ZIP…**.
To upgrade from 2.5.1, save edits and switch to a patch without custom
modules. Power off and back up the card. Move older .zpk files out of
`/ZOIB/` and copy the prepared `sdcard/zoib/` contents together, including
`boot.zbx` and all five required packages. Restore optional modules from
matching v4 builds. Keep your patches, assets and settings. The resident
firmware is unchanged. Reboot and click **Check Again**. MIDI package
installation requires the matching loader.

If you downloaded 2.6.0 before Poly Pitch was included, download it again
in **Getting Started**. In **Install Extras…**, select the modules you use.

- **Transport** keeps its three inputs by default. Turn on **outputs** to add
  running, start, stop and reset CV outputs. Sync LFO and Sync Gate follow the
  named Transport without patch cables.
- **Poly Pitch** (experimental) converts audio into up to six pitch CVs with
  optional gates. New instances use **Auto** detection, which selects
  Fundamental for one voice and Phase for two to six voices.

Live editing uses PatchMid. Remove any standalone `patch.zpk` before rebooting.

In **Live Editor**, click **Metrics…** to take a single
[package snapshot](https://github.com/meanmedianmoge/ZoiB/blob/2.6.0/doc/metrics.md).
It shows POWF cache counts, SRAM usage, NAM and IR Room states, and IR Room
peak render cycles when available. Module, page and cell numbers start at
zero. Slot and DSP auto-refresh never requests these readings.

[UNITY](https://github.com/meanmedianmoge/ZoiB/blob/2.6.0/doc/packages/unity.md),
[POWF](https://github.com/meanmedianmoge/ZoiB/blob/2.6.0/doc/packages/powf.md) and
[SRAM](https://github.com/meanmedianmoge/ZoiB/blob/2.6.0/doc/packages/sram.md)
are manual installs from `extras/` in the original ZIP. Read the precautions
before testing. Hover over **Extras** in Live Editor to check active versions.

Use the matching NAM and IR Room packages if you use those effects.
Before updating optional IR Room, compile your WAVs with
`zoib ir compile hall.wav HALL.ZIR` and copy the .ZIR files to `/ZOIB/`
using the original filename stems.

Connecting or disconnecting clears the pedal's undo history. The editor has
its own Undo and Redo for knobs and cables. Adding, removing or configuring
a module live clears both undo histories. New live modules use the pedal's
defaults unless you have saved an override or selected a supermodule.
**Apply to ZOIA** sends the selected options in one edit. Extra
jacks need space at the current position. Edit or remove panel modules offline.

With the 2.6.0 PatchMid service, you can browse the page and patch
lists while editing. Finish any open module option dialog on ZOIA first.
If ZOIA accepts a module change while a menu stays open, Librarian keeps
editing and retries the readback every 2.5 seconds when idle. Return to
the grid to confirm native defaults and re-enable export. If you disconnect
before the refresh, use **Read From ZOIA** to get a complete copy.
Use **Save** on ZOIA to keep live changes. If the
patch changes on the pedal or MIDI fails, check the pedal and read it again
before continuing live. Local edits remain available for export.

## Contributing
We welcome all contributions! If you want to see something added, 
either fork or clone the repo to get started. Some useful tools include:
- Python - https://www.python.org/downloads/
- VS Code - https://code.visualstudio.com/download
- QtDesigner - https://build-system.fman.io/qt-designer-download

## Authors
- Mike Moger - app owner, primary dev
- zevv - zoib base and sdk
- John Breton - primary dev up to Beta 3 release
- djigneo/apparent1 - binary decoding and testing
- Sranderley - binary encoding
- Matthew Allen - initial UI frames and app planning
- Special thanks to Steve Bragg and the entire Empress Effects team for supporting this work!
- Additional thanks to our beta testers, bug reporters, and user story writers
