# Chulapito PC Bridge

[🇧🇷 Português](README.md) | 🇺🇸 **English**

[![Tests](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml/badge.svg)](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB?logo=python&logoColor=white)
![MIT License](https://img.shields.io/badge/License-MIT-22c55e)

A local Windows HTTP command bridge and installable PWA control deck to control your Windows laptop or desktop from your phone over a **private Tailscale network** — with zero public internet exposure, no arbitrary remote command execution, and built strictly on the **Python standard library + `ctypes`**.

---

## Preview

> All screenshots below use **synthetic demo data** (no real network hostnames, tokens, or personal files).

### Desktop (fixed sidebar — Tactile Console design)

| Home (Scenes, Volume & Timer) | Streaming Remote Control |
| :---: | :---: |
| ![Desktop Home](docs/imagens/inicio-desktop.png) | ![Desktop Remote](docs/imagens/controle-desktop.png) |

| Steam Library + Sunshine/Moonlight | Live PC Telemetry (`GET /estado`) |
| :---: | :---: |
| ![Desktop Steam Games](docs/imagens/jogos-desktop.png) | ![Desktop Live PC](docs/imagens/pc-desktop.png) |

### Mobile (dark/light themes, `>= 48px` targets & landscape remote)

| Home (Dark) | Home (Light) | Remote | Games |
| :---: | :---: | :---: | :---: |
| ![Mobile Home Dark](docs/imagens/inicio-celular.png) | ![Mobile Home Light](docs/imagens/inicio-celular-claro.png) | ![Mobile Remote](docs/imagens/controle-celular.png) | ![Mobile Games](docs/imagens/jogos-celular.png) |

![Landscape Streaming Remote](docs/imagens/controle-paisagem.png)

---

## Key features

- **Redesigned multi-page PWA (Tactile Console — 8 pages)**: hardware-inspired UI (matte graphite dark and matte aluminum light themes meeting WCAG 2.1 AA contrast, `1px` hairlines, beveled keys, physical status LEDs, grooved volume fader, `tabular-nums`, uniform geometric SVG icons, zero emojis/gradients/`backdrop-filter`). Fixed sidebar on desktop, 5-tab bottom bar + **More** sheet on narrow phones (`>= 48px` tap targets), 8-tab single-row bar in landscape, 3-tab **System** page, overlay command search (`Ctrl+K`), lazy Steam cover loading, optional haptics, automatic Service Worker updates (`chulapito-shell-v17`), and a distraction-free **Remote-only mode**.
- **Global command search**: filters commands, pages, and installed Steam games across the panel; never triggers on typing — only on tap.
- **Dual-monitor streaming remote**: D-pad + OK, Back, Fullscreen toggle (YouTube uses native player `F` fullscreen and `F`/`Esc` exit), `-10s`/`+10s`, Play/Pause, configurable **Skip Intro**, volume slider + mute, Continue Watching, and Night Queue. Opening YouTube, Prime Video (app only), or Crunchyroll places it fullscreen on the secondary monitor and politely closes other tracked streaming apps (only one streaming app open at a time, never touching work tabs).
- **Local Steam library (`GET /jogos`)**: lists only locally installed Steam games with cached local cover artwork (zero external downloads) and launches directly on the primary monitor via `steam.exe -applaunch <appid>` (`shell=False`) alongside Discord/Spotify. Integrates with **Sunshine / Moonlight** for mobile game streaming.
- **Scenes & internal brightness**: Cinema mode (safe `5%` internal brightness without turning off the laptop display + temporary keep-awake + Spotify pause), Study mode, Gaming mode, Mobile Gaming mode, Sleep timer (volume fade, media pause, suspend/shutdown), and Undo last mode.
- **Live PC telemetry (`GET /estado`)**: active scene, focused app & monitor, active stream, volume/mute, currently playing media (Windows SMTC/Spotify), CPU + thermal zone temperature, RAM, NVIDIA GPU usage/VRAM/temperature, battery/AC status, internal brightness, detected monitors, presence, and uptime.
- **Touchpad, pointer size, virtual keyboard & Open Apps**: relative touchpad (`mouse_mover` capped to `-60..60`) with per-device sensitivity slider (`localStorage`), official Windows Accessibility mouse pointer size control (`mouse_tamanho_definir`, `1`–`15`, instant apply via `SystemParametersInfoW`), virtual keyboard, quick keys, and `GET /apps` + `fechar_janela` (polite `WM_CLOSE` first, confirmation for possible unsaved work, strict protection of OS/bridge/Tailscale/Sunshine processes).
- **Phone-to-PC transfer, Smart Alerts & Scheduled Routines**: HTTPS link opener, clipboard/paste text (max `2000` chars), sanitized file uploads (executables/scripts blocked), anti-spam `GET /avisos` cursor, wake-from-sleep logging & unexpected-wake alerts (`GET /despertares` using official Windows power/session logs, app names only — no titles/screenshots/URLs, never auto-locks), and scheduled routines (disabled by default, never shutting down directly).
- **Android companion app (`android/` — *Ver no PC*)**: pure-Java Android app with a `4×2` dark home-screen widget (modes, volume, play/pause, friendly status, 2-tap confirm on Game Mode), 4 Quick Settings tiles (`Ver no PC`, `Modo Cinema`, `Modo Jogo` with confirmation dialog, `Bloquear PC` with confirmation dialog), and a Share target backed by the fixed `abrir_video_do_celular` command. The token is encrypted via `AndroidKeyStore`.
- **Voice commands (PT-BR, closed allowlist)**: hybrid hold-or-tap mic control in Home, Remote, Remote-only bar, topbar, and sidebar (`Ctrl+M`) using only the browser's built-in Speech Recognition (never streaming audio to any custom server or storing it on the PC). Simple commands execute immediately; destructive or app-closing commands (`modo_jogo`, `bloquear`, `desligar`, `reiniciar`, `modo_dormir`, `discord_sair_call`) always show the recognized text and require explicit confirmation.

---

## Security model

- **Mandatory token (`X-Chulapito-Token`)**: required on all command, telemetry, app, game, local cover, alert, routine, history, and upload endpoints, verified in constant time (`secrets.compare_digest`).
- **Closed command allowlist**: only fixed commands declared in `config.json` are accepted, with strict type/range/domain validation and `shell=False` everywhere.
- **Private network only**: listens on `127.0.0.1:8765` and is published privately via `tailscale serve --bg --https=443 http://127.0.0.1:8765` (`tailnet only` — never `tailscale funnel`).
- **Zero secrets in code or SW cache**: `token.txt` and runtime files are gitignored and excluded from automatic backups; the Service Worker (`web/sw.js`) caches only the static visual shell.

---

## Quick start (Windows 10/11 + Python 3.10+)

```powershell
git clone https://github.com/Avendanho/chulapito-pc-bridge.git
cd chulapito-pc-bridge
Copy-Item config.example.json config.json
# Edit config.json to match your local app paths and study URL
python -m venv .venv
.\.venv\Scripts\python.exe bridge\server.py
```

1. On first run, `bridge/server.py` automatically generates a strong random token in `token.txt` (never commit or share it).
2. Test locally with `.\scripts\testar-local.ps1` or run the automated suite with `python -m unittest discover -s tests -v`.
3. Optionally publish privately over Tailscale:
   ```powershell
   tailscale serve --bg --https=443 http://127.0.0.1:8765
   ```
   Then open `https://your-pc.your-tailnet.ts.net/painel` on your phone and paste your token once (stored only in that device's `localStorage`).
4. Optionally register auto-start at Windows logon via `.\scripts\instalar-inicializacao.ps1`.

---

## Honest limitations

- **Waking from Wi-Fi sleep / powering on a shut-down PC**: even with Wake on LAN / Wake on WLAN enabled in BIOS, waking from sleep over Wi-Fi did not work reliably in real testing. The wake button and `ligar_notebook` command were removed; when the laptop is asleep, the PWA opens a friendly offline screen (*"wake it with the power button or check Tailscale"*) and auto-recovers as soon as the laptop is back. Powering on from fully off requires dedicated external hardware (e.g., smart plug + BIOS AC Power Recovery).
- **Discord voice control**: Discord on Windows offers no unauthenticated local API/CLI without storing an OAuth2 token or setting custom Global Keybinds; Discord buttons remain transparently marked as unavailable.
- **NitroSense fan profile & streaming player quality**: no fragile coordinate-click automation is used; fan modes and in-player quality depend on the respective apps/plans.
- **Internal display brightness**: uses Windows WMI (`WmiMonitorBrightnessMethods`) for laptop internal displays only; external monitors are left untouched.

---

## License

Licensed under the **MIT License** — see [LICENSE](LICENSE).  
Copyright © 2026 **Bernardo Avendanho Duarte**.
