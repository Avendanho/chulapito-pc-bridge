"""Gatilhos opcionais de botao fisico barato (Bluetooth HID) e etiquetas NFC (#acao=).

Zero dependencia obrigatoria para quem nao possui botao.
Lista fechada de acoes seguras (nunca desligar, reiniciar, fechar app ou convidado).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from pathlib import Path

PHYSICAL_ALLOWED_ACTIONS = frozenset({
    "modo_cinema",
    "modo_estudo",
    "modo_jogo",
    "modo_ps5",
    "modo_voltar_pc",
    "midia_play_pause",
    "bloquear",
    "capturar_tela",
    "clipe_salvar",
})

_TRIGGER_ID_RE = re.compile(r"^nfc_[0-9a-f]{12}$")
_SAFE_LABEL_RE = re.compile(r"^[\w À-ÿ.\-()]{1,40}$")
MAX_TRIGGERS = 16


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


class PhysicalTriggerManager:
    def __init__(self, store_path: Path, run_command_fn=None):
        self.store_path = Path(store_path)
        self._run_command = run_command_fn
        self._lock = threading.Lock()
        self._triggers: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        if not self.store_path.is_file():
            return {}
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8-sig"))
            items = raw.get("gatilhos", {}) if isinstance(raw, dict) else {}
            return items if isinstance(items, dict) else {}
        except Exception:
            return {}

    def _save_disk(self) -> None:
        _atomic_write(self.store_path, {"gatilhos": self._triggers})

    def list_triggers(self) -> dict:
        with self._lock:
            items = [
                {
                    "id": tid,
                    "tipo": rec.get("tipo", "nfc"),
                    "rotulo": rec.get("rotulo", tid),
                    "comando": rec.get("comando", ""),
                    "hash_link": f"#acao={rec.get('comando', '')}",
                }
                for tid, rec in self._triggers.items()
            ]
        return {
            "ok": True,
            "opcional": True,
            "acoes_permitidas": sorted(PHYSICAL_ALLOWED_ACTIONS),
            "gatilhos": items,
        }

    def save_trigger(self, payload: dict | None = None) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "tipo", "rotulo", "comando"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos."}
        tipo = str(data.get("tipo", "nfc")).strip().lower()
        if tipo not in ("nfc", "bluetooth"):
            return 400, {"ok": False, "error": "Tipo deve ser nfc ou bluetooth."}
        rotulo = str(data.get("rotulo", "")).strip()
        if not _SAFE_LABEL_RE.fullmatch(rotulo):
            return 400, {"ok": False, "error": "Use um nome simples (1 a 40 caracteres)."}
        comando = str(data.get("comando", "")).strip()
        if comando not in PHYSICAL_ALLOWED_ACTIONS:
            return 400, {"ok": False, "error": "Acao nao permitida para botao fisico ou etiqueta NFC."}

        with self._lock:
            if len(self._triggers) >= MAX_TRIGGERS:
                return 400, {"ok": False, "error": f"Limite de {MAX_TRIGGERS} gatilhos atingido."}
            tid = "nfc_" + secrets.token_hex(6)
            self._triggers[tid] = {"tipo": tipo, "rotulo": rotulo, "comando": comando}
            self._save_disk()
        return 200, {
            "ok": True,
            "id": tid,
            "tipo": tipo,
            "rotulo": rotulo,
            "comando": comando,
            "hash_link": f"#acao={comando}",
            "message": f"Gatilho '{rotulo}' salvo.",
        }

    def delete_trigger(self, trigger_id: str) -> tuple[int, dict]:
        tid = str(trigger_id or "").strip()
        if not _TRIGGER_ID_RE.fullmatch(tid):
            return 400, {"ok": False, "error": "Identificador de gatilho invalido."}
        with self._lock:
            rec = self._triggers.pop(tid, None)
            if not rec:
                return 404, {"ok": False, "error": "Gatilho nao encontrado."}
            self._save_disk()
        return 200, {"ok": True, "message": "Gatilho removido."}

    def execute_trigger(self, trigger_id: str) -> tuple[int, dict]:
        tid = str(trigger_id or "").strip()
        if not _TRIGGER_ID_RE.fullmatch(tid):
            return 400, {"ok": False, "error": "Identificador de gatilho invalido."}
        with self._lock:
            rec = self._triggers.get(tid)
        if not rec:
            return 404, {"ok": False, "error": "Gatilho nao encontrado."}
        cmd = rec.get("comando", "")
        if cmd not in PHYSICAL_ALLOWED_ACTIONS:
            return 403, {"ok": False, "error": "Acao vinculada nao e mais permitida."}
        if not callable(self._run_command):
            return 500, {"ok": False, "error": "Executor indisponivel."}
        return self._run_command(cmd, payload_data={"command": cmd})
