# Chulapito PC Bridge

[![Tests](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml/badge.svg)](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-blue)
![Private Network](https://img.shields.io/badge/Access-Tailscale%20Private-green)
![MIT License](https://img.shields.io/badge/License-MIT-lightgrey)

**Versão em português:** [README.md](README.md)

Control your Windows laptop or PC from your phone in minutes — volume, dual-monitor streaming, Steam games, files, screenshots, audio EQ, and PC health — strictly over your **private network**, with no cloud account and no public internet ports.

| Mobile Home | Desktop Home |
| :---: | :---: |
| ![Lean Home on mobile](docs/imagens/reorg-inicio-celular.png) | ![Lean Home on desktop](docs/imagens/reorg-inicio-desktop.png) |

---

## Get started in 3 steps

You do **not** need to install Python, edit config files, or understand ports or networking.

### 1. Download the single Windows installer
Go to [**GitHub Releases**](https://github.com/Avendanho/chulapito-pc-bridge/releases/latest) and download:
- **`ChulapitoPCBridge-Setup-2.2.1-Windows-x64.exe`** *(recommended — bundles the official PSF-signed Python 3.12 Embeddable runtime and the native H.264 + WASAPI loopback mirror helper)*
- Optionally verify the download against `SHA256SUMS.txt`.

> **About Windows SmartScreen:** because this open-source project does not use a paid code-signing certificate, Windows may show *"Windows protected your PC"*. Click **More info → Run anyway**. No administrator privileges (UAC) are required.

### 2. Run the guided installer
The guided installer (Brazilian Portuguese UI):
- checks OS compatibility and disk space;
- installs into `%LOCALAPPDATA%\ChulapitoPCBridge`;
- generates your private access key automatically (never logged);
- sets up silent auto-start at Windows logon (no console flash);
- verifies `/health` and opens the **5-step Setup Wizard** in your browser.

### 3. Pair your phone with a QR Code
On the last wizard step:
- sign into free **Tailscale** on both your PC and phone (same account) — the wizard offers a 1-click button to enable private HTTPS serving;
- point your phone camera at the **local SVG QR Code** — pairs automatically without typing the key;
- *(optional)* tap **Add to Home Screen** in Chrome (Android) or Safari (iPhone).

| Setup Wizard (desktop) | Phone Pairing QR | 1-Button Diagnostics | Guest Invite QR |
| :---: | :---: | :---: | :---: |
| ![Setup wizard on desktop](docs/imagens/onboarding-assistente-desktop.png) | ![Phone pairing QR code](docs/imagens/onboarding-assistente-celular.png) | ![1-button diagnostics](docs/imagens/onboarding-diagnostico-celular.png) | ![Guest invite QR code](docs/imagens/onboarding-convidado-qr-celular.png) |

---

## Honest minimum requirements

- **Windows 10 or Windows 11 (64-bit)**
- **~120 MB free disk space**
- **Free [Tailscale](https://tailscale.com/download) account** for phone access away from the PC
- No paid subscription, no cloud server, and **no admin rights** for daily use

---

## Included vs. Optional

| Component | Status | Purpose |
| :--- | :---: | :--- |
| **Windows Installer (`Setup.exe`)** | Included | Everything required (official Python 3.12 Embeddable + bridge + web UI + native H.264 mirror helper) |
| **Real-Time Screen Mirror (`Espelho`)** | Included | Live view/control of Laptop, 2nd monitor, or Both side-by-side over private WebSocket + WebCodecs (optional WASAPI loopback audio) |
| **Instant Replay Clip (30s/60s)** | Included | H.264 RAM ring buffer (48 MB cap) with stdlib Fast-Start MP4 muxer |
| **Companion Display (`#apoio`)** | Included | Pure `#000000` OLED landscape desk stand with clock, Spotify, tasks, PC status pill, and Wake Lock |
| **Phone Webcam (`OBS`)** | Optional | Explicit opt-in with live indicators on both ends (requires Windows virtual camera driver) |
| **Local Screen Summary (OCR + LLM)** | Included / Optional | Native Windows `pt-BR` OCR + optional `127.0.0.1` Ollama / LM Studio |
| **Installable Web Panel (PWA)** | Included (recommended) | 100% of features on phone & desktop, no app store needed |
| **Temporary Guest QR** | Included | Volume & media only, zero install required |
| **Unified Updater (backup + rollback)** | Included | One-click update with automatic rollback on failure |
| **Lean Android Companion (`android/`)** | Optional | Only 4×2 home widget, Quick Settings tiles, and Share shortcut |
| **Equalizer APO / Peace** | Optional | EQ profiles (e.g. Soundcore P40i) — auto-detected |
| **Sunshine + Moonlight** | Optional | Low-latency game streaming to phone |
| **NVIDIA `nvidia-smi`** | Optional | GPU temperature & usage — auto-detected |

---

## Security in plain language

- **Private network only:** the bridge binds strictly to `127.0.0.1` and is reachable from your phone only through private Tailscale HTTPS (`serve`, zero router port forwards; `Tailscale Funnel` traffic is globally blocked with `403`).
- **Protected key:** generated locally with user-only NTFS ACL (`icacls` SID grant). Never logged, backed up, or placed in URLs/QRs.
- **Single-use QR pairing:** uses a short-lived `#parear=` URL fragment (never sent to HTTP servers or logs).
- **Closed command allowlist:** zero arbitrary shell execution, zero `shell=True`, confirmations required for destructive actions.
- **Verified self-updates:** pinned GitHub origins, mandatory `SHA256SUMS.txt` verification, zip-slip/protected-path guards, automatic backup, and automatic rollback on failure.
- **Clean uninstall:** available via Windows *Apps & Features*; prompts whether to keep or purge user settings and history.

---

## What's new in `v2.2.1`

- **Mirror root-cause fixes (verified live over Tailscale HTTPS):** unwrapped `sendCommand().data` so real `stream_ticket` values reach `/espelho/ws`, removed `CAPTUREBLT` from GDI `BitBlt` (stops 30 Hz Windows cursor blinking), added explicit x64 `WinDLL` signatures in `MirrorIndicatorOverlay` (eliminates `OverflowError`), added Annex-B SPS/PPS parsing/caching (`avc1.42C01F` / `avc1.42C028`), keyframe-first gating, automatic **JPEG compatible fallback** (`codec=2`), controlled 3-retry reconnect, and privacy-safe per-stage diagnostics.
- **Measured live over Tailscale Serve HTTPS:** `1280x720` → **`22.3 fps`**, TTFF **`209–304 ms`** (real Chrome decoding `44/44` frames), `1920x1080` → **`22.6 fps`**, JPEG fallback → **`25.4 fps`**, `0` orphan helpers after 10 open/close cycles.
- **Mobile-first redesign (`chulapito-shell-v27`):** removed mobile left rail (`0px`), added fixed **5-destination bottom nav** (**Home**, **Mirror**, **Control**, **Send**, **More**), **More** bottom sheet with all 12 sections + search + **3-state One-Handed mode**, Android Back history cascade, **WCAG 2.2 AA** tokens, `>= 48x48px` targets with `>= 8px` gaps, `>= 16px` inputs (no iOS auto-zoom), side-by-side landscape Mirror, lazy-load boot, and safe deferred SW reload banner.
- **PS5 / DualSense removed** per user request (`/ps5` returns `404`).

| Mobile Home (`412px`) | More Sheet | Mirror (landscape) | Audio, Replay & Webcam |
| :---: | :---: | :---: | :---: |
| ![Mobile Home](docs/imagens/v221-mobile-inicio.png) | ![More bottom sheet](docs/imagens/v221-mobile-mais-sheet.png) | ![Mirror in landscape](docs/imagens/v221-mobile-espelho-paisagem.png) | ![Mirror audio, replay and webcam](docs/imagens/v22-espelho-audio-replay.png) |

## Real-time dual-monitor Mirror (`v2.1.0`)

Open **Espelho** in the panel sidebar (no extra phone app or codec install required) to view and control your Windows screens live:
- **Monitor selector:** **Notebook** (primary), **2º monitor** (secondary), or **Os dois** side-by-side respecting real Windows layout and mixed DPI.
- **Safe by default:** always opens in **Somente olhar** (view-only) enforced server-side (`403`); switch to **Controlar** for tap-to-click, long-press right-click, drag (auto-releases on disconnect/idle), 2-finger scroll, client-side pinch zoom, fullscreen, and a closed fixed virtual keyboard.
- **Low-latency native pipeline:** compiled C# helper using Windows Media Foundation H.264 MFT (JPEG fallback), RFC 6455 WebSocket over your existing Tailscale Serve tunnel (zero firewall rules, zero new ports), and browser WebCodecs `VideoDecoder`.
- **Adaptive quality:** **Automático**, **Leve (480p)**, **Equilibrado (720p)**, and **Nítido (1080p)** with hysteresis.
- **Measured on a real RTX 3050 laptop (Windows 11, H.264 Encoder MFT sync):** 480p `11.7 fps` (`0.34 Mbps`), 720p `18.9 fps` (`0.37 Mbps`, first frame `318 ms`), 1080p `15.4 fps` (`0.71 Mbps`).
- **Privacy & coexistence:** single-use 60s SHA-256 RAM `stream_ticket` (never token in URL), guest access blocked (`401`/`403`), session TTL (5–60 min), on-screen indicator hidden from capture (`WDA_EXCLUDEFROMCAPTURE`), automatic pause on lock screen/UAC, and zero frames/text/titles stored in history.

| Mobile (View-only) | Mobile (Control + Keyboard) | Desktop (Both Monitors) |
| :---: | :---: | :---: |
| ![Mirror view-only on mobile](docs/imagens/espelho-celular-olhar.png) | ![Mirror control and keyboard on mobile](docs/imagens/espelho-celular-controlar-teclado.png) | ![Dual monitor mirror on desktop](docs/imagens/espelho-desktop-dois-monitores.png) |

---

## Honest limitations

- **Competitive gaming:** Mirror targets remote desktop, troubleshooting, and casual control. For 60 fps low-latency gaming, prefer Sunshine + Moonlight (Mirror warns when Sunshine is active).
- **Protected Windows desktops:** Windows lock screen and UAC prompts cannot be captured without elevated privileges; Mirror pauses automatically with a clear notice until unlocked locally.
- **SmartScreen warning:** unsigned releases trigger the standard unknown-publisher prompt on first launch.
- **No Wi-Fi wake from sleep:** removed intentionally because Windows Wi-Fi WoWLAN is unreliable on many laptops; the panel shows a calm offline screen and auto-reconnects when the PC wakes.
- **Uninstaller preserves `Downloads\Chulapito`:** personal downloads and captures are never deleted.
- **External monitor DDC/CI:** the bridge never sends input-switch commands (`VCP 0x60`). Monitors behind an HDMI switch that blocks DDC/CI report unavailability honestly.
- **Optional phone webcam & local AI:** virtual webcam output requires a Windows virtual camera driver (e.g., OBS Virtual Camera). Without local Ollama/LM Studio on `127.0.0.1`, screen summary falls back to native Windows OCR (`pt-BR`).
- **Discord controls:** no Discord token/password is stored; relies on user-configured Discord global hotkeys.

---

## For developers / advanced setup

```powershell
git clone https://github.com/Avendanho/chulapito-pc-bridge.git
cd chulapito-pc-bridge
python bridge\server.py --open-setup
```

Run tests and build release artifacts locally (pure Python stdlib + native Windows `csc.exe`):

```powershell
python -m unittest discover -s tests -v
python scripts\build_release.py --out dist --verify
```

See [docs/arquitetura-e-seguranca.md](docs/arquitetura-e-seguranca.md) for architecture and threat-model details.

---

## License

Released under the [MIT License](LICENSE).
