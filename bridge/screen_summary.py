"""Resumo da tela com OCR nativo do Windows + IA local opcional (somente 127.0.0.1).

Zero servicos externos, zero redirecionamentos HTTP, zero proxy.
Quando nao ha Ollama ou LM Studio rodando em 127.0.0.1, retorna somente o texto OCR
extraido localmente com aviso honesto.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import subprocess
import tempfile
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL_EXE = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
ALLOWED_LOCAL_PORTS = {
    "ollama": 11434,
    "lmstudio": 1234,
}
MAX_OCR_CHARS = 12000


def validate_local_llm_target(provider: str, port: int | None = None) -> tuple[bool, str, int]:
    prov = str(provider or "").strip().lower()
    if prov not in ALLOWED_LOCAL_PORTS:
        return False, "Provedor local invalido. Use ollama ou lmstudio.", 0
    expected = ALLOWED_LOCAL_PORTS[prov]
    use_port = expected if port is None else port
    if not isinstance(use_port, int) or isinstance(use_port, bool) or use_port != expected:
        return False, f"Por seguranca, {prov} deve usar exclusivamente 127.0.0.1:{expected}.", 0
    return True, "", use_port


def _loopback_get_json(port: int, path: str, timeout: float = 1.2) -> dict | None:
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{int(port)}"})
        resp = conn.getresponse()
        if 300 <= resp.status < 400 or resp.status != 200:
            return None
        return json.loads(resp.read(128 * 1024).decode("utf-8", errors="replace"))
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _loopback_post_json(port: int, path: str, body: dict, timeout: float = 25.0) -> dict | None:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        conn.request(
            "POST",
            path,
            body=raw,
            headers={"Host": f"127.0.0.1:{int(port)}", "Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        if 300 <= resp.status < 400 or resp.status != 200:
            return None
        return json.loads(resp.read(256 * 1024).decode("utf-8", errors="replace"))
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def probe_local_ai_status() -> dict:
    """Verifica Ollama (127.0.0.1:11434) e LM Studio (127.0.0.1:1234) em loopback."""
    ollama_models: list[str] = []
    om = _loopback_get_json(11434, "/api/tags", timeout=0.9)
    if isinstance(om, dict):
        for m in om.get("models") or []:
            if isinstance(m, dict) and m.get("name"):
                ollama_models.append(str(m["name"])[:64])

    lm_models: list[str] = []
    lm = _loopback_get_json(1234, "/v1/models", timeout=0.9)
    if isinstance(lm, dict):
        for m in lm.get("data") or []:
            if isinstance(m, dict) and m.get("id"):
                lm_models.append(str(m["id"])[:64])

    available = bool(ollama_models or lm_models)
    provider = "ollama" if ollama_models else ("lmstudio" if lm_models else None)
    return {
        "ok": True,
        "ia_local_disponivel": available,
        "provedor_ativo": provider,
        "ollama": {"ativo": bool(ollama_models), "modelos": ollama_models[:10]},
        "lmstudio": {"ativo": bool(lm_models), "modelos": lm_models[:10]},
        "ocr_nativo": os.name == "nt",
        "nota": (
            f"Modelo local pronto em 127.0.0.1 ({provider})."
            if available
            else "Nenhum modelo local (Ollama ou LM Studio) encontrado em 127.0.0.1. O painel extrai texto puro com OCR nativo do Windows."
        ),
    }


def extract_ocr_from_png_win32(png_bytes: bytes) -> tuple[bool, str, str]:
    """Executa Windows.Media.Ocr nativo sobre arquivo PNG temporario (apagado no finally)."""
    if os.name != "nt":
        return False, "", "OCR nativo disponivel apenas no Windows."
    tmp = tempfile.NamedTemporaryFile(prefix="chu_ocr_", suffix=".png", delete=False)
    tmp_path = Path(tmp.name)
    try:
        tmp.write(png_bytes)
        tmp.close()
        safe_p = str(tmp_path).replace("'", "''")
        ps = rf"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($op, $type) {{
  $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
  $t.Wait(-1) | Out-Null
  return $t.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_p}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $eng) {{ exit 2 }}
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
Write-Output $res.Text
$stream.Dispose()
"""
        enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        proc = subprocess.run(
            [POWERSHELL_EXE, "-NoProfile", "-EncodedCommand", enc],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            return False, "", "Nao foi possivel extrair texto da tela agora (verifique o idioma de OCR do Windows)."
        txt = (proc.stdout or "").strip()[:MAX_OCR_CHARS]
        return True, txt, ""
    except subprocess.TimeoutExpired:
        return False, "", "A leitura OCR da tela demorou demais."
    except Exception:
        return False, "", "Falha ao executar OCR nativo do Windows."
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def summarize_text_local(ocr_text: str, action: str = "resumo", preferred_provider: str | None = None, preferred_model: str | None = None) -> dict:
    """Resume/traduz/organiza usando exclusivamente modelo local em 127.0.0.1."""
    clean_text = str(ocr_text or "").strip()[:MAX_OCR_CHARS]
    if not clean_text:
        return {
            "ok": True,
            "mode": "ocr_only",
            "local_llm_available": False,
            "ocr_text": "",
            "summary": None,
            "message": "Nenhum texto legivel foi detectado na tela.",
        }

    status = probe_local_ai_status()
    if not status["ia_local_disponivel"]:
        return {
            "ok": True,
            "mode": "ocr_only",
            "local_llm_available": False,
            "ocr_text": clean_text,
            "lines_count": len(clean_text.splitlines()),
            "summary": None,
            "message": "Nenhum modelo local (Ollama ou LM Studio em 127.0.0.1) está rodando. Exibindo o texto extraído via OCR nativo do Windows.",
        }

    prov = preferred_provider if preferred_provider in ("ollama", "lmstudio") and status[preferred_provider]["ativo"] else status["provedor_ativo"]
    models = status[prov]["modelos"]
    model = preferred_model if preferred_model in models else models[0]
    prompt_map = {
        "resumo": "Resuma de forma objetiva em topicos curtos em portugues do Brasil o texto extraido da tela:\n\n",
        "traduzir": "Traduza para portugues do Brasil de forma natural e clara o texto abaixo:\n\n",
        "organizar": "Organize os principais pontos e acoes do texto abaixo em lista simples em portugues:\n\n",
    }
    prompt = prompt_map.get(action, prompt_map["resumo"]) + clean_text[:6000]

    summary = None
    if prov == "ollama":
        r = _loopback_post_json(11434, "/api/generate", {"model": model, "prompt": prompt, "stream": False}, timeout=30.0)
        if isinstance(r, dict) and r.get("response"):
            summary = str(r["response"]).strip()[:4000]
    else:
        r = _loopback_post_json(
            1234,
            "/v1/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
            timeout=30.0,
        )
        if isinstance(r, dict):
            ch = r.get("choices") or []
            if ch and isinstance(ch[0], dict):
                summary = str((ch[0].get("message") or {}).get("content") or "").strip()[:4000]

    if not summary:
        return {
            "ok": True,
            "mode": "ocr_only",
            "local_llm_available": True,
            "ocr_text": clean_text,
            "summary": None,
            "message": "O modelo local nao respondeu a tempo. Mostrando o texto extraido via OCR.",
        }
    return {
        "ok": True,
        "mode": "local_ai",
        "provedor": prov,
        "modelo": model,
        "local_llm_available": True,
        "ocr_text": clean_text,
        "summary": summary,
        "message": f"Resumo gerado localmente ({prov} · {model}). Nada saiu do notebook.",
    }
