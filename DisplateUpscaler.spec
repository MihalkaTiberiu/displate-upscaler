# -*- mode: python ; coding: utf-8 -*-
"""Windows bundle. Run this on Windows with Build Windows App.bat.

The result is a folder, dist/DisplateUpscaler/, with DisplateUpscaler.exe
inside it. The upscaler download is not inside the exe. It is saved next
to the exe, in an engine folder, the first time the app needs it.
"""

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = [
    "numpy",
    "PIL.Image",
    "PIL.ImageCms",
    "PIL.ImageOps",
    "PIL.ImageTk",
    "PIL.ImageDraw",
    "PIL.PngImagePlugin",
    "PIL.JpegImagePlugin",
    "PIL.WebPImagePlugin",
    "PIL.BmpImagePlugin",
    "PIL.TiffImagePlugin",
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
]

for package in ("numpy", "customtkinter", "tkinterdnd2"):
    try:
        package_datas, package_binaries, package_hidden = collect_all(package)
    except Exception:
        continue
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

datas += [
    ("assets/displate-upscaler.ico", "assets"),
    ("assets/displate-upscaler.png", "assets"),
]

a = Analysis(
    ["run_app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DisplateUpscaler",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/displate-upscaler.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="DisplateUpscaler",
)
