# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件 exe（含 Playwright 驱动，浏览器仍用本机 Chrome/Edge）。"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "static"), "static"),
    (str(ROOT / "config.json"), "."),
    (str(ROOT / "README.md"), "."),
]
binaries = []
hiddenimports = ["flask", "jinja2", "werkzeug", "PIL", "PIL.Image"]

# 原生文件对话框驱动（电子口岸客户端弹出的系统文件框）
for package in ("pywinauto", "comtypes"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        pass
hiddenimports += ["win32api", "win32gui", "win32con", "pywintypes"]
hiddenimports += ["oracledb", "Crypto", "Crypto.Cipher", "Crypto.Cipher.AES"]

# Python 3.15 的 cryptography 扩展依赖 abi3t 兼容 DLL（python3t.dll），
# 不带上它，打包后 oracledb 会报“cryptography package cannot be imported”。
import sys as _sys
_python3t = Path(_sys.base_prefix) / "abi3t-compat" / "python3t.dll"
if _python3t.exists():
    binaries.append((str(_python3t), "."))

for package in ("oracledb", "cryptography"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        pass

# Playwright 的 node 驱动必须一起打包，否则 exe 里无法控制浏览器
for package in ("playwright",):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

icon = ROOT / "assets" / "app.ico"

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "numpy", "matplotlib", "pandas", "scipy", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ELBP图片上传助手",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon) if icon.exists() else None,
)
