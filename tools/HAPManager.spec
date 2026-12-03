# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for HAP Manager — one program, two builds:
#
#   Windows: dist/HAPManager.exe        one file, windowed (tools/build_gui.ps1)
#   macOS:   dist/HAP Manager.app       a bundle, windowed (tools/build_mac.sh)
#
#   python -m PyInstaller --noconfirm tools/HAPManager.spec
#
# Bundled data: the translations (tools/locales, read by i18n.py at start-up),
# the web remote's page and icons (tools/web, tools/pwa, served by webui.py
# from the Player tab) and the window icon. pysmb imports its submodules
# dynamically, so they are collected by name.
#
# macOS: Info.plist declares NSLocalNetworkUsageDescription, the sentence
# macOS shows when it asks whether HAP Manager may reach the local network.
# Without it the app cannot even ask, and every connection to the player fails.
# No Bonjour service is browsed (the player is found by a TCP sweep), so
# NSBonjourServices is not needed. HAP_ICNS (set by build_mac.sh) names the
# app icon; HAP_CODESIGN_IDENTITY, when set, signs every binary with the
# hardened runtime.
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

TOOLS = os.path.abspath(SPECPATH)  # noqa: F821 - defined by PyInstaller
sys.path.insert(0, TOOLS)
import hap_update  # noqa: E402

VERSION = hap_update.VERSION
MAC = sys.platform == "darwin"

datas = [
    (os.path.join(TOOLS, "locales"), "locales"),
    (os.path.join(TOOLS, "web"), "web"),
    (os.path.join(TOOLS, "pwa"), "pwa"),
    (os.path.join(TOOLS, "HapSync.ico"), "."),
]

a = Analysis(  # noqa: F821
    [os.path.join(TOOLS, "hap_manager.py")],
    pathex=[TOOLS],
    datas=datas,
    hiddenimports=collect_submodules("smb") + ["hap_gui", "hap_list_gui", "webui"],
    excludes=["pytest", "_pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

if not MAC:
    exe = EXE(  # noqa: F821
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="HAPManager",
        console=False,
        icon=os.path.join(TOOLS, "HapSync.ico"),
        upx=False,
    )
else:
    identity = os.environ.get("HAP_CODESIGN_IDENTITY") or None
    exe = EXE(  # noqa: F821
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="HAP Manager",
        console=False,
        upx=False,
        argv_emulation=False,
        target_arch="arm64",
        codesign_identity=identity,
        entitlements_file=None,
    )
    coll = COLLECT(  # noqa: F821
        exe,
        a.binaries,
        a.datas,
        name="HAP Manager",
        upx=False,
    )
    app = BUNDLE(  # noqa: F821
        coll,
        name="HAP Manager.app",
        icon=os.environ.get("HAP_ICNS") or None,
        bundle_identifier="io.github.guillain-rdcde.hap-manager",
        version=VERSION,
        info_plist={
            "CFBundleName": "HAP Manager",
            "CFBundleDisplayName": "HAP Manager",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "NSLocalNetworkUsageDescription": (
                "HAP Manager finds your Sony HAP music player on your home network "
                "and talks to it: to copy music, fix covers and rebuild playlists."
            ),
            # A Spotify list (an Exportify CSV) dropped on the app's icon opens
            # on the Spotify tab.
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "Exportify list",
                    "CFBundleTypeRole": "Viewer",
                    "LSHandlerRank": "Alternate",
                    "LSItemContentTypes": ["public.comma-separated-values-text"],
                }
            ],
        },
    )
