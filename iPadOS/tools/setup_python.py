"""Fetch a checksum-pinned BeeWare Python iOS runtime (not committed to Git)."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request

URL = 'https://github.com/beeware/Python-Apple-support/releases/download/3.13-b18/Python-3.13-iOS-support.b18.tar.gz'
SHA256 = 'd06acf2a9c7964a8689566353a0e707402eff822037de5e29ba0e16040f7047d'
root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--archive', type=Path, help='Use a previously downloaded archive')
args = parser.parse_args()
destination = root / 'Vendor/Python.xcframework'
if destination.exists():
    raise SystemExit('Runtime already exists. Remove or move Vendor/Python.xcframework explicitly before replacing it.')
with tempfile.TemporaryDirectory(prefix='zoia-python-') as temporary:
    temporary = Path(temporary)
    archive = args.archive
    if archive is None:
        archive = temporary / 'python.tar.gz'
        print('Downloading', URL, flush=True)
        urllib.request.urlretrieve(URL, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise SystemExit('Runtime checksum mismatch; archive was not installed.')
    subprocess.run(['tar', '-xzf', str(archive), '-C', str(temporary)], check=True)
    destination.parent.mkdir(exist_ok=True)
    shutil.move(str(temporary / 'Python.xcframework'), destination)
print('Installed checksum-verified Python 3.13 runtime in', destination)
