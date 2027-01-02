"""Salvar e restaurar layout de janelas principais sem fechar nenhum aplicativo.

100% Python stdlib + ctypes Win32 (carregado sob demanda para testes multiplataforma).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

MAX_LAYOUTS = 12
_LAYOUT_ID_RE = re.compile(r"^lay_[0-9a-f]{12}$")
_SAFE_LABEL_RE = re.compile(r"^[\w À-ÿ.\-()]{1,40}$")
_IGNORED_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


def clamp_rect_to_work_area(rect: dict, work_area: dict) -> dict:
    """Ajusta um retangulo para caber dentro da area util do monitor sem sair da tela."""
    wl = int(work_area["left"])
    wt = int(work_area["top"])
    wr = int(work_area["right"])
    wb = int(work_area["bottom"])
    mw = max(200, wr - wl)
    mh = max(150, wb - wt)
    rw = max(200, min(int(rect["right"]) - int(rect["left"]), mw))
    rh = max(150, min(int(rect["bottom"]) - int(rect["top"]), mh))
    rl = max(wl, min(int(rect["left"]), wr - rw))
    rt = max(wt, min(int(rect["top"]), wb - rh))
    return {"left": rl, "top": rt, "right": rl + rw, "bottom": rt + rh}


def plan_window_restore(saved_windows: list[dict], live_windows: list[dict], current_monitors: list[dict], fallback_primary: bool = True) -> dict:
    """Funcao pura que calcula o plano de restauracao (testavel em qualquer SO)."""
    mon_by_dev = {m["device"]: m for m in current_monitors if m.get("device")}
    primary = next((m for m in current_monitors if m.get("primary")), current_monitors[0] if current_monitors else None)

    # Indexa janelas vivas por (exe_lower, class_name) em ordem
    pool: dict[tuple[str, str], list[dict]] = {}
    for lw in live_windows:
        key = (str(lw.get("exe_name", "")).lower(), str(lw.get("class_name", "")))
        pool.setdefault(key, []).append(lw)

    actions = []
    apps_not_open = []
    disconnected_monitors = set()
    used_hwnds = set()

    for sw in saved_windows:
        exe = str(sw.get("exe_name", "")).lower()
        cls = str(sw.get("class_name", ""))
        slot = int(sw.get("slot_idx", 0))
        cands = [w for w in pool.get((exe, cls), []) if w.get("hwnd") not in used_hwnds]
        if not cands:
            cands = [w for k, lst in pool.items() if k[0] == exe for w in lst if w.get("hwnd") not in used_hwnds]
        if not cands:
            label = sw.get("exe_name") or "App"
            if label not in apps_not_open:
                apps_not_open.append(label)
            continue
        target_win = cands[slot] if slot < len(cands) else cands[0]
        used_hwnds.add(target_win.get("hwnd"))

        saved_dev = str(sw.get("monitor_device", ""))
        target_mon = mon_by_dev.get(saved_dev)
        retargeted = False
        if not target_mon:
            disconnected_monitors.add(saved_dev or "monitor_secundario")
            if fallback_primary and primary:
                target_mon = primary
                retargeted = True
            else:
                continue

        work = target_mon.get("work_area") or {
            "left": target_mon.get("left", 0),
            "top": target_mon.get("top", 0),
            "right": target_mon.get("right", 1920),
            "bottom": target_mon.get("bottom", 1040),
        }
        rect = sw.get("normal_rect") or {"left": 80, "top": 80, "right": 1280, "bottom": 800}
        if retargeted:
            rect = clamp_rect_to_work_area(rect, work)
        else:
            rect = clamp_rect_to_work_area(rect, work)

        actions.append({
            "hwnd": target_win["hwnd"],
            "exe_name": sw.get("exe_name"),
            "rect": rect,
            "show_cmd": int(sw.get("show_cmd", 1)),
            "retargeted_to_primary": retargeted,
        })

    return {
        "actions": actions,
        "apps_not_open": apps_not_open,
        "disconnected_monitors": sorted(disconnected_monitors),
    }


def _enum_live_windows_win32(ignored_hwnds: set[int] | None = None) -> list[dict]:
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class _WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", _POINT),
            ("ptMaxPosition", _POINT),
            ("rcNormalPosition", _RECT),
        ]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    DWMWA_CLOAKED = 14
    WS_EX_TOOLWINDOW = 0x00000080
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    skip = ignored_hwnds or set()
    results: list[dict] = []
    slot_counts: dict[tuple[str, str], int] = {}

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lp):
        ih = int(hwnd)
        if ih in skip:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        ex_style = user32.GetWindowLongW(hwnd, -20)
        if ex_style & WS_EX_TOOLWINDOW:
            return True
        cloaked = wintypes.DWORD(0)
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            return True
        tlen = user32.GetWindowTextLengthW(hwnd)
        if tlen <= 0:
            return True
        cbuf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cbuf, 128)
        cls_name = cbuf.value
        if cls_name in _IGNORED_CLASSES:
            return True
        rc = _RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return True
        if (rc.right - rc.left) < 120 or (rc.bottom - rc.top) < 80:
            return True

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_name = ""
        if pid.value:
            hp = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if hp:
                try:
                    pbuf = ctypes.create_unicode_buffer(512)
                    sz = wintypes.DWORD(512)
                    if kernel32.QueryFullProcessImageNameW(hp, 0, pbuf, ctypes.byref(sz)):
                        exe_name = Path(pbuf.value).name
                finally:
                    kernel32.CloseHandle(hp)
        if not exe_name:
            return True

        wp = _WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return True

        hm = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        dev = ""
        if hm:
            mi = _MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
                dev = mi.szDevice

        key = (exe_name.lower(), cls_name)
        slot_idx = slot_counts.get(key, 0)
        slot_counts[key] = slot_idx + 1
        results.append({
            "hwnd": ih,
            "exe_name": exe_name,
            "class_name": cls_name,
            "slot_idx": slot_idx,
            "show_cmd": int(wp.showCmd),
            "monitor_device": dev,
            "normal_rect": {
                "left": int(rc.left),
                "top": int(rc.top),
                "right": int(rc.right),
                "bottom": int(rc.bottom),
            },
        })
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return results


def _apply_window_action_win32(action: dict) -> bool:
    if os.name != "nt":
        return True
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = ctypes.c_void_p(int(action["hwnd"]))
    if not user32.IsWindow(hwnd):
        return False
    SW_RESTORE = 9
    SW_MAXIMIZE = 3
    SW_SHOWMINNOACTIVE = 7
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010

    rc = action["rect"]
    w = max(200, int(rc["right"]) - int(rc["left"]))
    h = max(150, int(rc["bottom"]) - int(rc["top"]))
    user32.ShowWindow(hwnd, SW_RESTORE)
    # Dupla chamada garante ajuste correto quando salta entre monitores com DPI diferente
    user32.SetWindowPos(hwnd, None, int(rc["left"]), int(rc["top"]), w, h, SWP_NOZORDER | SWP_NOACTIVATE)
    user32.SetWindowPos(hwnd, None, int(rc["left"]), int(rc["top"]), w, h, SWP_NOZORDER | SWP_NOACTIVATE)
    sc = int(action.get("show_cmd", 1))
    if sc == SW_MAXIMIZE:
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
    elif sc == 2:  # SW_SHOWMINIMIZED
        user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)
    return True


class WindowLayoutManager:
    def __init__(
        self,
        store_path: Path,
        get_monitors_fn,
        enum_windows_fn=None,
        apply_action_fn=None,
        ignored_hwnds_fn=None,
    ):
        self.store_path = Path(store_path)
        self._get_monitors = get_monitors_fn
        self._enum_windows = enum_windows_fn or (lambda: _enum_live_windows_win32(ignored_hwnds_fn() if ignored_hwnds_fn else set()))
        self._apply_action = apply_action_fn or _apply_window_action_win32
        self._lock = threading.Lock()
        self._layouts: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        if not self.store_path.is_file():
            return {}
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8-sig"))
            items = raw.get("layouts", {}) if isinstance(raw, dict) else {}
            return items if isinstance(items, dict) else {}
        except Exception:
            return {}

    def _save_disk(self) -> None:
        _atomic_write(self.store_path, {"layouts": self._layouts})

    def list_layouts(self) -> dict:
        with self._lock:
            out = []
            for lid, rec in self._layouts.items():
                apps = sorted({w.get("exe_name", "") for w in rec.get("windows", []) if w.get("exe_name")})
                out.append({
                    "id": lid,
                    "nome": rec.get("nome", lid),
                    "janelas_count": len(rec.get("windows", [])),
                    "monitores_count": len(rec.get("monitors", [])),
                    "apps": apps[:8],
                    "salvo_em": rec.get("salvo_em", ""),
                })
        return {"ok": True, "layouts": out}

    def save_layout(self, nome: str, layout_id: str | None = None) -> tuple[int, dict]:
        clean = str(nome or "").strip()
        if not _SAFE_LABEL_RE.fullmatch(clean):
            return 400, {"ok": False, "error": "Use um nome simples (1 a 40 caracteres) para o layout."}
        wins = self._enum_windows() or []
        if not wins:
            return 400, {"ok": False, "error": "Nenhuma janela aberta visivel para salvar agora."}
        mons = self._get_monitors() or []
        # Remove titulos de janela: guarda somente exe/classe/slot/posicao/monitor
        clean_wins = [
            {
                "exe_name": w["exe_name"],
                "class_name": w["class_name"],
                "slot_idx": int(w.get("slot_idx", 0)),
                "show_cmd": int(w.get("show_cmd", 1)),
                "monitor_device": str(w.get("monitor_device", "")),
                "normal_rect": dict(w["normal_rect"]),
            }
            for w in wins[:40]
        ]
        with self._lock:
            if layout_id and _LAYOUT_ID_RE.fullmatch(layout_id) and layout_id in self._layouts:
                lid = layout_id
            else:
                if len(self._layouts) >= MAX_LAYOUTS:
                    return 400, {"ok": False, "error": f"Limite de {MAX_LAYOUTS} layouts atingido. Exclua um antigo primeiro."}
                lid = "lay_" + secrets.token_hex(6)
            self._layouts[lid] = {
                "nome": clean,
                "windows": clean_wins,
                "monitors": [{"device": m.get("device"), "primary": bool(m.get("primary"))} for m in mons],
                "salvo_em": time.strftime("%Y-%m-%d %H:%M"),
            }
            self._save_disk()
        return 200, {
            "ok": True,
            "id": lid,
            "nome": clean,
            "janelas_count": len(clean_wins),
            "message": f"Layout '{clean}' salvo com {len(clean_wins)} janelas.",
        }

    def restore_layout(self, layout_id: str, fallback_primary: bool = True) -> tuple[int, dict]:
        lid = str(layout_id or "").strip()
        if not _LAYOUT_ID_RE.fullmatch(lid):
            return 400, {"ok": False, "error": "Identificador de layout invalido."}
        with self._lock:
            rec = self._layouts.get(lid)
        if not rec:
            return 404, {"ok": False, "error": "Layout nao encontrado."}
        live = self._enum_windows() or []
        mons = self._get_monitors() or []
        plan = plan_window_restore(rec.get("windows", []), live, mons, fallback_primary=bool(fallback_primary))

        applied = 0
        failed_apps = []
        for act in plan["actions"]:
            try:
                if self._apply_action(act):
                    applied += 1
                else:
                    failed_apps.append(act.get("exe_name") or "App")
            except Exception:
                failed_apps.append(act.get("exe_name") or "App")

        parts = [f"{applied} janela(s) restaurada(s)."]
        if plan["apps_not_open"]:
            parts.append("Não estavam abertos: " + ", ".join(plan["apps_not_open"][:5]) + ".")
        if plan["disconnected_monitors"]:
            parts.append("Um monitor do layout não estava conectado; as janelas foram ajustadas na tela principal.")
        if failed_apps:
            parts.append("Não consegui mover: " + ", ".join(sorted(set(failed_apps))[:5]) + ".")

        return 200, {
            "ok": True,
            "nome": rec.get("nome"),
            "reposicionadas": applied,
            "apps_nao_abertos": plan["apps_not_open"],
            "monitores_desconectados": plan["disconnected_monitors"],
            "falharam": sorted(set(failed_apps)),
            "message": " ".join(parts),
        }

    def delete_layout(self, layout_id: str) -> tuple[int, dict]:
        lid = str(layout_id or "").strip()
        if not _LAYOUT_ID_RE.fullmatch(lid):
            return 400, {"ok": False, "error": "Identificador de layout invalido."}
        with self._lock:
            rec = self._layouts.pop(lid, None)
            if not rec:
                return 404, {"ok": False, "error": "Layout nao encontrado."}
            self._save_disk()
        return 200, {"ok": True, "message": f"Layout '{rec.get('nome')}' removido."}
