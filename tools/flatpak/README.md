# ZOIA Librarian for Linux x86-64 (experimental)

## Build and install

Install Flatpak, `flatpak-builder` and `elfutils` with your distribution’s package manager.
On Ubuntu, `elfutils` provides the `eu-strip` tool used during the build.
Run these commands from the root of this checkout. Local changes to the app,
documentation and vendored ZoiB SDK are included.

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
mkdir -p build
flatpak-builder --user --install-deps-from=flathub --repo=build/flatpak-repo \
  --install --force-clean build/flatpak tools/flatpak/io.github.meanmedianmoge.zoia_lib.yml
flatpak run --user io.github.meanmedianmoge.zoia_lib
```

The first build downloads the Freedesktop 25.08 runtime and SDK and the
Python wheels. If an older build asks for KDE SDK 6.6, check that you’re
using the manifest from this checkout. To rebuild after edits, repeat the
`flatpak-builder` command. It clears the dedicated `build/flatpak` directory.

## Live Editor and MIDI

The build compiles the [included ZoiB host SDK](../../vendor/libzoib/README.md)
and checks the library ABI, module layouts and MIDI import without opening a
port. No pedal, firmware download or separate SDK checkout is needed to build.

Flatpak’s [PulseAudio permission](https://docs.flatpak.org/en/latest/sandbox-permissions.html)
grants access to the ALSA MIDI sequencer as well as audio input and output.
If no MIDI ports appear, check the sequencer from inside the installed app’s sandbox.

```sh
flatpak run --user --command=sh io.github.meanmedianmoge.zoia_lib -c \
  'test -r /dev/snd/seq && test -w /dev/snd/seq && echo "ALSA MIDI available" || echo "ALSA MIDI unavailable"'
```

If unavailable, check that `/dev/snd/seq` exists on the host, that your user
can read and write it, and that Flatpak audio access is enabled for the app.

## Updating dependencies

[python-dependencies.yml](python-dependencies.yml) lists the wheel URLs and
SHA-256 checksums for the direct and transitive dependencies in
[requirements.txt](../../requirements.txt). The NodeGraphQt wheel comes from
[tools/nodegraph](../nodegraph). Update the wheel list when changing requirements
or the SDK’s Python version. The current native RtMidi wheel requires CPython
3.13 on Linux x86-64. The build installs from these local files with PyPI
access disabled.
