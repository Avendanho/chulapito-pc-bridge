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
