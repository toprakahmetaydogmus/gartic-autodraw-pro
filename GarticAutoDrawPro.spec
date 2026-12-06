# -*- mode: python ; coding: utf-8 -*-
"""Build a single Windows executable from the application entry point."""

from importlib.metadata import distribution
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

project = Path(SPECPATH)
dependencies = (
    "customtkinter", "darkdetect", "numpy", "opencv-python", "pillow",
    "pynput", "pywin32", "requests", "certifi", "charset-normalizer", "idna", "urllib3", "six", "packaging",
)
datas = [(str(project / "assets" / "default_sketch.png"), "assets"), (str(project / "LICENSE"), ".")]
datas += collect_data_files("customtkinter", includes=["assets/fonts/**", "assets/icons/**", "assets/themes/**"])
win32_license = distribution("pywin32").locate_file("win32/license.txt")
if win32_license.is_file():
    datas.append((str(win32_license), "licenses/pywin32"))
for dependency in dependencies:
    for source, destination in copy_metadata(dependency):
        metadata = Path(source)
        for license_file in metadata.rglob("*"):
            if license_file.is_file() and (
                license_file.name.lower().startswith(("copying", "license", "notice"))
                or "licenses" in license_file.relative_to(metadata).parts
            ):
                target = Path("licenses") / destination / license_file.parent.relative_to(metadata)
                datas.append((str(license_file), str(target)))

analysis = Analysis(
    [str(project / "main.py")],
    pathex=[str(project)],
    datas=datas,
    hiddenimports=["pynput.keyboard._win32", "pynput.mouse._win32"],
    excludes=[
        "IPython", "matplotlib", "pandas", "scipy",
        "brotli", "brotlicffi", "cryptography", "h2", "OpenSSL", "socks", "zstandard",
        "pkg_resources", "setuptools",
    ],
)
# OpenCV loads this optional video decoder dynamically. This application processes still images.
analysis.binaries = [
    entry for entry in analysis.binaries if "opencv_videoio_ffmpeg" not in entry[0]
]
archive = PYZ(analysis.pure)
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=(2, 7, 1, 0), prodvers=(2, 7, 1, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "Gartic AutoDraw Pro for Windows"),
            StringStruct("FileVersion", "2.7.1"),
            StringStruct("ProductName", "Gartic AutoDraw Pro"),
            StringStruct("ProductVersion", "2.7.1"),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)
exe = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="GarticAutoDrawPro",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    version=version,
)
