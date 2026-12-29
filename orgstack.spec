# PyInstaller spec. Build with:  ./venv/bin/pyinstaller --noconfirm orgstack.spec
import sys

APP_NAME = "OrgStack"

hidden = [
    "keyring.backends.macOS",
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.kwallet",
    "jwt.algorithms",
    "PySide6.QtSvg",
]
# Qt modules the app never uses; excluding them keeps the bundle much smaller.
excludes = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtMultimedia",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtSql",
    "PySide6.QtDesigner", "PySide6.QtTest", "tkinter", "pytest",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=[("app/styles", "app/styles"), ("assets/icon.png", "assets")],
    hiddenimports=hidden,
    excludes=excludes,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="OrgStack",
    console=False,      # GUI app; no terminal window
    debug=False,
    strip=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="OrgStack")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon="assets/OrgStack.icns",
        bundle_identifier="com.orgstack.app",
        info_plist={"CFBundleShortVersionString": "0.1.0", "NSHighResolutionCapable": True},
    )
