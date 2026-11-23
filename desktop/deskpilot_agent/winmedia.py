"""Windows media playback and volume, with nothing extra to install.

- Playback goes through Windows' media sessions (the "Global System Media Transport Controls": the same
  thing behind the media pop-up when you press a keyboard's play key). Every app that plays media
  registers one: Spotify, browsers (YouTube, Netflix…), the Media Player app. That gives real play/pause
  (not just a toggle) and what's playing. WinRT is called from Windows PowerShell; if no app has a session,
  the media keys are sent instead (they may wake the last player).
- Volume and mute use Core Audio (IAudioEndpointVolume on the default speakers) through ctypes.

Only called on Windows; importing it elsewhere is harmless.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess

from . import win

# ---------------- playback ----------------

SESSION_ACTIONS = ("play", "pause", "playpause", "next", "previous", "now_playing")
VK_MEDIA = {"next": 0xB0, "previous": 0xB1, "stop": 0xB2, "playpause": 0xB3}

# Inputs arrive in environment variables, never pasted into the script, so a song or app name can't
# inject PowerShell. Output is one line of JSON (UTF-8, so non-English titles survive).
_SESSION_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(5000) | Out-Null; $task.Result }
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$mgrType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
$mgr = Await ($mgrType::RequestAsync()) $mgrType
$action = $env:LAPWING_MEDIA_ACTION; $want = $env:LAPWING_MEDIA_APP
$all = @($mgr.GetSessions())
$s = $null
if ($want) { $s = $all | Where-Object { $_.SourceAppUserModelId -like "*$want*" } | Select-Object -First 1 }
else { $s = $mgr.GetCurrentSession() }  # a named app that isn't playing isn't swapped for another one
$out = [ordered]@{ found = [bool]$s; sessions = @($all | ForEach-Object { $_.SourceAppUserModelId }) }
if ($s) {
  $ok = $true
  switch ($action) {
    'play'      { $ok = Await ($s.TryPlayAsync()) ([bool]) }
    'pause'     { $ok = Await ($s.TryPauseAsync()) ([bool]) }
    'playpause' { $ok = Await ($s.TryTogglePlayPauseAsync()) ([bool]) }
    'next'      { $ok = Await ($s.TrySkipNextAsync()) ([bool]) }
    'previous'  { $ok = Await ($s.TrySkipPreviousAsync()) ([bool]) }
  }
  if ($action -ne 'now_playing') { Start-Sleep -Milliseconds 400 }  # let the app update its track info
  $propsType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]
  $p = Await ($s.TryGetMediaPropertiesAsync()) $propsType
  $out.ok = [bool]$ok; $out.app = $s.SourceAppUserModelId
  $out.status = [string]$s.GetPlaybackInfo().PlaybackStatus
  $out.title = $p.Title; $out.artist = $p.Artist
}
$out | ConvertTo-Json -Compress
"""  # noqa: E501 (a WinRT type name can't be split)


# friendly names → a piece of the app's media id (SourceAppUserModelId)
APP_IDS = {"media player": "zunemusic", "groove": "zunemusic", "windows media player": "zunemusic",
           "edge": "msedge", "microsoft edge": "msedge", "google chrome": "chrome", "youtube": ""}


def media_session(action: str, app: str = "", timeout: float = 20) -> dict | None:
    """Run `action` on that app's media session (or, with no app, the current one). Returns
    {found, sessions, ok, app, status, title, artist}, or None if PowerShell/WinRT failed."""
    want = APP_IDS.get(app.strip().lower(), app.strip())
    want = "".join(c for c in want if c.isalnum() or c in " ._-")  # no PowerShell wildcards
    env = {**os.environ, "LAPWING_MEDIA_ACTION": action, "LAPWING_MEDIA_APP": want}
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SESSION_PS],
                           capture_output=True, timeout=timeout, env=env, creationflags=win.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in reversed(p.stdout.decode("utf-8", "replace").splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                return None
    return None


def app_name(aumid: str) -> str:
    """'Spotify.exe' → 'Spotify'; 'Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic' → 'Media Player';
    'Chrome' / 'MSEdge' → 'Chrome' / 'Edge'."""
    a = aumid.split("!")[0]
    known = {"zunemusic": "Media Player", "msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox",
             "spotify": "Spotify", "vlc": "VLC"}
    for k, v in known.items():
        if k in a.lower():
            return v
    a = a.rsplit("\\", 1)[-1]
    return a[:-4] if a.lower().endswith(".exe") else a


def handles_links(scheme: str) -> bool:
    """Whether an app is registered for `scheme:` links (e.g. Spotify for spotify:)."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as k:
            winreg.QueryValueEx(k, "URL Protocol")
        return True
    except OSError:
        return False


def media_key(name: str) -> None:
    """Press a media key (playpause, next, previous, stop): whatever app owns media playback reacts."""
    vk = VK_MEDIA[name]
    win._send(win._key(vk, extended=True), win._key(vk, up=True, extended=True))


# ---------------- volume (Core Audio) ----------------

class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]


CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_IAudioEndpointVolume = "{5CDF2C82-841E-4546-9722-0CF74078229A}"
CLSCTX_ALL = 0x17
E_RENDER, E_MULTIMEDIA = 0, 1
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106: COM already set up differently on this thread; still usable
E_NOTFOUND = -2147023728  # 0x80070490: no speakers / output device

# vtable slots (IUnknown is 0-2)
_RELEASE = 2
_ENUM_GET_DEFAULT = 4      # IMMDeviceEnumerator::GetDefaultAudioEndpoint
_DEVICE_ACTIVATE = 3       # IMMDevice::Activate
_VOL_SET_SCALAR = 7        # IAudioEndpointVolume::SetMasterVolumeLevelScalar
_VOL_GET_SCALAR = 9        # IAudioEndpointVolume::GetMasterVolumeLevelScalar
_VOL_SET_MUTE = 14
_VOL_GET_MUTE = 15


class NoAudioDevice(Exception):
    pass


def _ole32():
    if "ole32" not in win._dlls:
        from ctypes import wintypes as w

        o = ctypes.WinDLL("ole32", use_last_error=True)  # type: ignore[attr-defined]
        o.CoInitializeEx.argtypes, o.CoInitializeEx.restype = [ctypes.c_void_p, w.DWORD], ctypes.c_long
        o.CoUninitialize.argtypes, o.CoUninitialize.restype = [], None
        o.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, w.DWORD, ctypes.POINTER(_GUID),
                                       ctypes.POINTER(ctypes.c_void_p)]
        o.CoCreateInstance.restype = ctypes.c_long
        o.CLSIDFromString.argtypes, o.CLSIDFromString.restype = [w.LPCWSTR, ctypes.POINTER(_GUID)], ctypes.c_long
        win._dlls["ole32"] = o
    return win._dlls["ole32"]


def _guid(s: str) -> _GUID:
    g = _GUID()
    _check(_ole32().CLSIDFromString(s, ctypes.byref(g)), "CLSIDFromString")
    return g


def _check(hr: int, what: str) -> None:
    if hr < 0:
        if hr == E_NOTFOUND:
            raise NoAudioDevice("no speakers or other sound output found")
        raise OSError(f"{what} failed (0x{hr & 0xFFFFFFFF:08X})")


def _vcall(obj: ctypes.c_void_p, slot: int, argtypes: list, *args) -> int:
    """Call method number `slot` of a COM object (its vtable is the first field). Returns the HRESULT."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[slot])  # type: ignore[attr-defined]
    return fn(obj, *args)


def _release(obj: ctypes.c_void_p) -> None:
    if obj:
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[_RELEASE])(obj)  # type: ignore[attr-defined]


def volume(level: int | None = None, mute: bool | None = None) -> tuple[int, bool]:
    """Optionally set the default speakers' volume (0-100) and/or mute, then return (volume, muted).
    Raises NoAudioDevice when there's nothing to play sound on."""
    ole = _ole32()
    hr = ole.CoInitializeEx(None, 0)  # multithreaded; each call may run on a different worker thread
    inited = hr >= 0
    if hr < 0 and hr != RPC_E_CHANGED_MODE:
        _check(hr, "CoInitializeEx")
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        _check(ole.CoCreateInstance(ctypes.byref(_guid(CLSID_MMDeviceEnumerator)), None, CLSCTX_ALL,
                                    ctypes.byref(_guid(IID_IMMDeviceEnumerator)), ctypes.byref(enum)),
               "creating the audio device list")
        _check(_vcall(enum, _ENUM_GET_DEFAULT, [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
                      E_RENDER, E_MULTIMEDIA, ctypes.byref(dev)), "finding the speakers")
        iid = _guid(IID_IAudioEndpointVolume)
        _check(_vcall(dev, _DEVICE_ACTIVATE, [ctypes.POINTER(_GUID), ctypes.c_ulong, ctypes.c_void_p,
                                              ctypes.POINTER(ctypes.c_void_p)],
                      ctypes.byref(iid), CLSCTX_ALL, None, ctypes.byref(vol)), "opening the volume control")
        if level is not None:
            scalar = ctypes.c_float(max(0, min(100, int(level))) / 100)
            _check(_vcall(vol, _VOL_SET_SCALAR, [ctypes.c_float, ctypes.c_void_p], scalar, None), "setting volume")
        if mute is not None:
            _check(_vcall(vol, _VOL_SET_MUTE, [ctypes.c_int, ctypes.c_void_p], int(mute), None), "setting mute")
        cur, muted = ctypes.c_float(), ctypes.c_int()
        _check(_vcall(vol, _VOL_GET_SCALAR, [ctypes.POINTER(ctypes.c_float)], ctypes.byref(cur)), "reading volume")
        _check(_vcall(vol, _VOL_GET_MUTE, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(muted)), "reading mute")
        return round(cur.value * 100), bool(muted.value)
    finally:
        for o in (vol, dev, enum):
            _release(o)
        if inited:
            ole.CoUninitialize()
