# AGENTS.md - Machine-Readable Deployment & Packaging Playbook

This file is written specifically for **AI Coding Agents** (Google Antigravity, Claude Code, Cursor, Windsurf, OpenAI Codex, Gemini CLI) instructed by a user to install, configure, customize, troubleshoot, or package **Zoom Radar Studio**.

Follow the steps below in exact order. Do not improvise undocumented hacks or skip safety checks.

---

## 0. Hard Safety & Privacy Rules

1. **NEVER commit or push secrets or meeting recordings:** `.env`, `knowledge.json`, `app_settings.json`, `certs/`, and `sessions/` MUST remain ignored by Git (`.gitignore`).
2. **NEVER hardcode personal paths or client facts into `server.py` or `index.html`:** All meeting-specific facts belong in `knowledge.json` (copied from `knowledge.example.json`), and all session outputs belong in `./sessions/` (or `ZOOM_RADAR_SESSIONS_DIR`).
3. **Zero Node.js build step required:** `index.html` is a standalone, single-file frontend served directly by `server.py` with `Cache-Control: no-store`.

---

## 1. Automated Deployment Workflow (Execute Step-by-Step)

### Step 1: Run Environment Pre-flight Doctor
Run the diagnostic script from the repository root:
```bash
python scripts/doctor.py
```
Parse the JSON output:
- `python_ok`: Must be `true` (Python >= 3.10). If false, ask the user to install Python 3.11+ and add it to `PATH`.
- `os`: `"Windows"`, `"Darwin"` (macOS), or `"Linux"`.
- `has_google_genai_sdk`, `audio_backend`, `audio_devices`, `mic_devices`: Check whether dependencies, loopback speakers, and laptop microphones are detected.
- `agy_cli_path`: Non-empty if Google Antigravity CLI (`agy`) is installed.
- `has_gemini_api_key`: `true` if `GEMINI_API_KEY` is present in environment or `.env`.
- `port_available`: Must be `true` for the target port (default `8765`).

### Step 2: Create Virtual Environment & Install Dependencies
**Windows (PowerShell / CMD):**
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
- `pyaudiowpatch` installs automatically on Windows and provides zero-setup WASAPI capture for **both** system speakers (`speaker` mode for online Zoom/Meet/Teams with 0 bots) and laptop/USB microphones (`mic` mode for offline in-person meetings, or `hybrid` for speaker + mic simultaneously).

**macOS:**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
brew install portaudio blackhole-2ch
.venv/bin/pip install pyaudio
```
Then instruct the user to open **Audio MIDI Setup** -> create a **Multi-Output Device** combining their speakers/headphones + `BlackHole 2ch`, and select it in Zoom/Meet speaker settings.

**Linux:**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
# Optional for system audio capture:
sudo apt-get install -y portaudio19-dev && .venv/bin/pip install pyaudio
```

### Step 3: Configure AI Engine (Pick At Least One)
Check `doctor.py` output:
- **Option A (Antigravity Native CLI, no external API key needed):**
  - If `agy_cli_path` is found, verify auth by running `agy models`.
  - If `agy models` lists `gemini-4-hydrogen-low` / `gemini-4-carbon-low` / `gemini-4-neon-low`, the app will automatically default to `agy:gemini-4-hydrogen-low` (22-30s chunks for audio STT, persistent `stream-json` bridge for Copilot).
- **Option B (Gemini API Key, fastest ~4-7s latency):**
  - If `has_gemini_api_key` is `false` and the user wants fast Auto-Radar (~5s) or does not use `agy` CLI:
    1. Copy `.env.example` to `.env`.
    2. Ask the user for their `GEMINI_API_KEY` (free at `https://aistudio.google.com/apikey`) and write it into `.env`.
- **Best Hybrid Setup (Both A + B):**
  - Audio STT + Deep Summary use **Antigravity (`agy:gemini-4-hydrogen-low`)** (highest Vietnamese diarization quality, zero API key 429 limits).
  - Auto-Radar (~55s background scan) uses **`gemini-3-flash-preview` / `gemini-2.5-flash`** via `GEMINI_API_KEY` for ~4-6s instant alerts, automatically falling back to `agy` if quota hits 429.

### Step 4: Start Server & Verify Healthcheck
If port `8765` is busy, set `ZOOM_RADAR_PORT=8766` in `.env` before launching.
Launch the server as a background process:
- Windows: `.\.venv\Scripts\python.exe server.py` (or double-click `scripts\start_windows.bat`)
- macOS / Linux: `.venv/bin/python server.py` (or `./scripts/start_macos_linux.sh`)

Verify healthcheck:
```bash
curl -s http://127.0.0.1:8765/api/state
```
Confirm JSON returns:
- `"running": true`
- `"devices": [...]` (non-empty list of loopback/input devices)
- `"has_agy": true` OR `"has_gemini_key": true`

Then inform the user to open `http://127.0.0.1:8765` (or launch in standalone app mode via `msedge --app=http://127.0.0.1:8765` / `chrome --app=http://127.0.0.1:8765`), and mention that they can click **Mở trên Điện thoại (QR)** in the sidebar to pair their iPhone/Android via Wi-Fi HTTPS (`https://<LAN_IP>:8443`) for Mobile PWA & Phone Microphone recording.

---

## 2. Common Customization Tasks Requested by Users

### Task A: Replace Logo & Brand Name
1. Place user's logos in `assets/` (`logo-dark.png` for light themes, `logo-white.png` for dark War-Room theme, `favicon.png`).
2. Re-encode those PNGs to Base64 and update the 3 `data:image/png;base64,...` data URIs + `<title>` + `.sb-brand-sub` in `index.html`.
3. See `docs/CUSTOMIZE_BRAND.md` for the exact script pattern.

### Task B: Load Custom Fact-Checking Knowledge (Tier 3)
1. Copy `knowledge.example.json` to `knowledge.json`.
2. Populate `modules[]`, each with `{ "id": "...", "keywords": ["..."], "fact": "..." }`.
3. Restart `server.py` (or verify `knowledge_count > 0` in `GET /api/state`).

### Task C: Package as Standalone Windows Executable (`.exe`)
If the user asks to package this app for non-technical teammates without Python installed:
```powershell
.\.venv\Scripts\python.exe scripts\build_exe.py
```
Deliver the generated `dist\ZoomRadarStudio\` folder (zipped). Remind recipients to place `.env` beside `ZoomRadarStudio.exe` if they do not have `agy` CLI installed.

---

## 3. Troubleshooting Matrix

| Symptom | Root Cause | Exact Fix |
| :--- | :--- | :--- |
| `429 RESOURCE_EXHAUSTED` on Gemini API | Free-tier daily/RPM quota reached on `GEMINI_API_KEY` | Switch Audio STT and Copilot to `agy:gemini-4-hydrogen-low` in Settings Drawer, or wait for cooldown (auto-handled for 180s). |
| `404 NOT_FOUND` on older Gemini models | Model deprecated on user's API key | `server.py` automatically cools down 404 models for 24h and falls back through `gemini-3-flash-preview` -> `gemini-2.5-flash` -> `gemini-3.1-flash-lite` -> `gemini-3.5-flash-lite`. |
| No audio devices / VU meter stays 0% | Wrong speaker/mic device or missing loopback driver | Switch between `Loa Zoom` (`speaker`), `Micro` (`mic` for offline meetings), or `Cả 2` (`hybrid`) directly in the sidebar audio card, or open Settings -> click `Quét lại thiết bị` (`POST /api/audio/refresh`) and pick the active speaker/microphone. macOS online mode requires `BlackHole 2ch`; offline mic mode works natively. |
| `ModuleNotFoundError: No module named 'audioop'` | Python 3.13/3.14 removed stdlib `audioop` | Already solved natively in `server.py` using pure-Python `array.array("h")` PCM16 processing. |
| Browser shows old UI after editing `index.html` | Stale browser cache | `server.py` sends `Cache-Control: no-store`; press `Ctrl+F5` to hard reload. |
| Port `8765` already in use | Another instance running | Change `ZOOM_RADAR_PORT=8766` in `.env` or terminate the previous `python server.py` process. |
