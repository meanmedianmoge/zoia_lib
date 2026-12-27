# How to Build and Deploy
```
# Download source code
git clone https://github.com/meanmedianmoge/zoia_lib.git
cd zoia_lib

# Install dependencies
sh tools/env.sh [architecture]

# Build the application
sh tools/build.sh <version> [architecture]
```

## Live Editor library

Desktop builds compile the [included ZoiB host SDK](../vendor/libzoib/README.md)
during `python tools/make_distro.py`. PyInstaller collects the native library
as a binary in `lib/` and includes the MIT notice. This also covers the Xcode
build. No firmware or separate ZoiB checkout is required for packaging.

- macOS builds use Xcode command line tools. Set `ZOIA_TARGET_ARCH` to
  `arm64`, `x86_64` or `universal2` to override the Python process architecture.
- Linux builds require a C11 compiler and zlib development files.
- Windows builds use MinGW-w64 GCC with static zlib. For x64, install
  `mingw-w64-ucrt-x86_64-gcc` and `mingw-w64-ucrt-x86_64-zlib` in MSYS2 UCRT64.
  Make sure the matching GCC and Windows Python are on PATH, then use
  `bash tools/windows.sh <version>`. The finished DLL needs no MinGW installation.

To run Live Editor from source, use `python tools/build_libzoib.py` once from
the project root. It builds into `zoia_lib/backend/lib/`. Rebuild after changing
the SDK or target architecture. To test another SDK, pass a ZoiB checkout
or extracted release folder as the positional argument, or set `ZOIB_LIBRARY`
to the full path of a compatible shared library. Frozen apps always load their
own copy. Check the host ABI and MIDI protocols before updating the SDK.
