"""Controle DDC/CI exclusivamente para o monitor externo (brilho, contraste e standby/ligar).

Regras estritas:
- NUNCA altera o monitor interno/primario.
- NUNCA envia VCP 0x60 (troca de entrada HDMI — o switch Anker e fisico/manual).
- Se o monitor ou switch HDMI recusar DDC/CI, retorna aviso honesto sem falhar.
"""

from __future__ import annotations

import os
import threading
import time

VCP_BRIGHTNESS = 0x10
VCP_CONTRAST = 0x12
VCP_POWER_MODE = 0xD6
VCP_INPUT_SOURCE_FORBIDDEN = 0x60
ALLOWED_VCP_CODES = frozenset({VCP_BRIGHTNESS, VCP_CONTRAST, VCP_POWER_MODE})
POWER_ON = 1
POWER_STANDBY = 4
MIN_WRITE_INTERVAL_SEC = 0.15


def assert_vcp_allowed(vcp_code: int) -> None:
    if vcp_code == VCP_INPUT_SOURCE_FORBIDDEN:
        raise ValueError("Troca de entrada HDMI (VCP 0x60) e proibida. Use o botao fisico do switch Anker.")
    if vcp_code not in ALLOWED_VCP_CODES:
        raise ValueError(f"Codigo VCP nao permitido: 0x{vcp_code:02X}")


def _win32_ddc_probe(target_device: str) -> dict:
    if os.name != "nt":
        return {"supported": False, "reason": "Disponivel apenas no Windows.", "brightness": None, "contrast": None, "power": None}
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    class _PHYSICAL_MONITOR(ctypes.Structure):
        _fields_ = [("hPhysicalMonitor", wintypes.HANDLE), ("szPhysicalMonitorDescription", wintypes.WCHAR * 128)]

    found = {"supported": False, "desc": "", "brightness": None, "contrast": None, "power": None, "reason": ""}
    WNDENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM)

    def cb(hm, _hdc, _lpr, _lp):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
            return True
        if mi.szDevice != target_device:
            return True
        if mi.dwFlags & 1:  # MONITORINFOF_PRIMARY safety guard
            found["reason"] = "Monitor primario/interno nao pode ser alterado via DDC/CI."
            return False
        cnt = wintypes.DWORD(0)
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hm, ctypes.byref(cnt)) or cnt.value == 0:
            found["reason"] = "Monitor externo nao expos interface fisica DDC/CI."
            return False
        arr = (_PHYSICAL_MONITOR * cnt.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hm, cnt.value, arr):
            found["reason"] = "Nao consegui abrir o controle DDC/CI deste monitor."
            return False
        try:
            pm = arr[0]
            found["desc"] = pm.szPhysicalMonitorDescription
            bmin, bcur, bmax = wintypes.DWORD(0), wintypes.DWORD(0), wintypes.DWORD(0)
            if dxva2.GetMonitorBrightness(pm.hPhysicalMonitor, ctypes.byref(bmin), ctypes.byref(bcur), ctypes.byref(bmax)):
                found["brightness"] = {"min": int(bmin.value), "cur": int(bcur.value), "max": int(bmax.value)}
                found["supported"] = True
            cmin, ccur, cmax = wintypes.DWORD(0), wintypes.DWORD(0), wintypes.DWORD(0)
            if dxva2.GetMonitorContrast(pm.hPhysicalMonitor, ctypes.byref(cmin), ctypes.byref(ccur), ctypes.byref(cmax)):
                found["contrast"] = {"min": int(cmin.value), "cur": int(ccur.value), "max": int(cmax.value)}
                found["supported"] = True
            vt, pcur, pmax = wintypes.DWORD(0), wintypes.DWORD(0), wintypes.DWORD(0)
            if dxva2.GetVCPFeatureAndVCPFeatureReply(pm.hPhysicalMonitor, ctypes.c_byte(VCP_POWER_MODE), ctypes.byref(vt), ctypes.byref(pcur), ctypes.byref(pmax)):
                found["power"] = int(pcur.value)
                found["supported"] = True
            if not found["supported"]:
                found["reason"] = (
                    "O monitor externo nao aceitou comandos DDC/CI pelo cabo de video "
                    "(comum em switches HDMI ou quando DDC/CI esta desligado no menu do monitor)."
                )
        finally:
            dxva2.DestroyPhysicalMonitors(cnt.value, arr)
        return False

    user32.EnumDisplayMonitors(0, 0, WNDENUM(cb), 0)
    return found


def _win32_ddc_write(target_device: str, vcp_code: int, value: int) -> tuple[bool, str]:
    assert_vcp_allowed(vcp_code)
    if os.name != "nt":
        return False, "Disponivel apenas no Windows."
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    class _PHYSICAL_MONITOR(ctypes.Structure):
        _fields_ = [("hPhysicalMonitor", wintypes.HANDLE), ("szPhysicalMonitorDescription", wintypes.WCHAR * 128)]

    outcome = {"ok": False, "err": "Monitor externo nao encontrado."}
    WNDENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM)

    def cb(hm, _hdc, _lpr, _lp):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hm, ctypes.byref(mi)) or mi.szDevice != target_device:
            return True
        if mi.dwFlags & 1:
            outcome["err"] = "Bloqueado: nunca alteramos o monitor interno/primario via DDC/CI."
            return False
        cnt = wintypes.DWORD(0)
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hm, ctypes.byref(cnt)) or cnt.value == 0:
            outcome["err"] = "Monitor externo nao aceita comandos DDC/CI neste cabo."
            return False
        arr = (_PHYSICAL_MONITOR * cnt.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hm, cnt.value, arr):
            outcome["err"] = "Nao foi possivel abrir o monitor externo."
            return False
        try:
            hm_phys = arr[0].hPhysicalMonitor
            if vcp_code == VCP_BRIGHTNESS:
                ok = bool(dxva2.SetMonitorBrightness(hm_phys, wintypes.DWORD(value)))
            elif vcp_code == VCP_CONTRAST:
                ok = bool(dxva2.SetMonitorContrast(hm_phys, wintypes.DWORD(value)))
            else:
                ok = bool(dxva2.SetVCPFeature(hm_phys, ctypes.c_byte(vcp_code), wintypes.DWORD(value)))
            if ok:
                outcome["ok"] = True
                outcome["err"] = ""
            else:
                outcome["err"] = "O monitor recusou o comando DDC/CI (pode estar no switch HDMI ou com DDC/CI desativado)."
        finally:
            dxva2.DestroyPhysicalMonitors(cnt.value, arr)
        return False

    user32.EnumDisplayMonitors(0, 0, WNDENUM(cb), 0)
    return outcome["ok"], outcome["err"]


class ExternalMonitorController:
    def __init__(self, get_monitors_fn, probe_fn=None, write_fn=None, clock_fn=None):
        self._get_monitors = get_monitors_fn
        self._probe_fn = probe_fn or _win32_ddc_probe
        self._write_fn = write_fn or _win32_ddc_write
        self._clock = clock_fn or time.monotonic
        self._lock = threading.Lock()
        self._last_write_t = 0.0
        self._saved: dict | None = None

    def _find_secondary(self) -> dict | None:
        mons = self._get_monitors() or []
        return next((m for m in mons if not m.get("primary")), None)

    def _rate_limit(self) -> None:
        now = self._clock()
        wait = MIN_WRITE_INTERVAL_SEC - (now - self._last_write_t)
        if wait > 0:
            time.sleep(wait)
        self._last_write_t = self._clock()

    def get_status(self) -> dict:
        sec = self._find_secondary()
        if not sec:
            return {
                "ok": True,
                "presente": False,
                "supported": False,
                "reason": "Nenhum monitor externo conectado agora.",
                "brightness": None,
                "contrast": None,
                "power": None,
                "saved_restore": bool(self._saved),
            }
        dev = str(sec.get("device") or "")
        info = self._probe_fn(dev)
        return {
            "ok": True,
            "presente": True,
            "supported": bool(info.get("supported")),
            "nome": info.get("desc") or "Monitor externo",
            "resolution": sec.get("resolution") or "",
            "brightness": (info.get("brightness") or {}).get("cur") if isinstance(info.get("brightness"), dict) else None,
            "contrast": (info.get("contrast") or {}).get("cur") if isinstance(info.get("contrast"), dict) else None,
            "power": info.get("power"),
            "reason": info.get("reason") or "",
            "saved_restore": bool(self._saved),
        }

    def _snapshot_if_needed(self, dev: str) -> None:
        if self._saved is not None:
            return
        info = self._probe_fn(dev)
        if info.get("supported"):
            self._saved = {
                "device": dev,
                "brightness": (info.get("brightness") or {}).get("cur") if isinstance(info.get("brightness"), dict) else None,
                "contrast": (info.get("contrast") or {}).get("cur") if isinstance(info.get("contrast"), dict) else None,
                "power": info.get("power"),
            }

    def set_brightness(self, valor: int) -> tuple[int, dict]:
        if not isinstance(valor, int) or isinstance(valor, bool) or not (0 <= valor <= 100):
            return 400, {"ok": False, "error": "O brilho do monitor externo precisa ficar entre 0 e 100."}
        sec = self._find_secondary()
        if not sec:
            return 404, {"ok": False, "supported": False, "error": "Nenhum monitor externo conectado agora."}
        dev = str(sec.get("device") or "")
        with self._lock:
            self._snapshot_if_needed(dev)
            self._rate_limit()
            ok, err = self._write_fn(dev, VCP_BRIGHTNESS, valor)
        if not ok:
            return 200, {"ok": False, "supported": False, "error": err}
        return 200, {"ok": True, "supported": True, "brightness": valor, "message": f"Brilho do monitor externo ajustado para {valor}%."}

    def set_contrast(self, valor: int) -> tuple[int, dict]:
        if not isinstance(valor, int) or isinstance(valor, bool) or not (0 <= valor <= 100):
            return 400, {"ok": False, "error": "O contraste do monitor externo precisa ficar entre 0 e 100."}
        sec = self._find_secondary()
        if not sec:
            return 404, {"ok": False, "supported": False, "error": "Nenhum monitor externo conectado agora."}
        dev = str(sec.get("device") or "")
        with self._lock:
            self._snapshot_if_needed(dev)
            self._rate_limit()
            ok, err = self._write_fn(dev, VCP_CONTRAST, valor)
        if not ok:
            return 200, {"ok": False, "supported": False, "error": err}
        return 200, {"ok": True, "supported": True, "contrast": valor, "message": f"Contraste do monitor externo ajustado para {valor}%."}

    def set_power(self, acao: str) -> tuple[int, dict]:
        act = str(acao or "").strip().lower()
        if act not in ("ligar", "standby", "desligar"):
            return 400, {"ok": False, "error": "Acao de energia invalida. Use ligar ou standby."}
        val = POWER_ON if act == "ligar" else POWER_STANDBY
        sec = self._find_secondary()
        if not sec:
            return 404, {"ok": False, "supported": False, "error": "Nenhum monitor externo conectado agora."}
        dev = str(sec.get("device") or "")
        with self._lock:
            self._snapshot_if_needed(dev)
            self._rate_limit()
            ok, err = self._write_fn(dev, VCP_POWER_MODE, val)
        if not ok:
            return 200, {"ok": False, "supported": False, "error": err}
        msg = "Monitor externo religado." if act == "ligar" else "Monitor externo colocado em standby."
        return 200, {"ok": True, "supported": True, "power": act, "message": msg}

    def restore_saved(self) -> tuple[int, dict]:
        with self._lock:
            snap = self._saved
            self._saved = None
        if not snap:
            return 200, {"ok": True, "restored": False, "message": "Nenhum ajuste anterior do monitor externo para restaurar."}
        dev = snap["device"]
        restored = []
        if isinstance(snap.get("power"), int):
            self._rate_limit()
            if self._write_fn(dev, VCP_POWER_MODE, POWER_ON)[0]:
                restored.append("energia")
        if isinstance(snap.get("brightness"), int):
            self._rate_limit()
            if self._write_fn(dev, VCP_BRIGHTNESS, snap["brightness"])[0]:
                restored.append(f"brilho {snap['brightness']}%")
        if isinstance(snap.get("contrast"), int):
            self._rate_limit()
            if self._write_fn(dev, VCP_CONTRAST, snap["contrast"])[0]:
                restored.append(f"contraste {snap['contrast']}%")
        return 200, {
            "ok": True,
            "restored": bool(restored),
            "message": "Monitor externo restaurado: " + ", ".join(restored) if restored else "Nao foi possivel restaurar via DDC/CI.",
        }
