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
- **`ChulapitoPCBridge-Setup-2.0.0-Windows-x64.exe`** *(recommended — bundles the official PSF-signed Python 3.12 Embeddable runtime)*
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
| **Windows Installer (`Setup.exe`)** | Included | Everything required (official Python 3.12 Embeddable + bridge + web UI) |
| **Installable Web Panel (PWA)** | Included (recommended) | 100% of features on phone & desktop, no app store needed |
| **Temporary Guest QR** | Included | Volume & media only, zero install required |
| **Unified Updater (backup + rollback)** | Included | One-click update with automatic rollback on failure |
| **Lean Android Companion (`android/`)** | Optional | Only 4×2 home widget, Quick Settings tiles, and Share shortcut |
| **Equalizer APO / Peace** | Optional | EQ profiles (e.g. Soundcore P40i) — auto-detected |
| **Sunshine + Moonlight** | Optional | Low-latency game streaming to phone |
| **NVIDIA `nvidia-smi`** | Optional | GPU temperature & usage — auto-detected |

---

## Security in plain language

- **Private network only:** the bridge binds strictly to `127.0.0.1` and is reachable from your phone only through private Tailscale HTTPS (`serve`, never public `funnel`, zero router port forwards).
- **Protected key:** generated locally with user-only NTFS ACL (`icacls` SID grant). Never logged, backed up, or placed in URLs/QRs.
- **Single-use QR pairing:** uses a short-lived `#parear=` URL fragment (never sent to HTTP servers or logs).
- **Closed command allowlist:** zero arbitrary shell execution, zero `shell=True`, confirmations required for destructive actions.
- **Verified self-updates:** pinned GitHub origins, mandatory `SHA256SUMS.txt` verification, zip-slip/protected-path guards, automatic backup, and automatic rollback on failure.
- **Clean uninstall:** available via Windows *Apps & Features*; prompts whether to keep or purge user settings and history.

---

## Honest limitations

- **SmartScreen warning:** unsigned releases trigger the standard unknown-publisher prompt on first launch.
- **No Wi-Fi wake from sleep:** removed intentionally because Windows Wi-Fi WoWLAN is unreliable on many laptops; the panel shows a calm offline screen and auto-reconnects when the PC wakes.
- **Uninstaller preserves `Downloads\Chulapito`:** personal downloads and captures are never deleted.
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
