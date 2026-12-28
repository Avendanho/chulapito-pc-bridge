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

| Exchange — Transfer (2-way) | Exchange — Safe Downloads | Exchange — Screen & Rec |
| :---: | :---: | :---: |
| ![Mobile Transfer](docs/imagens/trocar-transferir-celular.png) | ![Mobile Downloads](docs/imagens/trocar-downloads-celular.png) | ![Mobile Screen Capture](docs/imagens/trocar-tela-celular.png) |

| Home — Focus Mode | Steam — Game Profile | System — Live Screen |
| :---: | :---: | :---: |
| ![Mobile Focus Mode](docs/imagens/inicio-foco-celular.png) | ![Mobile Game Profile](docs/imagens/jogos-perfil-celular.png) | ![Mobile Live Screen Config](docs/imagens/sistema-telaviva-celular.png) |

#### Health, Fail-Safe Presence & Temporary Guest Mode (Stage 4)

| PC Health Diagnosis | Presence & Guest Access | Guest Remote (`/convidado`) |
| :---: | :---: | :---: |
| ![PC Health on mobile](docs/imagens/pc-saude-celular.png) | ![Presence and Guest Access](docs/imagens/sistema-presenca-convidado-celular.png) | ![Temporary Guest Remote](docs/imagens/convidado-remoto-celular.png) |

#### UX Reorganization: 10-Section Collapsible Sidebar, Media Bar, Capture Destinations & One-Handed Mode

| Lean Home (mobile) | Expanded 10-section drawer | Clean Media Bar (no TV D-pad) |
| :---: | :---: | :---: |
| ![Lean Home on mobile](docs/imagens/reorg-inicio-celular.png) | ![10-section collapsible sidebar](docs/imagens/reorg-sidebar-celular.png) | ![Clean Media Bar on mobile](docs/imagens/reorg-midia-celular.png) |

| Capture Destinations (4 routes) | One-Handed Mode + Large Scale (`390px`) | Desktop (pinnable sidebar) |
| :---: | :---: | :---: |
| ![Capture destination picker](docs/imagens/reorg-captura-celular.png) | ![One-handed mode & undo toast at 390px](docs/imagens/reorg-uma-mao-390.png) | ![Lean Home on desktop](docs/imagens/reorg-inicio-desktop.png) |

| Blurred Drawer in narrow PWA | Sound & P40i on light desktop |
| :---: | :---: |
| ![Blurred sidebar drawer backdrop](docs/imagens/reorg-drawer-blur-pwa.png) | ![Sound and P40i EQ on light desktop](docs/imagens/reorg-midia-som-desktop.png) |

#### P40i Audio, Per-App Mixer, Global Mic & Batteries (Stage A)

| Sound & P40i (mobile dark) | Device Batteries (PC) | Sound & P40i (desktop light) |
| :---: | :---: | :---: |
| ![Sound & P40i on mobile](docs/imagens/etapa-a-som-p40i-celular.png) | ![Unified Device Batteries](docs/imagens/etapa-a-baterias-pc-celular.png) | ![Equalizer and Audio on light desktop](docs/imagens/etapa-a-som-desktop-claro.png) |

#### Live Screen on the 2nd Monitor (`1280×720` — synthetic demo data)

![Live Screen Preview](docs/imagens/tela-viva-preview-desktop.png)

![Landscape Streaming Remote](docs/imagens/controle-paisagem.png)

---

## Key features

- **Reorganized 10-section PWA with collapsible sidebar (`chulapito-shell-v23`)**: TV D-pad and remote-only mode removed; **all** media functions remain in a clean **Media Bar**. Sections: **Início**, **Cenas e modos**, **Mídia e som**, **Jogos**, **Apps e janelas** (includes Mouse & Keyboard), **Enviar e trocar**, **Foco e estudo**, **Tela viva**, **Saúde e sistema**, and **Histórico e configurações**. Collapses to an icon rail, expands via button or One UI-safe left-edge swipe while keeping the active page visible, dimmed, and blurred (`filter: blur(4px) brightness(0.55)`), auto-closes on mobile selection, and pins on desktop (`Ctrl+B`).
- **Global Touch Tap Guard**: `touch-action: pan-y`, gesture cancel at `|dy| >= 8px` or `dist >= 10px`, delayed press highlight (`.is-tapping`), haptic suppression on cancelled drags, and `220ms`/`240ms` intent gates on hold-repeat and voice buttons — scrolling starting over *Lock*, *Shutdown*, or *Close App* triggers zero commands.
- **Lean & safe UX upgrades**: discrete toggleable/clearable **Recently Used** row (not favorites), persistent confirmed-only **Status Strip**, reversible **Undo Toast** that dismisses immediately on click with zero loop (scene, volume, brightness, EQ, and safe allowlisted app reopen), **P40i EQ** writing `Device: {<GUID>}` with CRLF for Equalizer APO (strictly isolated from the headset mic), mobile **One-Handed Mode** thumb dock, **Text & Tap Target scaling** (`Normal`/`Medium`/`Large`), per-section scroll restoration, and an **Offline Intent Queue** (`sessionStorage` only, non-destructive allowlist, **zero auto-execution** on wake).
- **4-destination quick screenshot (`capturar_tela`)**: choose **Capturas folder**, **PC Clipboard** (universal bottom-up 24-bit `CF_DIB`), **Send to Phone** (authenticated `X-Chulapito-Token` download), or **Organized Note** (`Downloads\Chulapito\Notas\capturas-YYYY-MM.md`, single-line sanitized note without raw window titles). Privacy confirmation (`409`) gates all 4 destinations.
- **Tactile Console visual system**: matte graphite dark and matte aluminum light themes meeting WCAG 2.1 AA contrast, `1px` hairlines, beveled keys, physical status LEDs, grooved volume fader, `tabular-nums`, uniform geometric SVG icons, zero emojis/gradients/`backdrop-filter`, overlay command search (`Ctrl+K`), lazy Steam cover loading, optional haptics, and automatic Service Worker updates (`chulapito-shell-v23`).
- **Global command search**: filters commands, pages, and installed Steam games across the panel; never triggers on typing — only on tap.
- **Dual-monitor streaming remote**: D-pad + OK, Back, Fullscreen toggle (YouTube uses native player `F` fullscreen and `F`/`Esc` exit), `-10s`/`+10s`, Play/Pause, configurable **Skip Intro**, volume slider + mute, Continue Watching, and Night Queue. Opening YouTube, Prime Video (app only), or Crunchyroll places it fullscreen on the secondary monitor and politely closes other tracked streaming apps (only one streaming app open at a time, never touching work tabs).
- **Local Steam library (`GET /jogos`)**: lists only locally installed Steam games with cached local cover artwork (zero external downloads) and launches directly on the primary monitor via `steam.exe -applaunch <appid>` (`shell=False`) alongside Discord/Spotify. Integrates with **Sunshine / Moonlight** for mobile game streaming.
- **Scenes & internal brightness**: Cinema mode (safe `5%` internal brightness without turning off the laptop display + temporary keep-awake + Spotify pause), Study mode, Gaming mode, Mobile Gaming mode, Sleep timer (volume fade, media pause, suspend/shutdown), and Undo last mode.
- **Live PC telemetry (`GET /estado`)**: active scene, focused app & monitor, active stream, volume/mute, currently playing media (Windows SMTC/Spotify), CPU + thermal zone temperature, RAM, NVIDIA GPU usage/VRAM/temperature, battery/AC status, internal brightness, detected monitors, presence, and uptime.
- **Touchpad, pointer size, virtual keyboard & Open Apps**: relative touchpad (`mouse_mover` capped to `-60..60`) with per-device sensitivity slider (`localStorage`), official Windows Accessibility mouse pointer size control (`mouse_tamanho_definir`, `1`–`15`, instant apply via `SystemParametersInfoW`), virtual keyboard, quick keys, and `GET /apps` + `fechar_janela` (polite `WM_CLOSE` first, confirmation for possible unsaved work, strict protection of OS/bridge/Tailscale/Sunshine processes).
- **Phone ↔ PC Exchange, Smart Alerts & Scheduled Routines**:
  - **2-way Clipboard** (`GET /clipboard` + `clipboard_ler` + `enviar_texto`): plain text up to `2000` chars between phone and PC in one tap on both PWA and Android; never executed and never logged to history.
  - **Safe Download Manager** (`GET /downloads`): HTTPS-only port `443`, pinned public-IP anti-SSRF validation (including redirects), `Range` pause/resume, atomic `.part` → final file in `Downloads\Chulapito`, configurable `max_mb` (`10..4096`, default `250`), max `3` concurrent, blocking executables/scripts/double extensions by default (with explicit confirmation dialog to override).
  - **Screen capture & quick H.264 MP4 recording** (`GET /capturas`, `GET /captura/<id>` with HTTP `206` Range): pure `ctypes` GDI PNG encoder + native Windows Media Foundation H.264 `.mp4` (`5..30s`, no `ffmpeg` required), opaque IDs, and privacy confirmation when a sensitive window is focused (never leaking raw window titles).
  - **Alert mirroring with quiet hours (`GET /avisos?desde=<id>`)**: stateless cursor so PWA and Android do not consume each other's events, anti-spam cooldowns, midnight-wrapping quiet hours, wake-from-sleep logging (`GET /despertares`), and scheduled routines (disabled by default, never shutting down directly).
- **Self-assembling Environment (Stage 3)**:
  - **2nd-monitor Live Screen** (`ambient_display.py` + `GET /tela-viva`): pure Win32 GDI `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` dashboard (`HWND_BOTTOM`) showing clock, Spotify/SMTC, live hardware, focus countdown, and real tasks/deliveries. Never steals focus, hides immediately when streaming, Steam games, or user windows occupy the 2nd monitor, and supports optional HTTPS `.ics` Canvas feeds (anti-SSRF, secret masked) plus manual local items.
  - **Per-game Steam profiles** (`GET /jogos/perfis`): volume (`0..100`), internal brightness (`5..100`, never turns off the laptop screen), Discord toggle, scene, and selected `closable_apps` (protecting `sunshine.exe`, bridge, Tailscale, etc.) with `409` confirmation before closing open work apps.
  - **Study Focus Mode** (`GET /foco`): `5..180 min` timer with pause/resume, summary, optional study portal + low Spotify volume (`0..60%`), and automatic volume/brightness restoration on exit — zero network/hosts blocking.
- **Health, Presence, Guest Mode & Natural Language Catalog (Stage 4)**:
  - **Notebook Health (`GET /saude` + `saude_verificar`)**: plain-language verdict (`tudo_certo` / `atencao` / `alerta`) with no confusing charts: battery (wear shown only when Windows exposes it without admin — never fabricated), `C:` free space, GPU/CPU temps & gaming peak, uptime, recent drops, and last backup with actionable tips.
  - **Fail-safe Smart Presence (`presenca_configurar`)**: **OFF by default**. On any ambiguity (Android Doze, DERP relay, stale `LastSeen`, network error, or active local input), it **never locks**, resets the away timer, and explains why. Sends a pre-lock warning before locking after tolerance (`3..30 min`). On return, logs & notifies only — **never auto-unlocks**.
  - **Temporary Guest Mode (`/convidado`, `GET /convidado/sessoes`, `GET /convidado/estado`, `POST /convidado/command`)**: generates a 144-bit opaque code shown once (stored only as a `SHA-256` digest in gitignored `convidado_sessoes.json`), link via `#code=` fragment (`?code=` rejected with `400`), TTL (`5..480 min`), max `5` active sessions, rate-limit (`429` after `10` fails/60s), and instant revoke. Strictly allows only `volume_definir`, `volume_mais`, `volume_menos`, `volume_mudo`, `midia_play_pause`, `avancar_10s`, `voltar_10s`, `tela_cheia_alternar`, and `pular_abertura`. Zero access to apps, files, downloads, captures, system, history, config, or main token.
  - **Natural Language Intent Catalog (`GET /intencoes`)**: token-protected declarative list of `38` intents mapped strictly to closed `config.json` commands, marking destructive/app-closing intents with `pede_confirmacao: true`.
- **P40i Audio & Sound Control (Stage A — `GET /audio`, `GET /baterias`)**:
  - **8 Soundcore P40i EQ profiles via Peace / Equalizer APO** (`audio_perfil_eq`, `audio_eq_restaurar`): `padrao`, `grave_forte`, `pagode_ao_vivo`, `voz_podcast`, `jogo`, `cinema`, `foco`, and `neutro` with clip-verified negative preamp, strict P40i A2DP device scoping (never `Device: all`), and a **write-once backup** of the original Peace config before the first switch (restore always requires confirmation).
  - **Optional contextual audio** (`audio_contexto_configurar`, **OFF by default**): when enabled manually, `modo_jogo`, `modo_cinema`, and `modo_foco` apply matching profiles on a connected P40i.
  - **1-tap Audio Output switching** (`audio_saida_definir`): lists only real detected render endpoints grouped as `fone`, `monitor`, and `notebook` via opaque `out_<hex>` IDs (never exposes raw GUIDs/MACs).
  - **Per-app volume & mute** (`audio_app_volume`): independent sliders/mute for `spotify`, `discord`, `jogo`, and `navegador`.
  - **Confirmed global microphone mute** (`microfone_mudo`): toggles **all** default capture endpoints with read-back confirmation (including bounded retry for Bluetooth HFP latency) — never claims mute if Windows does not confirm.
  - **Unified device batteries (`GET /baterias`)**: laptop, Bluetooth headset (`SetupAPI`), Xbox controller (`XInput`), and local browser battery when available, with honest `Indisponível` fallback and low-battery warnings (`<=20%` / `<=10%`).
- **Lean Android companion app v1.5 (`android/` — *Ver no PC*)**: intentionally minimal pure-Java app requiring **only** `INTERNET` and `ACCESS_NETWORK_STATE`. Keeps token storage (`AndroidKeyStore`), `4×2` home-screen widget, streaming-only Share target, and **5 Quick Settings tiles** (`Ver no PC`, `Modo Cinema`, `Modo Jogo` with confirmation, `Bloquear PC` with confirmation, and **`Transferir cópia`** using an in-focus translucent dialog `ClipboardTransferActivity` for Android 14+ 2-way clipboard). Everything else lives in the web panel.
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
- **Discord active-call & meeting alerts**: `chamada_discord` detects active microphone use in Discord (not unanswered incoming ringing calls), and `reuniao_comecando` detects opened meeting windows (Meet/Zoom/Teams — not future calendar reminders without Calendar OAuth).
- **Battery wear & CPU temp without admin**: `CallNtPowerInformation(5)` reads current charge and full-charge Wh without elevation, while Windows restricts factory design capacity (`IOCTL_BATTERY_QUERY_INFORMATION`) and some CPU thermal sensors without admin privileges. The Health panel honestly reports unavailable metrics without inventing numbers.
- **Lean Android APK (v1.5)**: background alert mirroring, downloads, and screen captures were removed from the APK by design; all extended features live in the web panel.
- **Guest Mode & Smart Presence**: guest remote works over the configured private network address (Tailscale) with no public port exposure. Smart Presence treats Android Doze, DERP relay, or stale `LastSeen` as ambiguous (`em_duvida`) and never locks on a guess; returning home never auto-unlocks.
- **Canvas tasks & deliveries on Live Screen**: the bridge never reads browser passwords, cookies, or history. Canvas tasks require an optional read-only `.ics` feed URL (kept secret locally); package carriers offer no unauthenticated local API, so deliveries appear only if manually entered — nothing is fabricated.
- **Internal display brightness**: uses Windows WMI (`WmiMonitorBrightnessMethods`) for laptop internal displays only; external monitors are left untouched.
- **Peripherals, Bluetooth battery & Peace GUI (Stage A)**: `DEVPKEY_Bluetooth_Battery` reports headset charge in ~10% steps and does not expose charging-case battery; `XInput` reports coarse tiers only (*empty/low/medium/full*); Tailscale does not expose phone battery (the panel reads `navigator.getBattery()` locally only when supported). If the Peace GUI window is open during a profile switch, audio updates immediately via Equalizer APO while Peace's UI sliders only refresh after reopening Peace.

---

## License

Licensed under the **MIT License** — see [LICENSE](LICENSE).  
Copyright © 2026 **Bernardo Avendanho Duarte**.
