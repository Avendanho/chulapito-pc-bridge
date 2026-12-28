"""Controle nativo de volume do Windows via Core Audio COM (IAudioEndpointVolume) usando apenas ctypes."""

import ctypes
from ctypes import wintypes
import threading
import time

_AUDIO_LOCK = threading.Lock()
_ole32 = ctypes.WinDLL("ole32")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text):
        raw = text.strip("{}").replace("-", "")
        return cls(
            int(raw[0:8], 16),
            int(raw[8:12], 16),
            int(raw[12:16], 16),
            (ctypes.c_ubyte * 8)(*[int(raw[16 + i * 2 : 18 + i * 2], 16) for i in range(8)]),
        )


_CLSID_MMDeviceEnumerator = _GUID.from_str("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
_IID_IMMDeviceEnumerator = _GUID.from_str("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
_IID_IAudioEndpointVolume = _GUID.from_str("{5CDF2C82-841E-4546-9722-0CF74078229A}")
_CLSCTX_ALL = 23


def _with_endpoint_volume(fn):
    with _AUDIO_LOCK:
        hr_init = _ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
        need_uninit = hr_init in (0, 1)  # S_OK or S_FALSE
        enum_ptr = ctypes.c_void_p()
        dev_ptr = ctypes.c_void_p()
        vol_ptr = ctypes.c_void_p()
        vtbl_enum = vtbl_dev = vtbl_vol = None
        try:
            hr = _ole32.CoCreateInstance(
                ctypes.byref(_CLSID_MMDeviceEnumerator),
                None,
                _CLSCTX_ALL,
                ctypes.byref(_IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr != 0 or not enum_ptr.value:
                raise OSError(f"CoreAudio CoCreateInstance falhou (hr=0x{hr & 0xFFFFFFFF:08x})")

            vtbl_enum = ctypes.cast(
                ctypes.cast(enum_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            get_default = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
            )(vtbl_enum[4])
            hr = get_default(enum_ptr, 0, 1, ctypes.byref(dev_ptr))  # eRender=0, eMultimedia=1
            if hr != 0 or not dev_ptr.value:
                raise OSError(f"GetDefaultAudioEndpoint falhou (hr=0x{hr & 0xFFFFFFFF:08x})")

            vtbl_dev = ctypes.cast(
                ctypes.cast(dev_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            activate = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(_GUID),
                wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            )(vtbl_dev[3])
            hr = activate(dev_ptr, ctypes.byref(_IID_IAudioEndpointVolume), _CLSCTX_ALL, None, ctypes.byref(vol_ptr))
            if hr != 0 or not vol_ptr.value:
                raise OSError(f"Activate IAudioEndpointVolume falhou (hr=0x{hr & 0xFFFFFFFF:08x})")

            vtbl_vol = ctypes.cast(
                ctypes.cast(vol_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            return fn(vol_ptr, vtbl_vol)
        finally:
            if vol_ptr.value and vtbl_vol:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl_vol[2])(vol_ptr)
            if dev_ptr.value and vtbl_dev:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl_dev[2])(dev_ptr)
            if enum_ptr.value and vtbl_enum:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl_enum[2])(enum_ptr)
            if need_uninit:
                _ole32.CoUninitialize()


def get_audio_state():
    """Retorna {'percent': int(0..100), 'muted': bool}."""
    def _read(vol_ptr, vtbl_vol):
        # GetMasterVolumeLevelScalar = index 9, GetMute = index 15
        get_scalar = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vtbl_vol[9])
        get_mute = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vtbl_vol[15])
        lvl = ctypes.c_float(0.0)
        muted = wintypes.BOOL(0)
        hr1 = get_scalar(vol_ptr, ctypes.byref(lvl))
        hr2 = get_mute(vol_ptr, ctypes.byref(muted))
        if hr1 != 0 or hr2 != 0:
            raise OSError(f"Falha ao ler volume (hr1=0x{hr1 & 0xFFFFFFFF:08x}, hr2=0x{hr2 & 0xFFFFFFFF:08x})")
        return {"percent": max(0, min(100, round(lvl.value * 100))), "muted": bool(muted.value)}

    return _with_endpoint_volume(_read)


def set_volume_percent(percent, unmute=False):
    """Define o volume mestre entre 0 e 100 (inteiro)."""
    if not isinstance(percent, int) or isinstance(percent, bool) or not (0 <= percent <= 100):
        raise ValueError("volume deve ser um numero inteiro entre 0 e 100")
    scalar = float(percent) / 100.0

    def _write(vol_ptr, vtbl_vol):
        # SetMasterVolumeLevelScalar = index 7, SetMute = index 14
        set_scalar = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)(vtbl_vol[7])
        hr = set_scalar(vol_ptr, ctypes.c_float(scalar), None)
        if hr != 0:
            raise OSError(f"SetMasterVolumeLevelScalar falhou (hr=0x{hr & 0xFFFFFFFF:08x})")
        if unmute:
            set_mute_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)(vtbl_vol[14])
            set_mute_fn(vol_ptr, wintypes.BOOL(0), None)
        get_mute = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vtbl_vol[15])
        muted = wintypes.BOOL(0)
        get_mute(vol_ptr, ctypes.byref(muted))
        return {"percent": percent, "muted": bool(muted.value)}

    return _with_endpoint_volume(_write)


def set_mute(muted):
    def _write(vol_ptr, vtbl_vol):
        set_mute_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)(vtbl_vol[14])
        hr = set_mute_fn(vol_ptr, wintypes.BOOL(1 if muted else 0), None)
        if hr != 0:
            raise OSError(f"SetMute falhou (hr=0x{hr & 0xFFFFFFFF:08x})")
        return True

    return _with_endpoint_volume(_write)


def fade_volume_down(target_percent=0, steps=8, step_delay=0.35, cancel_event=None):
    """Diminui o volume aos poucos ate target_percent (usado no fim do modo_dormir)."""
    try:
        cur = get_audio_state()["percent"]
    except Exception:
        return False
    if cur <= target_percent:
        return True
    steps = max(1, int(steps))
    for i in range(1, steps + 1):
        if cancel_event and cancel_event.is_set():
            return False
        nxt = round(cur - (cur - target_percent) * (i / steps))
        try:
            set_volume_percent(max(0, min(100, nxt)))
        except Exception:
            return False
        if i < steps:
            if cancel_event:
                if cancel_event.wait(step_delay):
                    return False
            else:
                time.sleep(step_delay)
    return True


# ---------------------------------------------------------------------------
# ETAPA A: SAIDAS DE AUDIO, MIXER POR APP, MICROFONE GLOBAL E EQUALIZER APO
# ---------------------------------------------------------------------------

import os
from pathlib import Path
import winreg

_CLSID_PolicyConfigClient = _GUID.from_str("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")
_IID_IPolicyConfig = _GUID.from_str("{F8679F50-850A-41CF-9C72-430F290290C8}")
_IID_IAudioSessionManager2 = _GUID.from_str("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
_IID_IAudioSessionControl2 = _GUID.from_str("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
_IID_ISimpleAudioVolume = _GUID.from_str("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
_ole32.CoTaskMemFree.restype = None
_ole32.PropVariantClear.argtypes = (ctypes.c_void_p,)
_ole32.PropVariantClear.restype = ctypes.c_long
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
)
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.WORD),
        ("r1", wintypes.WORD),
        ("r2", wintypes.WORD),
        ("r3", wintypes.WORD),
        ("pwszVal", ctypes.c_void_p),
        ("extra", ctypes.c_void_p),
    ]


_PKEY_Device_FriendlyName = _PROPERTYKEY(_GUID.from_str("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_BROWSER_EXES = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe"})
_DISCORD_EXES = frozenset({"discord.exe", "discordptb.exe", "discordcanary.exe"})
_SPOTIFY_EXES = frozenset({"spotify.exe"})
_NON_GAME_STEAM_EXES = frozenset({
    "wallpaper64.exe", "wallpaper32.exe", "webwallpaper32.exe",
    "steam.exe", "steamwebhelper.exe", "gameoverlayui.exe",
    "losslessscaling.exe", "vrmonitor.exe", "vrserver.exe",
})
_KNOWN_GAME_EXES = frozenset({
    "robloxplayerbeta.exe", "minecraft.windows.exe", "valorant-win64-shipping.exe",
    "cs2.exe", "fortniteclient-win64-shipping.exe", "rocketleague.exe",
})


def _vtbl(ptr):
    return ctypes.cast(
        ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )


def _com_release(ptr):
    if ptr and getattr(ptr, "value", None):
        try:
            vt = _vtbl(ptr)
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])(ptr)
        except Exception:
            pass


def _read_com_wstr(ptr_val):
    if not ptr_val:
        return ""
    try:
        return ctypes.wstring_at(ptr_val)
    finally:
        _ole32.CoTaskMemFree(ptr_val)


def _device_get_id(dev_ptr):
    vt = _vtbl(dev_ptr)
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(vt[5])
    out = ctypes.c_void_p()
    hr = fn(dev_ptr, ctypes.byref(out))
    if hr != 0 or not out.value:
        return ""
    return _read_com_wstr(out.value)


def _device_friendly_name(dev_ptr):
    vt = _vtbl(dev_ptr)
    open_store = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(vt[4])
    store_ptr = ctypes.c_void_p()
    if open_store(dev_ptr, 0, ctypes.byref(store_ptr)) != 0 or not store_ptr.value:
        return ""
    try:
        svt = _vtbl(store_ptr)
        get_val = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.POINTER(_PROPERTYKEY),
            ctypes.POINTER(_PROPVARIANT),
        )(svt[5])
        pv = _PROPVARIANT()
        if get_val(store_ptr, ctypes.byref(_PKEY_Device_FriendlyName), ctypes.byref(pv)) != 0:
            return ""
        try:
            if pv.vt == 31 and pv.pwszVal:
                return ctypes.wstring_at(pv.pwszVal)
            return ""
        finally:
            _ole32.PropVariantClear(ctypes.byref(pv))
    finally:
        _com_release(store_ptr)


def _with_enumerator(fn):
    with _AUDIO_LOCK:
        hr_init = _ole32.CoInitializeEx(None, 0)
        need_uninit = hr_init in (0, 1)
        enum_ptr = ctypes.c_void_p()
        try:
            hr = _ole32.CoCreateInstance(
                ctypes.byref(_CLSID_MMDeviceEnumerator),
                None,
                _CLSCTX_ALL,
                ctypes.byref(_IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr != 0 or not enum_ptr.value:
                raise OSError(f"CoCreateInstance IMMDeviceEnumerator falhou (hr=0x{hr & 0xFFFFFFFF:08x})")
            return fn(enum_ptr)
        finally:
            _com_release(enum_ptr)
            if need_uninit:
                _ole32.CoUninitialize()


def list_render_endpoints():
    """Lista saidas de audio ativas (eRender=0, DEVICE_STATE_ACTIVE=1) via Core Audio COM."""
    try:
        def _work(enum_ptr):
            evt = _vtbl(enum_ptr)
            get_def = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
            )(evt[4])
            default_id = ""
            def_dev = ctypes.c_void_p()
            if get_def(enum_ptr, 0, 1, ctypes.byref(def_dev)) == 0 and def_dev.value:
                try:
                    default_id = _device_get_id(def_dev)
                finally:
                    _com_release(def_dev)

            enum_eps = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)
            )(evt[3])
            col_ptr = ctypes.c_void_p()
            if enum_eps(enum_ptr, 0, 1, ctypes.byref(col_ptr)) != 0 or not col_ptr.value:
                return []
            try:
                cvt = _vtbl(col_ptr)
                get_cnt = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT))(cvt[3])
                get_item = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
                )(cvt[4])
                cnt = wintypes.UINT(0)
                if get_cnt(col_ptr, ctypes.byref(cnt)) != 0:
                    return []
                out = []
                for i in range(int(cnt.value)):
                    dp = ctypes.c_void_p()
                    if get_item(col_ptr, i, ctypes.byref(dp)) != 0 or not dp.value:
                        continue
                    try:
                        rid = _device_get_id(dp)
                        name = _device_friendly_name(dp)
                        if rid and name:
                            out.append({
                                "raw_id": rid,
                                "name": name,
                                "is_default": (rid == default_id),
                            })
                    finally:
                        _com_release(dp)
                return out
            finally:
                _com_release(col_ptr)

        return _with_enumerator(_work)
    except Exception:
        return []


def set_default_render_endpoint(raw_id):
    """Define a saida padrao para eConsole(0), eMultimedia(1) e eCommunications(2) via IPolicyConfig slot 13."""
    if not isinstance(raw_id, str) or not raw_id.strip():
        return False, "id de saida vazio", False

    def _work(enum_ptr):
        pc_ptr = ctypes.c_void_p()
        hr = _ole32.CoCreateInstance(
            ctypes.byref(_CLSID_PolicyConfigClient),
            None,
            _CLSCTX_ALL,
            ctypes.byref(_IID_IPolicyConfig),
            ctypes.byref(pc_ptr),
        )
        if hr != 0 or not pc_ptr.value:
            return False, f"IPolicyConfig indisponivel (hr=0x{hr & 0xFFFFFFFF:08x})", False
        try:
            pvt = _vtbl(pc_ptr)
            set_def = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int)(pvt[13])
            for role in (0, 1, 2):
                hr_r = set_def(pc_ptr, raw_id, role)
                if hr_r != 0:
                    return False, f"SetDefaultEndpoint falhou no papel {role} (hr=0x{hr_r & 0xFFFFFFFF:08x})", False
        finally:
            _com_release(pc_ptr)

        # Leitura de confirmacao
        evt = _vtbl(enum_ptr)
        get_def = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
        )(evt[4])
        def_dev = ctypes.c_void_p()
        confirmed = False
        if get_def(enum_ptr, 0, 1, ctypes.byref(def_dev)) == 0 and def_dev.value:
            try:
                confirmed = (_device_get_id(def_dev) == raw_id)
            finally:
                _com_release(def_dev)
        return confirmed, ("ok" if confirmed else "Windows nao confirmou a troca de saida"), confirmed

    try:
        return _with_enumerator(_work)
    except Exception as exc:
        return False, str(exc), False


def _pid_to_exe_path(pid):
    if not pid:
        return ""
    h = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ""
    try:
        size = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(h)


def _classify_session_group(exe_path):
    if not exe_path:
        return None, ""
    exe_low = os.path.basename(exe_path).lower()
    path_low = exe_path.lower()
    if exe_low in _SPOTIFY_EXES:
        return "spotify", "Spotify"
    if exe_low in _DISCORD_EXES:
        return "discord", "Discord"
    if exe_low in _BROWSER_EXES:
        bname = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "brave.exe": "Brave"}.get(exe_low, "Navegador")
        return "navegador", bname
    if exe_low in _NON_GAME_STEAM_EXES:
        return None, ""
    if ("steamapps\\common\\" in path_low) or ("epic games\\" in path_low) or ("xboxgames\\" in path_low) or (exe_low in _KNOWN_GAME_EXES):
        pretty = os.path.splitext(os.path.basename(exe_path))[0].replace("_", " ").strip()
        return "jogo", pretty[:40]
    return None, ""


def _query_interface(com_ptr, iid):
    vt = _vtbl(com_ptr)
    qi = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(vt[0])
    out = ctypes.c_void_p()
    if qi(com_ptr, ctypes.byref(iid), ctypes.byref(out)) != 0 or not out.value:
        return ctypes.c_void_p()
    return out


def _iter_audio_sessions(enum_ptr, callback):
    evt = _vtbl(enum_ptr)
    get_def = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
    )(evt[4])
    dev_ptr = ctypes.c_void_p()
    if get_def(enum_ptr, 0, 1, ctypes.byref(dev_ptr)) != 0 or not dev_ptr.value:
        return
    try:
        dvt = _vtbl(dev_ptr)
        activate = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.POINTER(_GUID),
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )(dvt[3])
        mgr_ptr = ctypes.c_void_p()
        if activate(dev_ptr, ctypes.byref(_IID_IAudioSessionManager2), _CLSCTX_ALL, None, ctypes.byref(mgr_ptr)) != 0 or not mgr_ptr.value:
            return
        try:
            mvt = _vtbl(mgr_ptr)
            get_enum = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(mvt[5])
            senum_ptr = ctypes.c_void_p()
            if get_enum(mgr_ptr, ctypes.byref(senum_ptr)) != 0 or not senum_ptr.value:
                return
            try:
                sevt = _vtbl(senum_ptr)
                get_cnt = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))(sevt[3])
                get_sess = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(sevt[4])
                cnt = ctypes.c_int(0)
                if get_cnt(senum_ptr, ctypes.byref(cnt)) != 0:
                    return
                for i in range(int(cnt.value)):
                    ctrl = ctypes.c_void_p()
                    if get_sess(senum_ptr, i, ctypes.byref(ctrl)) != 0 or not ctrl.value:
                        continue
                    ctrl2 = ctypes.c_void_p()
                    sav = ctypes.c_void_p()
                    try:
                        cvt = _vtbl(ctrl)
                        get_state = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))(cvt[3])
                        st = ctypes.c_int(0)
                        if get_state(ctrl, ctypes.byref(st)) != 0 or int(st.value) == 2:
                            continue
                        ctrl2 = _query_interface(ctrl, _IID_IAudioSessionControl2)
                        sav = _query_interface(ctrl, _IID_ISimpleAudioVolume)
                        if not ctrl2.value or not sav.value:
                            continue
                        c2vt = _vtbl(ctrl2)
                        is_sys = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(c2vt[15])
                        if is_sys(ctrl2) == 0:
                            continue
                        get_pid = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))(c2vt[14])
                        pid = wintypes.DWORD(0)
                        if get_pid(ctrl2, ctypes.byref(pid)) != 0 or not pid.value:
                            continue
                        exe_path = _pid_to_exe_path(pid.value)
                        grp, sub = _classify_session_group(exe_path)
                        if not grp:
                            continue
                        callback(grp, sub, int(st.value) == 1, sav)
                    finally:
                        _com_release(sav)
                        _com_release(ctrl2)
                        _com_release(ctrl)
            finally:
                _com_release(senum_ptr)
        finally:
            _com_release(mgr_ptr)
    finally:
        _com_release(dev_ptr)


def list_app_audio_sessions():
    """Agrupa sessoes de audio ativas/inativas em spotify, discord, jogo e navegador."""
    groups = {}

    def _collect(grp, sub, is_active, sav):
        svt = _vtbl(sav)
        get_vol = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(svt[4])
        get_mute = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(svt[6])
        lvl = ctypes.c_float(1.0)
        mut = wintypes.BOOL(0)
        if get_vol(sav, ctypes.byref(lvl)) != 0 or get_mute(sav, ctypes.byref(mut)) != 0:
            return
        entry = groups.setdefault(grp, {"group": grp, "subtitle": sub, "sessions": []})
        if is_active and sub:
            entry["subtitle"] = sub
        entry["sessions"].append({
            "active": is_active,
            "volume": max(0, min(100, round(float(lvl.value) * 100.0))),
            "muted": bool(mut.value),
        })

    try:
        _with_enumerator(lambda ep: _iter_audio_sessions(ep, _collect))
    except Exception:
        return []

    out = []
    for gkey, info in groups.items():
        sess = info["sessions"]
        active_s = [s for s in sess if s["active"]]
        ref = active_s if active_s else sess
        avg_vol = round(sum(s["volume"] for s in ref) / max(1, len(ref)))
        out.append({
            "group": gkey,
            "subtitle": info["subtitle"],
            "active": bool(active_s),
            "volume": avg_vol,
            "muted": all(s["muted"] for s in ref),
        })
    return out


def set_app_group_audio(group_key, volume=None, muted=None):
    """Aplica volume (0..100) e/ou mudo em todas as sessoes do grupo e le de volta o estado real."""
    applied = []

    def _apply(grp, sub, is_active, sav):
        if grp != group_key:
            return
        svt = _vtbl(sav)
        if volume is not None:
            set_vol = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)(svt[3])
            set_vol(sav, ctypes.c_float(float(volume) / 100.0), None)
        if muted is not None:
            set_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)(svt[5])
            set_m(sav, wintypes.BOOL(1 if muted else 0), None)
        get_vol = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(svt[4])
        get_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(svt[6])
        lvl = ctypes.c_float(0.0)
        m_val = wintypes.BOOL(0)
        if get_vol(sav, ctypes.byref(lvl)) == 0 and get_m(sav, ctypes.byref(m_val)) == 0:
            applied.append({
                "active": is_active,
                "volume": max(0, min(100, round(float(lvl.value) * 100.0))),
                "muted": bool(m_val.value),
            })

    try:
        _with_enumerator(lambda ep: _iter_audio_sessions(ep, _apply))
    except Exception as exc:
        return False, str(exc), None

    if not applied:
        return False, "nenhuma sessao de audio aberta para esse aplicativo", None
    ref = [s for s in applied if s["active"]] or applied
    return True, "ok", {
        "app": group_key,
        "volume": round(sum(s["volume"] for s in ref) / len(ref)),
        "mudo": all(s["muted"] for s in ref),
    }


def _query_capture_endpoints(enum_ptr):
    evt = _vtbl(enum_ptr)
    get_def = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
    )(evt[4])
    by_id = {}
    for role in (0, 1, 2):  # eConsole, eMultimedia, eCommunications
        dp = ctypes.c_void_p()
        if get_def(enum_ptr, 1, role, ctypes.byref(dp)) == 0 and dp.value:
            rid = _device_get_id(dp)
            if not rid:
                _com_release(dp)
                continue
            if rid in by_id:
                by_id[rid]["roles"].append(role)
                _com_release(dp)
            else:
                by_id[rid] = {
                    "raw_id": rid,
                    "name": _device_friendly_name(dp) or "Microfone",
                    "roles": [role],
                    "ptr": dp,
                }
    return list(by_id.values())


def get_mic_mute_state():
    """Le estado real de mudo de TODOS os microfones padrao (eConsole/eMultimedia/eCommunications)."""
    try:
        def _work(enum_ptr):
            caps = _query_capture_endpoints(enum_ptr)
            if not caps:
                return {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}
            results = []
            try:
                for c in caps:
                    dp = c["ptr"]
                    dvt = _vtbl(dp)
                    activate = ctypes.WINFUNCTYPE(
                        ctypes.c_long,
                        ctypes.c_void_p,
                        ctypes.POINTER(_GUID),
                        wintypes.DWORD,
                        ctypes.c_void_p,
                        ctypes.POINTER(ctypes.c_void_p),
                    )(dvt[3])
                    vp = ctypes.c_void_p()
                    if activate(dp, ctypes.byref(_IID_IAudioEndpointVolume), _CLSCTX_ALL, None, ctypes.byref(vp)) != 0 or not vp.value:
                        continue
                    try:
                        vvt = _vtbl(vp)
                        get_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vvt[15])
                        mv = wintypes.BOOL(0)
                        if get_m(vp, ctypes.byref(mv)) == 0:
                            results.append({"nome": c["name"], "mutado": bool(mv.value)})
                    finally:
                        _com_release(vp)
            finally:
                for c in caps:
                    _com_release(c["ptr"])

            if not results:
                return {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}
            all_muted = all(r["mutado"] for r in results)
            return {
                "disponivel": True,
                "state_confirmed": True,
                "mutado": all_muted,
                "dispositivos": results,
            }

        return _with_enumerator(_work)
    except Exception:
        return {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}


def set_mic_mute_state(muted=None):
    """Muta/desmuta (ou alterna se None) TODOS os microfones padrao e confirma via GetMute."""
    try:
        def _work(enum_ptr):
            caps = _query_capture_endpoints(enum_ptr)
            if not caps:
                return False, {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}, "nenhum microfone ativo no Windows"

            eps = []
            try:
                for c in caps:
                    dp = c["ptr"]
                    dvt = _vtbl(dp)
                    activate = ctypes.WINFUNCTYPE(
                        ctypes.c_long,
                        ctypes.c_void_p,
                        ctypes.POINTER(_GUID),
                        wintypes.DWORD,
                        ctypes.c_void_p,
                        ctypes.POINTER(ctypes.c_void_p),
                    )(dvt[3])
                    vp = ctypes.c_void_p()
                    if activate(dp, ctypes.byref(_IID_IAudioEndpointVolume), _CLSCTX_ALL, None, ctypes.byref(vp)) != 0 or not vp.value:
                        continue
                    eps.append((c["name"], vp))

                if not eps:
                    return False, {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}, "nao consegui controlar nenhum microfone"

                if muted is None:
                    cur_states = []
                    for _, vp in eps:
                        get_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(_vtbl(vp)[15])
                        mv = wintypes.BOOL(0)
                        if get_m(vp, ctypes.byref(mv)) == 0:
                            cur_states.append(bool(mv.value))
                    target_mute = not (bool(cur_states) and all(cur_states))
                else:
                    target_mute = bool(muted)

                verified = []
                all_ok = True
                for name, vp in eps:
                    vvt = _vtbl(vp)
                    set_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)(vvt[14])
                    get_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vvt[15])
                    hr = set_m(vp, wintypes.BOOL(1 if target_mute else 0), None)
                    mv = wintypes.BOOL(0)
                    hr2 = -1
                    actual = None
                    # Endpoints Bluetooth HFP podem levar dezenas de ms para refletir SetMute no GetMute
                    for attempt in range(6):
                        hr2 = get_m(vp, ctypes.byref(mv))
                        if hr2 == 0:
                            actual = bool(mv.value)
                            if actual == target_mute:
                                break
                        if attempt < 5:
                            time.sleep(0.05)
                    if hr != 0 or hr2 != 0:
                        all_ok = False
                        continue
                    if actual != target_mute:
                        all_ok = False
                    verified.append({"nome": name, "mutado": actual})

                if not verified:
                    return False, {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}, "falha ao confirmar o estado do microfone"
                final_muted = all(v["mutado"] for v in verified)
                state = {
                    "disponivel": True,
                    "state_confirmed": all_ok,
                    "mutado": final_muted if all_ok else None,
                    "dispositivos": verified,
                }
                if not all_ok:
                    return False, state, "nao consegui confirmar o mudo em todos os microfones"
                return True, state, ("Microfone mutado (confirmado no Windows)." if final_muted else "Microfone aberto (confirmado no Windows).")
            finally:
                for _, vp in eps:
                    _com_release(vp)
                for c in caps:
                    _com_release(c["ptr"])

        return _with_enumerator(_work)
    except Exception as exc:
        return False, {"disponivel": False, "state_confirmed": False, "mutado": None, "dispositivos": []}, str(exc)


def find_equalizer_apo_config_dir():
    """Le HKLM\\SOFTWARE\\EqualizerAPO\\ConfigPath via winreg (fallback %PROGRAMFILES%\\EqualizerAPO\\config)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO") as key:
            val, _ = winreg.QueryValueEx(key, "ConfigPath")
            if isinstance(val, str) and val.strip():
                return Path(val.strip())
    except Exception:
        pass
    return Path(os.path.expandvars(r"%PROGRAMFILES%\EqualizerAPO\config"))
