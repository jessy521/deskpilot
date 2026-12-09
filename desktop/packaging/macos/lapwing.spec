# PyInstaller recipe for the Mac: builds dist/agent/ with `lapwing` (the command line the menu bar app runs)
# and Python with the libraries next to it. Run through build.sh, which puts it inside Lapwing.app.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

HERE = Path(SPECPATH)  # noqa: F821 (set by PyInstaller)
DESKTOP = HERE.parent.parent

datas, binaries, hidden = [], [], []
for pkg in ("livekit", "certifi", "segno", "tiktoken_ext", "mcp", "mcp_types"):
    # mcp.cli is the `mcp` dev command (needs typer, exits on import without it): Lapwing only uses the client
    d, b, h = collect_all(pkg, filter_submodules=lambda n: not n.startswith("mcp.cli"))
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
datas += collect_data_files("litellm") + collect_data_files("deskpilot_agent")
# litellm and keyring load providers/backends by name at runtime; the proxy server isn't used
hidden += collect_submodules("litellm", filter=lambda n: ".proxy" not in n and "enterprise" not in n)
hidden += collect_submodules("keyring") + collect_submodules("send2trash") + collect_submodules("deskpilot_agent")
hidden += ["tiktoken_ext.openai_public"]
# PyObjC frameworks the agent imports lazily (screen capture, input, Touch ID)
for fw in ("Quartz", "ApplicationServices", "ScreenCaptureKit", "CoreMedia", "libdispatch", "LocalAuthentication",
           "AppKit", "Foundation", "CoreFoundation", "objc"):
    hidden += collect_submodules(fw)

a = Analysis(
    [str(HERE / "entry.py")],
    pathex=[str(DESKTOP)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    # not used by Lapwing; litellm only loads them for AWS Bedrock / Hugging Face downloads (~30 MB)
    excludes=["pytest", "ruff", "IPython", "matplotlib", "pandas", "scipy", "PyQt5", "PySide6", "tkinter",
              "boto3", "botocore", "s3transfer", "hf_xet"],
    noarchive=False,
)
# the panel's node_modules (Electron) sit next to the package in a checkout; the app bundles the panel itself
a.binaries = [t for t in a.binaries if "node_modules" not in t[0] and "node_modules" not in t[1]]
a.datas = [t for t in a.datas if "node_modules" not in t[0] and "node_modules" not in t[1]]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="lapwing", console=True, upx=False,
          codesign_identity=None, entitlements_file=None)
COLLECT(exe, a.binaries, a.datas, name="agent", upx=False)
