# PyInstaller spec for Framework System Tool.
#
#   pyinstaller packaging/framework_system_tool.spec --clean --noconfirm
#
# Produces a onedir build in dist/FrameworkSystemTool. onedir rather than
# onefile deliberately: onefile unpacks to a temp directory on every launch,
# which is slower, trips some antivirus heuristics, and makes the bundled
# framework_tool.exe harder to find. An installer wants a directory anyway.
#
# On Windows, uac_admin=True puts requestedExecutionLevel=requireAdministrator
# in the manifest, so Windows elevates at launch. Without it every EC read
# fails. The flag is ignored on Linux.
#
# The version comes from framework_system_tool/__init__.py and nowhere else.
# The Windows version resource is generated from it at build time.

import re
import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH)
ROOT = SPEC_DIR.parent
IS_WINDOWS = sys.platform == "win32"

init_text = (ROOT / "framework_system_tool" / "__init__.py").read_text(encoding="utf-8")
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', init_text).group(1)
numbers = [int(n) for n in re.findall(r"\d+", VERSION)[:3]]
numbers += [0] * (4 - len(numbers))
VERSION_TUPLE = tuple(numbers)
VERSION_DOTTED = ".".join(str(n) for n in VERSION_TUPLE)

# Drop framework_tool.exe in packaging/vendor/ to ship it inside the build.
# Check its licence terms before redistributing it. PyInstaller 6 places it
# at _internal/vendor/, which is where fwtool.discover() looks.
vendor = SPEC_DIR / "vendor"
binaries = []
if IS_WINDOWS and (vendor / "framework_tool.exe").is_file():
    binaries.append((str(vendor / "framework_tool.exe"), "vendor"))

icon = SPEC_DIR / "app.ico"

version_file = None
if IS_WINDOWS:
    version_file = Path(workpath) / "version_info.txt"  # noqa: F821 - PyInstaller global
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={VERSION_TUPLE},
    prodvers={VERSION_TUPLE},
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080904B0', [
        StringStruct('CompanyName', 'Matt Bird'),
        StringStruct('FileDescription', 'Framework System Tool'),
        StringStruct('FileVersion', '{VERSION_DOTTED}'),
        StringStruct('InternalName', 'FrameworkSystemTool'),
        StringStruct('LegalCopyright', 'MIT Licence'),
        StringStruct('OriginalFilename', 'FrameworkSystemTool.exe'),
        StringStruct('ProductName', 'Framework System Tool'),
        StringStruct('ProductVersion', '{VERSION}'),
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2057, 1200])])
  ]
)
""",
        encoding="utf-8",
    )

a = Analysis(
    # launch.py, not framework_system_tool/__main__.py: see launch.py.
    [str(SPEC_DIR / "launch.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=[(str(ROOT / "framework_system_tool" / "assets" / "app.png"), "framework_system_tool/assets")],
    hiddenimports=["psutil", "sqlite3"],
    hookspath=[],
    runtime_hooks=[],
    # Nothing here uses numpy, matplotlib or the test suite. Excluding them
    # keeps the build in the tens of megabytes rather than hundreds. email,
    # http and xml must stay in: urllib needs them for the update check, and
    # excluding them fails at runtime rather than at build time.
    excludes=["numpy", "matplotlib", "PIL", "pandas", "scipy", "pytest", "unittest", "pydoc", "doctest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FrameworkSystemTool",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    uac_admin=IS_WINDOWS,
    icon=str(icon) if icon.is_file() else None,
    version=str(version_file) if version_file else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="FrameworkSystemTool",
)
