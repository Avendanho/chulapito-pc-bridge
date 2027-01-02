"""Aba Viajante: validacao estrita HTTPS/anti-SSRF e leitura unica da aba ativa do Chrome.

NUNCA le o banco de historico, cookies ou sessoes do Chrome no disco.
"""

from __future__ import annotations

import base64
import ipaddress
import os
import re
import socket
import subprocess
import urllib.parse

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL_EXE = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
MAX_URL_LENGTH = 2048
_INCOGNITO_HINTS = ("anônima", "anonima", "incognito", "inprivate", "privada")
_BANNED_HOST_SUFFIXES = (".local", ".localhost", ".internal")
_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")


def validate_travel_url(raw_url: str, resolve_dns: bool = False) -> tuple[bool, str, str]:
    """Aceita somente URLs https:// publicas validas na porta 443, sem credenciais."""
    s = str(raw_url or "").strip()
    if not s or len(s) > MAX_URL_LENGTH:
        return False, "Link vazio ou muito longo.", ""
    if any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in s):
        return False, "Link contem caracteres invalidos.", ""
    parsed = urllib.parse.urlsplit(s)
    if parsed.scheme.lower() != "https":
        return False, "Somente links seguros que comecam com https:// sao permitidos.", ""
    if parsed.username or parsed.password:
        return False, "Links com usuario ou senha embutidos nao sao permitidos.", ""
    if parsed.port is not None and parsed.port != 443:
        return False, "Somente a porta padrao segura (443) e permitida.", ""
    host = (parsed.hostname or "").strip().lower()
    if not host or "." not in host:
        return False, "Endereco de site invalido.", ""
    if host == "localhost" or host.endswith(_BANNED_HOST_SUFFIXES):
        return False, "Links internos/locais nao sao permitidos na aba viajante.", ""

    # Bloqueia IPs literais (v4/v6) privados/loopback/link-local/CGNAT
    try:
        ip_obj = ipaddress.ip_address(host)
        if not ip_obj.is_global or ip_obj in _TAILSCALE_NET:
            return False, "Enderecos IP privados ou internos nao sao permitidos.", ""
        return False, "Use o endereco de dominio do site (ex.: https://exemplo.com).", ""
    except ValueError:
        pass

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            for info in infos:
                addr = ipaddress.ip_address(info[4][0])
                if not addr.is_global or addr in _TAILSCALE_NET:
                    return False, "O endereco informado resolve para uma rede privada e foi bloqueado.", ""
        except socket.gaierror:
            pass

    return True, "", s


def is_incognito_title(title: str) -> bool:
    low = str(title or "").lower()
    return any(h in low for h in _INCOGNITO_HINTS)


def read_active_chrome_tab_win32(find_chrome_hwnd_fn, title_fn, sensitive_check_fn=None) -> tuple[int, dict]:
    """Le SOMENTE a barra de endereco da janela ativa do Chrome via UI Automation."""
    if os.name != "nt":
        return 501, {"ok": False, "error": "Leitura da aba ativa disponivel apenas no Windows."}
    hwnd = find_chrome_hwnd_fn()
    if not hwnd:
        return 404, {"ok": False, "error": "Nenhuma janela aberta do Chrome foi encontrada agora."}
    title = str(title_fn(hwnd) or "")
    if is_incognito_title(title):
        return 403, {"ok": False, "error": "Por privacidade, abas anonimas nao sao trazidas para o celular."}
    if callable(sensitive_check_fn) and sensitive_check_fn(title):
        return 403, {"ok": False, "error": "A aba ativa parece sensivel (banco/senha) e foi protegida."}

    ps = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)})
if ($null -eq $el) {{ exit 2 }}
$cond = New-Object System.Windows.Automation.PropertyCondition(
  [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
  [System.Windows.Automation.ControlType]::Edit
)
$edits = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
foreach ($e in $edits) {{
  $nm = $e.Current.Name
  if ($nm -match 'address|endere|barra de endere|search') {{
    $vp = $null
    if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
      $val = $vp.Current.Value
      if ($val) {{ Write-Output $val; exit 0 }}
    }}
  }}
}}
exit 3
"""
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    try:
        res = subprocess.run(
            [POWERSHELL_EXE, "-NoProfile", "-EncodedCommand", enc],
            capture_output=True,
            text=True,
            timeout=3.5,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return 504, {"ok": False, "error": "A leitura da aba do Chrome demorou demais."}
    if res.returncode != 0 or not (res.stdout or "").strip():
        return 404, {"ok": False, "error": "Nao consegui ler a barra de endereco do Chrome agora."}

    raw_val = res.stdout.strip().splitlines()[0].strip()
    if not raw_val.startswith(("http://", "https://", "chrome://", "edge://", "file://", "about:")):
        raw_val = "https://" + raw_val
    ok, err, clean_url = validate_travel_url(raw_val)
    if not ok:
        return 403, {"ok": False, "error": err}
    host = urllib.parse.urlsplit(clean_url).hostname or ""
    return 200, {
        "ok": True,
        "url": clean_url,
        "host": host,
        "titulo": title.replace(" - Google Chrome", "")[:80],
        "message": f"Aba trazida de {host}.",
    }
