"""Pre-flight environment doctor for Zoom Radar Studio (for Humans & AI Agents)."""
import json
import os
import platform
import shutil
import socket
import sys


def check_port(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) != 0


def find_agy() -> str:
    found = shutil.which("agy")
    if found:
        return found
    for p in (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.EXE"),
        os.path.expanduser("~/.local/bin/agy"),
        "/usr/local/bin/agy",
        "/opt/homebrew/bin/agy",
    ):
        if p and os.path.exists(p):
            return p
    return ""


def load_dotenv(root: str):
    env_file = os.path.join(root, ".env")
    if not os.path.exists(env_file):
        return False
    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    return True


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    has_env_file = load_dotenv(root)
    port = int(os.environ.get("ZOOM_RADAR_PORT", "8765"))
    host = os.environ.get("ZOOM_RADAR_HOST", "127.0.0.1")

    report = {
        "os": platform.system(),
        "os_release": platform.release(),
        "python": platform.python_version(),
        "python_ok": sys.version_info >= (3, 10),
        "has_env_file": has_env_file,
        "has_gemini_api_key": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "has_google_genai_sdk": False,
        "agy_cli_path": find_agy(),
        "audio_backend": "none",
        "audio_devices": [],
        "mic_devices": [],
        "port": port,
        "port_available": check_port(host, port),
        "https_port": int(os.environ.get("ZOOM_RADAR_HTTPS_PORT", "8443")),
        "mobile_https_ready": False,
        "mobile_qr_ready": False,
        "lan_ips": [],
        "has_knowledge_json": os.path.exists(os.path.join(root, "knowledge.json")),
        "status": "READY",
        "actions_needed": [],
    }

    try:
        import google.genai  # noqa: F401
        report["has_google_genai_sdk"] = True
    except Exception:
        report["actions_needed"].append("Install Python SDK: pip install -r requirements.txt")

    try:
        import cryptography  # noqa: F401
        report["mobile_https_ready"] = True
    except Exception:
        report["mobile_https_ready"] = bool(shutil.which("openssl"))
    try:
        import qrcode  # noqa: F401
        report["mobile_qr_ready"] = True
    except Exception:
        report["mobile_qr_ready"] = False
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip0 = s.getsockname()[0]
        s.close()
        if ip0 and not ip0.startswith("127."):
            report["lan_ips"].append(ip0)
    except Exception:
        pass

    if platform.system() == "Windows":
        try:
            import pyaudiowpatch as pa
            report["audio_backend"] = "pyaudiowpatch (WASAPI Loopback + Microphone)"
            p = pa.PyAudio()
            report["audio_devices"] = [d["name"] for d in p.get_loopback_device_info_generator()]
            wasapi_idx = None
            for i in range(p.get_host_api_count()):
                if "wasapi" in str(p.get_host_api_info_by_index(i).get("name", "")).lower():
                    wasapi_idx = i
                    break
            mics = []
            for idx in range(p.get_device_count()):
                info = p.get_device_info_by_index(idx)
                if int(info.get("maxInputChannels", 0)) > 0 and not info.get("isLoopbackDevice", False):
                    if wasapi_idx is None or info.get("hostApi") == wasapi_idx:
                        mics.append(info["name"])
            report["mic_devices"] = mics
            p.terminate()
        except Exception as e:
            report["actions_needed"].append(f"Install Windows audio capture: pip install pyaudiowpatch ({e})")
    else:
        try:
            import pyaudio as pa
            report["audio_backend"] = "pyaudio (macOS/Linux)"
            p = pa.PyAudio()
            spks = []
            mics = []
            for i in range(p.get_device_count()):
                info = p.get_device_info_by_index(i)
                if int(info.get("maxInputChannels", 0)) > 0:
                    name = info["name"]
                    if any(k in name.lower() for k in ("blackhole", "loopback", "monitor", "soundflower", "stereo mix")):
                        spks.append(name)
                    else:
                        mics.append(name)
            report["audio_devices"] = spks
            report["mic_devices"] = mics
            p.terminate()
            if platform.system() == "Darwin" and not spks:
                report["actions_needed"].append("macOS: Install BlackHole 2ch (brew install blackhole-2ch) and create a Multi-Output Device to capture Zoom speaker audio (offline microphone works out of the box).")
        except Exception as e:
            report["actions_needed"].append(f"Install PyAudio (brew install portaudio && pip install pyaudio): {e}")

    if not report["has_gemini_api_key"] and not report["agy_cli_path"]:
        report["actions_needed"].append("Configure at least one AI engine: set GEMINI_API_KEY in .env OR install and sign in to Antigravity CLI (agy).")

    if not report["port_available"]:
        report["actions_needed"].append(f"Port {port} is already in use. Stop the existing process or set ZOOM_RADAR_PORT=8766 in .env.")

    if report["actions_needed"]:
        report["status"] = "NEEDS_SETUP"

    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["status"] == "READY" else 1)


if __name__ == "__main__":
    main()
