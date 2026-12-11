# -*- mode: python ; coding: utf-8 -*-
"""Сборка SampOptimLauncher в один exe (PyInstaller, оконный режим).

Запуск:  pyinstaller SampOptimLauncher.spec
Результат: dist/SampOptimLauncher.exe
"""

from pathlib import Path

ROOT = Path(SPECPATH)  # noqa: F821 — переменная из PyInstaller

datas = [
    (str(ROOT / "resources" / "catalog.json"), "resources"),
    (str(ROOT / "resources" / "lua"), "resources/lua"),
    (str(ROOT / "resources" / "icon.ico"), "resources"),
]

hiddenimports = [
    # tkinter нужен явно: в оконной сборке он не отслеживается статикой.
    "tkinter",
    "tkinter.ttk",
    "tkinter.messagebox",
    "tkinter.filedialog",
    "tkinter.simpledialog",
    "tkinter.font",
]

a = Analysis(
    # Только main.py: __main__.py пакета использует относительные
    # импорты и в frozen-исполняемом падает (нет parent package).
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Не нужны в релизе — экономия размера.
        "tests",
        "pytest",
        "pydoc",
        "doctest",
        "unittest",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SampOptimLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # без консоли — обычное оконное приложение
    icon="resources/icon.ico",  # иконка exe (resources/icon.ico)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
