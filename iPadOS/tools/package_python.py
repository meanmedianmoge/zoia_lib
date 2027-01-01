"""Package the pinned runtime and turn extension modules into iOS frameworks."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess

root = Path(os.environ['PROJECT_DIR'])
runtime = root / 'Vendor/Python.xcframework'
bundle = Path(os.environ['TARGET_BUILD_DIR']) / os.environ['WRAPPER_NAME']
stdlib = bundle / 'python/lib/python3.13'
code = bundle / 'PythonCode/zoia_lib'
if not runtime.is_dir():
    raise SystemExit('Run python3 tools/setup_python.py before building.')
for destination in (stdlib, code.parent):
    if destination.exists():
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
shutil.copytree(runtime / 'lib/python3.13', stdlib, ignore=shutil.ignore_patterns(
    '__pycache__', '*.pyc', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'site-packages'))
# Bundle the shared codec from this checkout, without the desktop UI, MIDI or tests.
shared = root.parent / 'zoia_lib'
for relative in (
    '__init__.py', 'backend/patch.py', 'backend/patch_binary.py', 'backend/patch_encode.py',
    'backend/patch_connections.py', 'backend/stock_state.py', 'backend/zoib_layouts.py',
    'backend/utilities.py', 'common/errors.py', 'common/schemas/ModuleIndex.json',
    'common/schemas/ZoiBLayouts.json',
):
    destination = code / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(shared / relative, destination)
shutil.copytree(root / 'bridge', code.parent / 'iPadOS' / 'bridge',
                dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
simulator = os.environ['PLATFORM_NAME'] == 'iphonesimulator'
slice_name = 'ios-arm64_x86_64-simulator' if simulator else 'ios-arm64'
architectures = os.environ['ARCHS'].split()
shutil.copytree(runtime / slice_name / ('lib-' + architectures[0]) / 'python3.13', stdlib,
                dirs_exist_ok=True, ignore=shutil.ignore_patterns('*.so', '__pycache__', '*.pyc'))
dynload = stdlib / 'lib-dynload'
dynload.mkdir(exist_ok=True)
frameworks = bundle / 'Frameworks'
frameworks.mkdir(exist_ok=True)
template = plistlib.loads((runtime / 'build/iOS-dylib-Info-template.plist').read_bytes())
for extension in sorted((runtime / slice_name / ('lib-' + architectures[0]) / 'python3.13/lib-dynload').glob('*.so')):
    module = extension.name.split('.')[0]
    framework = frameworks / (module + '.framework')
    framework.mkdir(exist_ok=True)
    binary = framework / module
    sources = [runtime / slice_name / ('lib-' + arch) / 'python3.13/lib-dynload' / extension.name for arch in architectures]
    if len(sources) == 1:
        shutil.copy2(sources[0], binary)
    else:
        subprocess.run(['xcrun', 'lipo', '-create', *map(str, sources), '-output', str(binary)], check=True)
    metadata = dict(template, CFBundleExecutable=module, CFBundlePackageType='FMWK',
                    CFBundleSupportedPlatforms=['iPhoneSimulator' if simulator else 'iPhoneOS'],
                    CFBundleIdentifier=os.environ['PRODUCT_BUNDLE_IDENTIFIER'] + '.python.' + module.replace('_', '-'))
    (framework / 'Info.plist').write_bytes(plistlib.dumps(metadata))
    marker = dynload / (extension.name[:-3] + '.fwork')
    marker.write_text('Frameworks/' + framework.name + '/' + module + '\n')
    (framework / (module + '.origin')).write_text(str(marker.relative_to(bundle)) + '\n')
    privacy = extension.parent / (module + '.xcprivacy')
    if privacy.exists():
        shutil.copy2(privacy, framework / 'PrivacyInfo.xcprivacy')
    identity = os.environ.get('EXPANDED_CODE_SIGN_IDENTITY') or '-'
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', identity, '--timestamp=none', str(framework)], check=True)
print('Packaged Python core, schemas, standard library, and native extensions.')
