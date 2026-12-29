set -e
VERSION="${1:?Usage: bash tools/windows.sh VERSION}"
python -m venv venv
source venv/Scripts/activate

python -m pip install -r requirements.txt
python -m pip install pyinstaller pillow

python tools/update_version.py "$VERSION"
python tools/make_distro.py
cd distro

python -m PyInstaller --clean --noconfirm zoia_lib_windows.spec
