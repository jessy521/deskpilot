# PyInstaller recipe: builds dist/Lapwing/ with Lapwing.exe (tray, no console) and lapwing-cli.exe (command line)
# sharing one copy of Python and the libraries. Run through build.ps1.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

HERE = Path(SPECPATH)  # noqa: F821 (set by PyInstaller)
DESKTOP = HERE.parent.parent

datas, binaries, hidden = [], [], []
for pkg in ("livekit", "certifi", "segno", "pystray", "comtypes", "dxcam", "soundcard", "win32ctypes", "tiktoken_ext", "mcp", "mcp_types"):
    # mcp.cli is the `mcp` dev command (needs typer, exits on import without it): Lapwing only uses the client
    d, b, h = collect_all(pkg, filter_submodules=lambda n: not n.startswith("mcp.cli"))
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
datas += collect_data_files("litellm") + collect_data_files("deskpilot_agent")
# litellm and keyring load providers/backends by name at runtime; the proxy server isn't used
hidden += collect_submodules("litellm", filter=lambda n: ".proxy" not in n and "enterprise" not in n)
hidden += collect_submodules("keyring") + collect_submodules("send2trash") + collect_submodules("deskpilot_agent") + ["tiktoken_ext.openai_public"]

a = Analysis(
    [str(HERE / "entry.py")],
    pathex=[str(DESKTOP)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    # not used by Lapwing; litellm only loads them for AWS Bedrock / Hugging Face downloads (~30 MB)
    excludes=["pytest", "ruff", "IPython", "matplotlib", "pandas", "scipy", "PyQt5", "PySide6",
              "boto3", "botocore", "s3transfer", "hf_xet"],
    noarchive=False,
)
pyz = PYZ(a.pure)
common = dict(exclude_binaries=True, icon=str(HERE / "lapwing.ico"), upx=False)
tray = EXE(pyz, a.scripts, [], name="Lapwing", console=False, **common)
cli = EXE(pyz, a.scripts, [], name="lapwing-cli", console=True, **common)
COLLECT(tray, cli, a.binaries, a.datas, name="Lapwing", upx=False)
