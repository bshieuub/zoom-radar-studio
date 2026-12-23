import array
import io
import ipaddress
import json
import math
import os
import platform
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import wave
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# Cross-platform audio capture import (Windows WASAPI Loopback -> macOS/Linux PyAudio fallback)
AUDIO_BACKEND = "none"
pyaudio = None
try:
    import pyaudiowpatch as pyaudio  # type: ignore
    AUDIO_BACKEND = "wasapi_loopback"
except Exception:
    try:
        import pyaudio  # type: ignore
        AUDIO_BACKEND = "pyaudio_standard"
    except Exception:
        AUDIO_BACKEND = "none"


def get_base_dir() -> str:
    """Resolve app directory for both standard Python and PyInstaller frozen .exe."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_dir() -> str:
    """Resolve bundled static resources (index.html, assets) for source or PyInstaller."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS  # type: ignore
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = get_base_dir()
RES_DIR = get_resource_dir()


def load_dotenv_file(env_path: str):
    """Zero-dependency .env loader so non-coders can configure GEMINI_API_KEY easily."""
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except Exception as e:
        print(f"[WARN] Could not read .env: {e}", flush=True)


load_dotenv_file(os.path.join(APP_DIR, ".env"))

SESSIONS_ROOT = os.environ.get("ZOOM_RADAR_SESSIONS_DIR", os.path.join(APP_DIR, "sessions"))
CERTS_DIR = os.path.join(APP_DIR, "certs")
SETTINGS_JSON = os.path.join(APP_DIR, "app_settings.json")
KNOWLEDGE_JSON = os.path.join(APP_DIR, "knowledge.json")
PORT = int(os.environ.get("ZOOM_RADAR_PORT", os.environ.get("ZOOM_APP_PORT", "8765")))
HTTPS_PORT = int(os.environ.get("ZOOM_RADAR_HTTPS_PORT", "8443"))
HOST = os.environ.get("ZOOM_RADAR_HOST", "0.0.0.0")
TARGET_RATE = 16000

os.makedirs(SESSIONS_ROOT, exist_ok=True)


def discover_lan_ips() -> list[dict]:
    """Discover local Wi-Fi/LAN and Tailscale/VPN IPv4 addresses for mobile phone access."""
    ips: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        primary = s.getsockname()[0]
        s.close()
        if primary and not primary.startswith("127.") and not primary.startswith("169.254."):
            ips.append(primary)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass

    result = []
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
            is_cgnat = addr in ipaddress.ip_network("100.64.0.0/10")
            label = "Tailscale / VPN" if is_cgnat else "Wi-Fi / LAN"
        except Exception:
            label = "Wi-Fi / LAN"
        result.append({"ip": ip, "label": label})
    # Put Wi-Fi / LAN ahead of VPN IPs
    result.sort(key=lambda x: (0 if x["label"] == "Wi-Fi / LAN" else 1, x["ip"]))
    return result


def ensure_local_tls_cert(lan_ips: list[str]) -> tuple[str, str]:
    """Create or reuse a local self-signed TLS cert (covering localhost + LAN IPs) for Mobile HTTPS microphone access."""
    os.makedirs(CERTS_DIR, exist_ok=True)
    cert_path = os.path.join(CERTS_DIR, "local_cert.pem")
    key_path = os.path.join(CERTS_DIR, "local_key.pem")
    meta_path = os.path.join(CERTS_DIR, "san_ips.txt")
    san_sig = ",".join(sorted(set(lan_ips)))

    if os.path.exists(cert_path) and os.path.exists(key_path) and os.path.exists(meta_path):
        try:
            if open(meta_path, "r", encoding="utf-8").read().strip() == san_sig:
                return cert_path, key_path
        except Exception:
            pass

    # Method 1: Pure Python cryptography library (zero openssl binary needed on Windows)
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name(
            [
                x509.NameAttribute(NameOID.COUNTRY_NAME, "VN"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Minh Do Zoom Radar Studio"),
                x509.NameAttribute(NameOID.COMMON_NAME, "Zoom Radar Studio Local"),
            ]
        )
        san_entries = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        for ip in lan_ips:
            try:
                san_entries.append(x509.IPAddress(ipaddress.ip_address(ip)))
            except Exception:
                pass

        now_utc = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now_utc - timedelta(days=1))
            .not_valid_after(now_utc + timedelta(days=820))
            .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
            .sign(key, hashes.SHA256())
        )
        with open(key_path, "wb") as f:
            f.write(
                key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
        with open(cert_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(meta_path, "w", encoding="utf-8") as f:
            f.write(san_sig)
        return cert_path, key_path
    except Exception as e:
        print(f"[WARN] cryptography TLS cert skipped: {e}", flush=True)

    # Method 2: Fallback to openssl binary if available
    openssl_bin = shutil.which("openssl")
    if openssl_bin:
        try:
            san_list = ["DNS:localhost", "IP:127.0.0.1"] + [f"IP:{ip}" for ip in lan_ips]
            subprocess.run(
                [
                    openssl_bin,
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-keyout",
                    key_path,
                    "-out",
                    cert_path,
                    "-days",
                    "820",
                    "-nodes",
                    "-subj",
                    "/CN=Zoom Radar Studio Local",
                    "-addext",
                    "subjectAltName=" + ",".join(san_list),
                ],
                check=True,
                capture_output=True,
            )
            with open(meta_path, "w", encoding="utf-8") as f:
                f.write(san_sig)
            return cert_path, key_path
        except Exception as e:
            print(f"[WARN] openssl TLS cert failed: {e}", flush=True)

    return "", ""


def generate_qr_svg(url_text: str) -> str:
    """Render a crisp standalone SVG QR code without requiring lxml or Pillow."""
    try:
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=1,
            border=2,
        )
        qr.add_data(url_text)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        n = len(matrix)
        rects = []
        for r, row in enumerate(matrix):
            for c, val in enumerate(row):
                if val:
                    rects.append(f'<rect x="{c}" y="{r}" width="1" height="1"/>')
        body = "".join(rects)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#FFFFFF"/>'
            f'<g fill="#181512">{body}</g>'
            f"</svg>"
        )
    except Exception:
        safe = (url_text or "").replace("&", "&amp;").replace("<", "&lt;")
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 120">'
            '<rect width="260" height="120" rx="12" fill="#FAF7F0" stroke="#D6CCB6"/>'
            '<text x="130" y="54" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#181512">Chua cai thu vien qrcode</text>'
            f'<text x="130" y="76" text-anchor="middle" font-family="monospace" font-size="10" fill="#0D7580">{safe[:36]}</text>'
            "</svg>"
        )


class CloudflareTunnelManager:
    """Optional 1-click Cloudflare Quick Tunnel for trusted HTTPS over 4G/5G anywhere."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.url = ""
        self.error = ""

    def has_binary(self) -> bool:
        return bool(shutil.which("cloudflared"))

    def start(self, local_port: int) -> dict:
        with self.lock:
            if self.proc is not None and self.proc.poll() is None and self.url:
                return {"ok": True, "url": self.url}
            bin_path = shutil.which("cloudflared")
            if not bin_path:
                self.error = "Chua cai cloudflared (chay: winget install Cloudflare.cloudflared)."
                return {"ok": False, "error": self.error}
            self._stop_unlocked()
            self.url = ""
            self.error = ""
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.proc = subprocess.Popen(
                [bin_path, "tunnel", "--url", f"http://127.0.0.1:{local_port}", "--no-autoupdate"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            found_ev = threading.Event()

            def _reader(p):
                try:
                    for line in p.stdout:
                        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
                        if m:
                            self.url = m.group(0)
                            found_ev.set()
                            print(f"[TUNNEL] Cloudflare HTTPS ready: {self.url}", flush=True)
                except Exception:
                    pass

            threading.Thread(target=_reader, args=(self.proc,), daemon=True).start()

        found_ev.wait(timeout=14.0)
        with self.lock:
            if self.url:
                return {"ok": True, "url": self.url}
            self.error = "Khong lay duoc link trycloudflare.com (kiem tra ket noi mang)."
            return {"ok": False, "error": self.error}

    def _stop_unlocked(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.url = ""

    def stop(self):
        with self.lock:
            self._stop_unlocked()


TUNNEL = CloudflareTunnelManager()
HTTPS_RUNTIME = {"enabled": False, "port": HTTPS_PORT}


def find_agy_bin() -> str:
    """Auto-detect official Google Antigravity CLI across Windows, macOS, and Linux."""
    found = shutil.which("agy")
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.EXE"),
        os.path.expanduser("~/.local/bin/agy"),
        "/usr/local/bin/agy",
        "/opt/homebrew/bin/agy",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return ""


def sanitize_text(txt: str) -> str:
    if not txt:
        return ""
    return txt.replace("\u2014", " - ").replace("\u2013", "-").strip()


def clean_transcript_text(txt: str) -> str:
    txt = sanitize_text(txt)
    if not txt:
        return ""
    txt = re.sub(r"^(Dưới đây là[^\n:]*:\s*\n+)", "", txt, flags=re.I)
    txt = re.sub(r"\[\s*\d+m\d+s\d*ms\s*-\s*\d+m\d+s\d*ms\s*\]\s*", "", txt)
    txt = re.sub(r"<noise>", "", txt, flags=re.I)
    txt = re.sub(r"\b(cái|của|cho|và|là|thì|nó|mà|để)(?:\s+\1){2,}\b", r"\1", txt, flags=re.I)

    cleaned_lines = []
    for raw_line in txt.splitlines():
        ln = raw_line.strip()
        if not ln:
            continue
        body = re.sub(r"^\[(NAM|NỮ|NU)\]\s*:?\s*", "", ln, flags=re.I).strip()
        if not body:
            continue
        if re.fullmatch(r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}", body):
            continue
        ln = re.sub(r"^\[NU\]\s*:?", "[NỮ]:", ln, flags=re.I)
        cleaned_lines.append(ln)
    return "\n".join(cleaned_lines).strip()


def extract_json_object(raw: str):
    if not raw:
        return None
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(s[start : end + 1])
    except Exception:
        return None


def parse_hms_to_sec(ts: str) -> int:
    try:
        parts = ts.strip().split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except Exception:
        return 0


def pcm16_to_16k_mono_samples(
    raw_bytes: bytes,
    src_rate: int,
    src_channels: int,
    normalize_mic: bool = False,
):
    """Pure-Python PCM16 stereo->mono mix and 16kHz downsample (no audioop dependency).
    Returns (samples_array, pre_gain_rms). If normalize_mic is True and speech RMS is
    detected, applies gentle capped auto-gain for distant voices in offline rooms.
    """
    usable = len(raw_bytes) - (len(raw_bytes) % (2 * src_channels))
    if usable <= 0:
        return array.array("h"), 0.0
    samples = array.array("h")
    samples.frombytes(raw_bytes[:usable])
    if not samples:
        return array.array("h"), 0.0

    if src_channels == 1:
        mono = samples
    elif src_channels == 2:
        mono = array.array("h", ((samples[i] + samples[i + 1]) // 2 for i in range(0, len(samples), 2)))
    else:
        mono = array.array("h", (samples[i] for i in range(0, len(samples), src_channels)))

    sq_sum = 0
    peak = 0
    for v in mono:
        sq_sum += v * v
        av = -v if v < 0 else v
        if av > peak:
            peak = av
    rms = math.sqrt(sq_sum / len(mono)) if mono else 0.0

    if src_rate != TARGET_RATE:
        ratio = src_rate / TARGET_RATE
        if abs(ratio - round(ratio)) < 1e-6:
            ds = array.array("h", mono[:: int(round(ratio))])
        else:
            out_len = int(len(mono) / ratio)
            ds = array.array("h", (mono[min(len(mono) - 1, int(i * ratio))] for i in range(out_len)))
    else:
        ds = mono

    if normalize_mic and rms >= 35.0 and peak > 0:
        target_rms = 2400.0
        gain = min(4.0, max(1.0, target_rms / rms))
        headroom_cap = 29000.0 / peak
        gain = min(gain, headroom_cap)
        if gain > 1.08:
            ds = array.array(
                "h",
                (max(-32768, min(32767, int(v * gain))) for v in ds),
            )

    return ds, rms


def samples_to_wav_bytes(samples: array.array) -> bytes:
    if not samples:
        return b""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_RATE)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


def mix_pcm16_samples(a: array.array, b: array.array) -> array.array:
    """Safely mix two 16kHz mono PCM16 streams of similar duration with soft clamping."""
    if not a:
        return b
    if not b:
        return a
    len_a, len_b = len(a), len(b)
    n = max(len_a, len_b)
    out = array.array("h", [0] * n)
    common = min(len_a, len_b)
    for i in range(common):
        v = a[i] + b[i]
        if v > 32767:
            v = 32767
        elif v < -32768:
            v = -32768
        out[i] = v
    if len_a > common:
        for i in range(common, len_a):
            out[i] = a[i]
    elif len_b > common:
        for i in range(common, len_b):
            out[i] = b[i]
    return out


def pcm16_to_16k_mono_wav(raw_bytes: bytes, src_rate: int, src_channels: int, normalize_mic: bool = False):
    ds, rms = pcm16_to_16k_mono_samples(raw_bytes, src_rate, src_channels, normalize_mic=normalize_mic)
    if not ds:
        return b"", 0.0
    return samples_to_wav_bytes(ds), rms


def compute_rms_fast(raw_bytes: bytes, src_channels: int) -> float:
    usable = len(raw_bytes) - (len(raw_bytes) % (2 * src_channels))
    if usable <= 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(raw_bytes[:usable])
    if not samples:
        return 0.0
    step = max(1, src_channels * 4)
    sq_sum = 0
    cnt = 0
    for i in range(0, len(samples), step):
        v = samples[i]
        sq_sum += v * v
        cnt += 1
    return math.sqrt(sq_sum / cnt) if cnt else 0.0


def load_knowledge_modules() -> list[dict]:
    """Load optional user-provided Tier-3 keyword fact-check modules from knowledge.json."""
    if not os.path.exists(KNOWLEDGE_JSON):
        return []
    try:
        with open(KNOWLEDGE_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("modules"), list):
            items = data["modules"]
        elif isinstance(data, list):
            items = data
        else:
            return []
        valid = []
        for mod in items:
            if not isinstance(mod, dict):
                continue
            kws = [str(k).strip().lower() for k in (mod.get("keywords") or []) if str(k).strip()]
            fact = sanitize_text(str(mod.get("fact") or ""))
            if kws and fact:
                valid.append({"id": str(mod.get("id") or f"mod_{len(valid)+1}"), "keywords": tuple(kws), "fact": fact})
        return valid
    except Exception as e:
        print(f"[WARN] Could not load knowledge.json: {e}", flush=True)
        return []


class AntigravityBridge:
    """Official Antigravity CLI (agy) persistent stream-json bridge."""

    def __init__(self, model_slug: str = "gemini-4-hydrogen-low", max_turns: int = 14, on_state=None):
        self.agy_bin = find_agy_bin()
        self.model_slug = model_slug
        self.max_turns = max_turns
        self.on_state = on_state
        self.lock = threading.Lock()
        self.proc = None
        self.turns = 0
        self.state = "idle"
        self.last_error = ""
        if not self.agy_bin:
            self.state = "unavailable"

    def _set_state(self, st: str, err: str = ""):
        self.state = st
        self.last_error = err
        if self.on_state:
            try:
                self.on_state(st, self.model_slug, err)
            except Exception:
                pass

    def _kill_proc_unlocked(self):
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
            self.turns = 0

    def _ensure_proc_unlocked(self):
        if not self.agy_bin:
            raise RuntimeError("Khong tim thay agy CLI tren may.")
        if self.proc is not None and self.proc.poll() is None and self.turns < self.max_turns:
            return
        self._kill_proc_unlocked()
        cmd = [
            self.agy_bin,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            self.model_slug,
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        self.turns = 0

    def _ask_unlocked(self, prompt: str) -> str:
        self._ensure_proc_unlocked()
        msg = {"event": "user", "message": {"content": prompt}}
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("event") == "result":
                res = ev.get("result", {})
                status = res.get("status", "")
                self.turns += 1
                if status != "SUCCESS":
                    err_msg = res.get("error") or f"agy status={status}"
                    self._kill_proc_unlocked()
                    raise RuntimeError(err_msg)
                return sanitize_text(res.get("response", ""))
        stderr_tail = ""
        try:
            stderr_tail = (self.proc.stderr.read() or "").strip()[:300]
        except Exception:
            pass
        self._kill_proc_unlocked()
        raise RuntimeError(f"agy EOF: {stderr_tail}")

    def warmup_async(self):
        if not self.agy_bin:
            return

        def _run():
            with self.lock:
                self._set_state("warming")
                try:
                    self._ask_unlocked("Tra loi dung 1 tu: OK")
                    self._set_state("ready")
                    print(f"[AGY] Da san sang model nen tang: {self.model_slug}", flush=True)
                except Exception as e:
                    self._set_state("error", str(e)[:160])
                    print(f"[AGY WARN] Warmup failed ({self.model_slug}): {e}", flush=True)

        threading.Thread(target=_run, daemon=True).start()

    def switch_model(self, model_slug: str, warmup: bool = True):
        with self.lock:
            if model_slug == self.model_slug and self.proc is not None and self.proc.poll() is None:
                return
            self.model_slug = model_slug
            self._kill_proc_unlocked()
            self._set_state("idle")
        if warmup:
            self.warmup_async()

    def ask(self, prompt: str) -> str:
        with self.lock:
            try:
                out = self._ask_unlocked(prompt)
                if self.state != "ready":
                    self._set_state("ready")
                return out
            except Exception:
                self._kill_proc_unlocked()
                try:
                    out = self._ask_unlocked(prompt)
                    self._set_state("ready")
                    return out
                except Exception as e2:
                    self._set_state("error", str(e2)[:160])
                    raise RuntimeError(str(e2))

    def close(self):
        with self.lock:
            self._kill_proc_unlocked()


class RealtimeEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.memory_lock = threading.Lock()
        self.radar_lock = threading.Lock()
        self.sse_clients: list[queue.Queue] = []
        self.segments: list[dict] = []
        self.radar_cards: list[dict] = []
        self.devices: list[dict] = []
        self.speaker_devices: list[dict] = []
        self.mic_devices: list[dict] = []
        self._raw_speaker_infos: list[dict] = []
        self._raw_mic_infos: list[dict] = []
        self.running = True
        self.stop_event = threading.Event()
        self.knowledge_modules = load_knowledge_modules()

        # Session directories (clean, portable, relative to ./sessions/)
        self.session_dir = self._resolve_initial_session_dir()
        self.chunks_dir = os.path.join(self.session_dir, "chunks")
        self.transcript_txt = os.path.join(self.session_dir, "live_transcript.txt")
        self.memory_json = os.path.join(self.session_dir, "meeting_memory.json")
        os.makedirs(self.chunks_dir, exist_ok=True)

        # Smart defaults based on what is installed on the user's machine
        has_agy = bool(find_agy_bin())
        self.audio_mode = "speaker"  # speaker | mic | hybrid
        self.selected_device = "auto"
        self.selected_mic = "auto"
        self.mic_gain_boost = True
        self.model_name = "agy:gemini-4-hydrogen-low" if has_agy else "gemini-3-flash-preview"
        self.copilot_engine = "agy:gemini-4-hydrogen-low" if has_agy else "api:gemini-3-flash-preview"
        self.speed_preset = "agy_long" if has_agy else "balanced"
        self.min_chunk_sec = 22.0 if has_agy else 6.0
        self.max_chunk_sec = 30.0 if has_agy else 11.0
        self.auto_radar = True
        self.use_bg_context = bool(self.knowledge_modules)
        self.custom_meeting_brief = ""
        self.glossary_terms = ""

        self.silence_cut_sec = 0.65
        self.silence_rms_threshold = 90.0
        self.seq = 0
        self.radar_seq = 0
        self.last_radar_seg_id = 0
        self.last_radar_mono = 0.0
        self.active_device_name = "Đang dò tìm nguồn âm thanh..."
        self.active_device_kind = "speaker"
        self.task_q: queue.Queue = queue.Queue()
        self.gemini_client = self._init_gemini()
        self._whisper_model = None
        self._model_cooldown: dict[str, float] = {}
        self.chunk_map: dict = {}
        self.buf_lock = threading.Lock()
        self.audio_lock = threading.Lock()
        self.active_streams: list = []
        self.pa = None

        self.meeting_memory = self._empty_memory()

        self._load_settings()
        self._load_existing_transcript()
        self._load_memory()
        self.last_radar_seg_id = self.seq

        copilot_slug = (
            self.copilot_engine.split(":", 1)[1]
            if self.copilot_engine.startswith("agy:")
            else "gemini-4-hydrogen-low"
        )
        audio_slug = (
            self.model_name.split(":", 1)[1]
            if self.model_name.startswith("agy:")
            else "gemini-4-hydrogen-low"
        )
        self.agy_copilot = AntigravityBridge(
            model_slug=copilot_slug,
            max_turns=12,
            on_state=self._on_agy_copilot_state,
        )
        self.agy_audio = AntigravityBridge(
            model_slug=audio_slug,
            max_turns=10,
        )

    def _empty_memory(self) -> dict:
        return {
            "current_topic": "Đang lắng nghe và theo dõi chủ đề cuộc họp...",
            "resolved_points": [],
            "partner_claims": [],
            "open_unresolved": [],
            "asked_questions": [],
            "last_summarized_id": 0,
            "updated_at": "",
        }

    def _resolve_initial_session_dir(self) -> str:
        env_dir = os.environ.get("ZOOM_RADAR_SESSION_DIR", "").strip()
        if env_dir:
            return env_dir
        # Reuse today's latest session if one exists, otherwise create a fresh one
        today_prefix = datetime.now().strftime("session_%Y-%m-%d_")
        try:
            existing = sorted(
                d for d in os.listdir(SESSIONS_ROOT)
                if d.startswith(today_prefix) and os.path.isdir(os.path.join(SESSIONS_ROOT, d))
            )
            if existing:
                return os.path.join(SESSIONS_ROOT, existing[-1])
        except Exception:
            pass
        return os.path.join(SESSIONS_ROOT, datetime.now().strftime("session_%Y-%m-%d_%H%M"))

    def start_new_session(self) -> str:
        """Archive current meeting safely on disk and open a clean new session."""
        new_dir = os.path.join(SESSIONS_ROOT, datetime.now().strftime("session_%Y-%m-%d_%H%M%S"))
        os.makedirs(os.path.join(new_dir, "chunks"), exist_ok=True)
        with self.lock:
            self.session_dir = new_dir
            self.chunks_dir = os.path.join(new_dir, "chunks")
            self.transcript_txt = os.path.join(new_dir, "live_transcript.txt")
            self.memory_json = os.path.join(new_dir, "meeting_memory.json")
            self.segments = []
            self.seq = 0
            self.last_radar_seg_id = 0
            with open(self.transcript_txt, "w", encoding="utf-8") as f:
                f.write("# LIVE MEETING TRANSCRIPT - ZOOM RADAR STUDIO\n")
                f.write(f"Bat dau ghi: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        with self.radar_lock:
            self.radar_cards = []
            self.radar_seq = 0
            self.last_radar_mono = 0.0
        with self.memory_lock:
            self.meeting_memory = self._empty_memory()
            self._save_memory()
            mem_copy = json.loads(json.dumps(self.meeting_memory, ensure_ascii=False))
        self.broadcast("session_reset", {"transcript_path": self.transcript_txt, "memory": mem_copy})
        print(f"[SESSION] Da tao phien hop moi: {self.session_dir}", flush=True)
        return self.transcript_txt

    def _load_settings(self):
        if not os.path.exists(SETTINGS_JSON):
            self._save_settings()
            return
        try:
            with open(SETTINGS_JSON, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            mode = str(cfg.get("audio_mode", self.audio_mode))
            if mode in ("speaker", "mic", "hybrid"):
                self.audio_mode = mode
            self.selected_device = cfg.get("selected_device", self.selected_device)
            self.selected_mic = cfg.get("selected_mic", self.selected_mic)
            self.mic_gain_boost = bool(cfg.get("mic_gain_boost", self.mic_gain_boost))
            self.model_name = cfg.get("model_name", self.model_name)
            self.copilot_engine = cfg.get("copilot_engine", self.copilot_engine)
            self.speed_preset = cfg.get("speed_preset", self.speed_preset)
            self.min_chunk_sec = float(cfg.get("min_chunk_sec", self.min_chunk_sec))
            self.max_chunk_sec = float(cfg.get("max_chunk_sec", self.max_chunk_sec))
            self.auto_radar = bool(cfg.get("auto_radar", self.auto_radar))
            self.use_bg_context = bool(cfg.get("use_bg_context", self.use_bg_context))
            self.custom_meeting_brief = str(cfg.get("custom_meeting_brief", self.custom_meeting_brief))
            self.glossary_terms = str(cfg.get("glossary_terms", self.glossary_terms))
        except Exception as e:
            print(f"[WARN] Load settings failed: {e}", flush=True)

    def _save_settings(self):
        try:
            cfg = {
                "audio_mode": self.audio_mode,
                "selected_device": self.selected_device,
                "selected_mic": self.selected_mic,
                "mic_gain_boost": self.mic_gain_boost,
                "model_name": self.model_name,
                "copilot_engine": self.copilot_engine,
                "speed_preset": self.speed_preset,
                "min_chunk_sec": self.min_chunk_sec,
                "max_chunk_sec": self.max_chunk_sec,
                "auto_radar": self.auto_radar,
                "use_bg_context": self.use_bg_context,
                "custom_meeting_brief": self.custom_meeting_brief,
                "glossary_terms": self.glossary_terms,
            }
            with open(SETTINGS_JSON, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Save settings failed: {e}", flush=True)

    def _meeting_context_label(self) -> str:
        if self.audio_mode == "mic":
            return "cuộc họp trực tiếp (offline thu qua micro laptop)"
        if self.audio_mode == "hybrid":
            return "cuộc họp kết hợp trực tuyến và trực tiếp (loa hệ thống + micro laptop)"
        return "cuộc họp trực tuyến (Zoom/Meet/Teams)"

    def _listening_status_text(self) -> str:
        if not self.running:
            return "Đang tạm dừng"
        if self.audio_mode == "mic":
            return "Đang nghe từ micro laptop (Họp Offline)..."
        if self.audio_mode == "hybrid":
            return "Đang nghe song song Loa Zoom + Micro..."
        return "Đang nghe âm thanh loa cuộc họp..."

    def _load_memory(self):
        if not os.path.exists(self.memory_json):
            return
        try:
            with open(self.memory_json, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k in self.meeting_memory:
                    if k in data:
                        self.meeting_memory[k] = data[k]
        except Exception as e:
            print(f"[WARN] Load memory failed: {e}", flush=True)

    def _save_memory(self):
        try:
            with open(self.memory_json, "w", encoding="utf-8") as f:
                json.dump(self.meeting_memory, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] Save memory failed: {e}", flush=True)

    def _on_agy_copilot_state(self, state: str, model_slug: str, err: str):
        self.broadcast("agy_status", {"state": state, "model": model_slug, "error": err})

    def _init_gemini(self):
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return None
        try:
            from google import genai
            return genai.Client(api_key=api_key)
        except Exception as e:
            print(f"[WARN] Gemini init failed: {e}", flush=True)
            return None

    def _load_existing_transcript(self):
        if not os.path.exists(self.transcript_txt):
            with open(self.transcript_txt, "w", encoding="utf-8") as f:
                f.write("# LIVE MEETING TRANSCRIPT - ZOOM RADAR STUDIO\n")
                f.write(f"Bat dau ghi: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            return
        try:
            with open(self.transcript_txt, "r", encoding="utf-8") as f:
                raw = f.read()
            pattern = re.compile(
                r"\[(\d{2}:\d{2}:\d{2}) - (\d{2}:\d{2}:\d{2})\] \(#(\d+) \| ([^|]+) \| ([^)]+)\)\n(.*?)(?=\n\[|\Z)",
                re.S,
            )
            for m in pattern.finditer(raw):
                start_ts, end_ts, num, dev, eng, body = m.groups()
                body = sanitize_text(body)
                if not body:
                    continue
                self.seq += 1
                self.segments.append(
                    {
                        "id": self.seq,
                        "start": start_ts,
                        "end": end_ts,
                        "device": dev.strip(),
                        "engine": eng.strip(),
                        "text": body,
                    }
                )
        except Exception as e:
            print(f"[WARN] Load existing transcript error: {e}", flush=True)

    def broadcast(self, event_type: str, payload: dict):
        msg = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self.lock:
            dead = []
            for q in self.sse_clients:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for d in dead:
                self.sse_clients.remove(d)

    def add_client(self) -> queue.Queue:
        q = queue.Queue(maxsize=200)
        with self.lock:
            self.sse_clients.append(q)
        return q

    def remove_client(self, q: queue.Queue):
        with self.lock:
            if q in self.sse_clients:
                self.sse_clients.remove(q)

    def _is_model_cooled(self, model_id: str) -> bool:
        return time.monotonic() < self._model_cooldown.get(model_id, 0.0)

    def _mark_model_error(self, model_id: str, err: Exception):
        msg = str(err)
        if "404" in msg or "NOT_FOUND" in msg:
            self._model_cooldown[model_id] = time.monotonic() + 86400.0
        elif "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            self._model_cooldown[model_id] = time.monotonic() + 180.0
        elif "503" in msg or "UNAVAILABLE" in msg:
            self._model_cooldown[model_id] = time.monotonic() + 30.0

    def _call_fast_llm(self, prompt: str, prefer_agy: bool = False):
        if prefer_agy and self.agy_copilot.agy_bin:
            try:
                out = self.agy_copilot.ask(prompt)
                return out, f"Antigravity · {self.agy_copilot.model_slug}"
            except Exception as e:
                print(f"[WARN] Antigravity call failed, fallback API: {e}", flush=True)

        if self.gemini_client:
            for m in ("gemini-3-flash-preview", "gemini-2.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
                if self._is_model_cooled(m) and m != "gemini-3.5-flash-lite":
                    continue
                try:
                    resp = self.gemini_client.models.generate_content(model=m, contents=prompt)
                    return sanitize_text(resp.text or ""), f"Gemini API · {m}"
                except Exception as e:
                    self._mark_model_error(m, e)
                    continue

        if not prefer_agy and self.agy_copilot.agy_bin:
            out = self.agy_copilot.ask(prompt)
            return out, f"Antigravity · {self.agy_copilot.model_slug}"

        raise RuntimeError("Chua co GEMINI_API_KEY hoac agy CLI san sang. Hay xem README.md de cau hinh.")

    # ---------- 3-TIER DYNAMIC CONTEXT ----------
    def _get_live_window(self, minutes: float = 3.5, min_segs: int = 3, max_segs: int = 16):
        with self.lock:
            if not self.segments:
                return []
            latest_sec = parse_hms_to_sec(self.segments[-1]["end"])
            cutoff = latest_sec - int(minutes * 60)
            chosen = []
            for seg in reversed(self.segments):
                s_sec = parse_hms_to_sec(seg["start"])
                if len(chosen) < min_segs or (s_sec >= cutoff and len(chosen) < max_segs):
                    chosen.append(seg)
                else:
                    break
            chosen.reverse()
            return chosen

    def _match_background_facts(self, live_text: str) -> str:
        if not self.use_bg_context or not self.knowledge_modules:
            return ""
        low = (live_text or "").lower()
        hits = []
        for mod in self.knowledge_modules:
            if any(kw in low for kw in mod["keywords"]):
                hits.append("- " + mod["fact"])
        return "\n".join(hits)

    def _format_memory_block(self) -> str:
        with self.memory_lock:
            mem = dict(self.meeting_memory)
        lines = [f"- Chủ đề hiện tại: {mem.get('current_topic', '')}"]
        claims = mem.get("partner_claims") or []
        if claims:
            lines.append("- Cam kết / phát biểu đáng chú ý từ đầu buổi:")
            for c in claims[-12:]:
                lines.append(f"  * {c}")
        resolved = mem.get("resolved_points") or []
        if resolved:
            lines.append("- Các nội dung đã giải thích / đã chốt (KHÔNG hỏi lặp lại):")
            for r in resolved[-8:]:
                lines.append(f"  * {r}")
        open_u = mem.get("open_unresolved") or []
        if open_u:
            lines.append("- Điểm đối tác còn né tránh / chưa rõ:")
            for o in open_u[-6:]:
                lines.append(f"  * {o}")
        asked = mem.get("asked_questions") or []
        if asked:
            lines.append("- Góc câu hỏi đã gợi ý gần đây (tránh lặp nguyên văn):")
            for a in asked[-6:]:
                lines.append(f"  * {a}")
        return "\n".join(lines)

    def update_meeting_memory(self, force: bool = False) -> bool:
        with self.lock:
            all_segs = list(self.segments)
        if not all_segs:
            return False

        with self.memory_lock:
            last_id = int(self.meeting_memory.get("last_summarized_id", 0))
            if not force and (all_segs[-1]["id"] - last_id) < 6:
                return False
            snapshot_mem = json.loads(json.dumps(self.meeting_memory, ensure_ascii=False))

        new_segs = [s for s in all_segs if s["id"] > last_id]
        if not new_segs:
            return False

        substantive = [
            s for s in new_segs
            if len(re.sub(r"\[(NAM|NỮ|NU)\]\s*:?", "", s["text"]).strip()) >= 12
        ]
        if not substantive:
            with self.memory_lock:
                self.meeting_memory["last_summarized_id"] = all_segs[-1]["id"]
                self._save_memory()
            return False

        batch_size = 75
        mem = snapshot_mem
        for i in range(0, len(substantive), batch_size):
            batch = substantive[i : i + batch_size]
            convo = "\n".join(f"[{s['start']}] {s['text']}" for s in batch)
            prompt = (
                f"Bạn là hệ thống nén bộ nhớ cho {self._meeting_context_label()}. "
                "Hãy cập nhật Sổ Ký Ức cuộc họp (JSON) bằng cách hợp nhất BỘ NHỚ CŨ và ĐOẠN HỘI THOẠI MỚI bên dưới.\n"
                "YÊU CẦU:\n"
                "- current_topic: 1 câu ngắn gọn mô tả chủ đề đang bàn ở cuối đoạn mới.\n"
                "- resolved_points: tối đa 10 gạch đầu dòng các ý đã giải thích xong hoặc đã chốt.\n"
                "- partner_claims: tối đa 14 tuyên bố / cam kết / con số quan trọng đã nêu kèm mốc giờ [HH:MM].\n"
                "- open_unresolved: tối đa 7 điểm trả lời vòng vo, né tránh hoặc chưa làm rõ.\n"
                "- Giữ tiếng Việt tự nhiên, TUYỆT ĐỐI KHÔNG dùng dấu em-dash, chỉ trả về DUY NHẤT 1 JSON object hợp lệ.\n\n"
                f"=== BỘ NHỚ CŨ ===\n{json.dumps(mem, ensure_ascii=False)}\n\n"
                f"=== ĐOẠN HỘI THOẠI MỚI ({batch[0]['start']} - {batch[-1]['end']}) ===\n{convo}\n\n"
                'Trả về đúng schema JSON: {"current_topic":"...","resolved_points":["..."],"partner_claims":["[HH:MM] ..."],"open_unresolved":["..."]}'
            )
            try:
                raw, _ = self._call_fast_llm(prompt, prefer_agy=False)
                parsed = extract_json_object(raw)
                if isinstance(parsed, dict):
                    mem["current_topic"] = sanitize_text(str(parsed.get("current_topic") or mem["current_topic"]))
                    if isinstance(parsed.get("resolved_points"), list):
                        mem["resolved_points"] = [sanitize_text(str(x)) for x in parsed["resolved_points"] if str(x).strip()][:10]
                    if isinstance(parsed.get("partner_claims"), list):
                        mem["partner_claims"] = [sanitize_text(str(x)) for x in parsed["partner_claims"] if str(x).strip()][:14]
                    if isinstance(parsed.get("open_unresolved"), list):
                        mem["open_unresolved"] = [sanitize_text(str(x)) for x in parsed["open_unresolved"] if str(x).strip()][:7]
            except Exception as e:
                print(f"[WARN] Memory update batch failed: {e}", flush=True)
                return False

        mem["last_summarized_id"] = all_segs[-1]["id"]
        mem["updated_at"] = datetime.now().strftime("%H:%M:%S")
        with self.memory_lock:
            self.meeting_memory.update(mem)
            self._save_memory()
            mem_copy = json.loads(json.dumps(self.meeting_memory, ensure_ascii=False))
        self.broadcast("memory", mem_copy)
        return True

    def generate_radar_card(self, source: str = "auto", engine_mode: str = "fast"):
        t0 = time.time()
        live_segs = self._get_live_window(minutes=3.5, min_segs=3, max_segs=14)
        if not live_segs:
            return None

        live_convo = "\n".join(f"[{s['start']}] {s['text']}" for s in live_segs)
        time_range = f"{live_segs[0]['start']} - {live_segs[-1]['end']}"
        memory_block = self._format_memory_block()
        bg_block = self._match_background_facts(live_convo)

        brief_line = (
            f"Mục tiêu cuộc họp do người dùng đặt: {self.custom_meeting_brief.strip()}\n"
            if self.custom_meeting_brief.strip()
            else f"Bối cảnh: Người dùng đang tham gia {self._meeting_context_label()} cần soi điểm hở logic, mâu thuẫn phát biểu và gợi ý câu hỏi phản biện sắc bén ngay lập tức.\n"
        )
        bg_section = (
            f"\n=== TẦNG 3: KHO ĐỐI CHIẾU NỀN KHỚP TỪ KHÓA (5% - CHỈ DÙNG NẾU THẬT SỰ TRÙNG Ý ĐANG NÓI) ===\n{bg_block}\n"
            if bg_block
            else ""
        )

        prompt = (
            f"Bạn là Radar Phản Biện Realtime cho người đang tham gia {self._meeting_context_label()}. "
            "KHÔNG gọi bất kỳ tool hay đọc file nào, chỉ phân tích từ dữ liệu dưới đây.\n"
            f"{brief_line}\n"
            "NGUYÊN TẮC SỐNG CÒN:\n"
            "1. BÁM SÁT 100% ĐOẠN VỪA NÓI Ở TẦNG 1 (trọng tâm 80%). Tuyệt đối KHÔNG bẻ lái sang chủ đề cũ nếu cuộc họp đã chuyển hướng.\n"
            "2. Soi 2 loại điểm hở REALTIME: (a) Lỗ hổng logic/vận hành/dòng tiền/pháp lý ngay trong câu vừa nói; (b) Mâu thuẫn trực diện với phát biểu trước đó trong Sổ Ký Ức Tầng 2 (ghi rõ mốc giờ nếu có).\n"
            "3. Nếu đoạn vừa nói thuần túy trao đổi bình thường chưa có mâu thuẫn, để mảng alerts rỗng [] và status_ok = true. KHÔNG bịa mâu thuẫn.\n"
            "4. Đưa ra 4 đến 5 câu hỏi ngược SẮC, NGẮN GỌN (1-2 câu), bám sát mạch vừa nói để đọc hỏi ngay, chia đa góc độ: 'Vận hành / KPI', 'Tiền / Pháp lý', 'Thực chứng / Demo', 'Kỹ thuật / Sản phẩm', 'Câu nối mềm'. KHÔNG lặp câu đã hỏi ở Tầng 2.\n"
            "5. TUYỆT ĐỐI KHÔNG dùng dấu em-dash. Trả về DUY NHẤT 1 JSON object hợp lệ.\n\n"
            f"=== TẦNG 1: ĐOẠN VỪA NÓI TRỰC TIẾP ({time_range}) - TRỌNG TÂM 80% ===\n{live_convo}\n\n"
            f"=== TẦNG 2: SỔ KÝ ỨC CUỘC HỌP TỪ ĐẦU BUỔI - TRỌNG TÂM 15% ===\n{memory_block}\n"
            f"{bg_section}\n"
            "Trả về đúng cấu trúc JSON sau:\n"
            '{\n'
            '  "topic": "1 dòng ngắn chủ đề ngay lúc này",\n'
            '  "summary": "1-2 câu tóm gọn điều họ vừa nói",\n'
            '  "status_ok": false,\n'
            '  "alerts": [\n'
            '    {"kind": "contradiction", "title": "Mâu thuẫn với phát biểu trước", "detail": "..."},\n'
            '    {"kind": "gap", "title": "Điểm hở vận hành / dòng tiền / pháp lý", "detail": "..."}\n'
            '  ],\n'
            '  "questions": [\n'
            '    {"tag": "Thực chứng / Demo", "q": "..."},\n'
            '    {"tag": "Tiền / Pháp lý", "q": "..."},\n'
            '    {"tag": "Vận hành / KPI", "q": "..."},\n'
            '    {"tag": "Kỹ thuật / Sản phẩm", "q": "..."},\n'
            '    {"tag": "Câu nối mềm", "q": "..."}\n'
            '  ],\n'
            '  "unresolved_note": "1 ý ngắn đối tác vừa né hoặc chưa rõ để ghim theo dõi (để chuỗi rỗng nếu không có)"\n'
            '}'
        )

        prefer_agy = engine_mode == "agy"
        self.broadcast("radar_status", {"text": "Đang quét Radar realtime..."})
        try:
            raw, used_engine = self._call_fast_llm(prompt, prefer_agy=prefer_agy)
        except Exception as e:
            self.broadcast("radar_status", {"text": f"Radar tạm lỗi: {str(e)[:60]}"})
            return None

        parsed = extract_json_object(raw)
        if not isinstance(parsed, dict):
            parsed = {
                "topic": "Phân tích đoạn vừa nói",
                "summary": sanitize_text(raw)[:400],
                "status_ok": True,
                "alerts": [],
                "questions": [],
                "unresolved_note": "",
            }

        alerts = []
        for a in (parsed.get("alerts") or [])[:4]:
            if isinstance(a, dict) and str(a.get("detail", "")).strip():
                alerts.append(
                    {
                        "kind": str(a.get("kind", "gap")).lower(),
                        "title": sanitize_text(str(a.get("title") or "Điểm cần lưu ý")),
                        "detail": sanitize_text(str(a.get("detail"))),
                    }
                )

        questions = []
        for q in (parsed.get("questions") or [])[:5]:
            if isinstance(q, dict) and str(q.get("q", "")).strip():
                questions.append(
                    {
                        "tag": sanitize_text(str(q.get("tag") or "Hỏi ngược")),
                        "q": sanitize_text(str(q.get("q"))),
                    }
                )

        unresolved_note = sanitize_text(str(parsed.get("unresolved_note") or ""))

        with self.radar_lock:
            self.radar_seq += 1
            card = {
                "id": self.radar_seq,
                "source": source,
                "time": datetime.now().strftime("%H:%M:%S"),
                "window": time_range,
                "engine": used_engine,
                "elapsed": round(time.time() - t0, 1),
                "topic": sanitize_text(str(parsed.get("topic") or "Diễn biến trực tiếp")),
                "summary": sanitize_text(str(parsed.get("summary") or "")),
                "status_ok": bool(parsed.get("status_ok", len(alerts) == 0)),
                "alerts": alerts,
                "questions": questions,
                "unresolved_note": unresolved_note,
            }
            self.radar_cards.insert(0, card)
            if len(self.radar_cards) > 35:
                self.radar_cards = self.radar_cards[:35]
            self.last_radar_seg_id = live_segs[-1]["id"]
            self.last_radar_mono = time.monotonic()

        mem_changed = False
        with self.memory_lock:
            if card["topic"]:
                self.meeting_memory["current_topic"] = card["topic"]
                mem_changed = True
            if questions:
                asked = list(self.meeting_memory.get("asked_questions") or [])
                for q_item in questions[:3]:
                    asked.append(q_item["q"][:110])
                self.meeting_memory["asked_questions"] = asked[-15:]
                mem_changed = True
            if unresolved_note and len(unresolved_note) >= 10:
                open_u = list(self.meeting_memory.get("open_unresolved") or [])
                if not any(unresolved_note[:25].lower() in x.lower() for x in open_u):
                    open_u.append(f"[{card['time'][:5]}] {unresolved_note}")
                    self.meeting_memory["open_unresolved"] = open_u[-8:]
                    mem_changed = True
            if mem_changed:
                self._save_memory()
                mem_copy = json.loads(json.dumps(self.meeting_memory, ensure_ascii=False))
            else:
                mem_copy = None

        self.broadcast("radar_card", card)
        if mem_copy:
            self.broadcast("memory", mem_copy)
        self.broadcast("radar_status", {"text": "Auto-Radar: Bật" if self.auto_radar else "Auto-Radar: Tắt"})
        return card

    def _radar_scheduler_loop(self):
        time.sleep(4.0)
        if not self.stop_event.is_set():
            try:
                self.update_meeting_memory(force=(self.meeting_memory.get("last_summarized_id", 0) < max(0, self.seq - 5)))
            except Exception as e:
                print(f"[WARN] Initial memory bootstrap: {e}", flush=True)

        while not self.stop_event.is_set():
            time.sleep(5.0)
            if self.stop_event.is_set():
                break
            try:
                self.update_meeting_memory(force=False)
                if not self.auto_radar or not self.running:
                    continue
                with self.lock:
                    new_segs = [s for s in self.segments if s["id"] > self.last_radar_seg_id]
                if not new_segs:
                    continue
                new_chars = sum(
                    len(re.sub(r"\[(NAM|NỮ|NU)\]\s*:?", "", s["text"]).strip()) for s in new_segs
                )
                elapsed = time.monotonic() - self.last_radar_mono
                should_fire = (new_chars >= 280 and elapsed >= 55.0) or (
                    len(new_segs) >= 2 and new_chars >= 180 and elapsed >= 80.0
                )
                if should_fire:
                    self.generate_radar_card(source="auto", engine_mode="fast")
            except Exception as e:
                print(f"[WARN] Radar scheduler: {e}", flush=True)

    # ---------- TRANSCRIPTION ----------
    def _build_stt_glossary(self) -> str:
        parts = []
        if self.audio_mode == "mic":
            parts.append(" Âm thanh thu từ micro phòng họp trực tiếp (offline), có thể có nhiều người ngồi gần hoặc xa máy tính, hãy chép rõ ràng từng lượt nói và bỏ qua tiếng ồn nền.")
        elif self.audio_mode == "hybrid":
            parts.append(" Âm thanh gộp cả loa cuộc họp và micro tại chỗ, hãy chép mạch lạc từng lượt nói theo đúng người nói.")
        if self.glossary_terms.strip():
            parts.append(f" Giữ đúng các tên riêng / thuật ngữ chuyên ngành sau nếu nghe thấy: {self.glossary_terms.strip()}.")
        return "".join(parts)

    def _transcribe_agy(self, wav_path: str, agy_model: str):
        if self.agy_audio.model_slug != agy_model:
            self.agy_audio.switch_model(agy_model, warmup=False)
        prompt = (
            f"Dung tool read_file doc file am thanh cuoc hop tai duong dan: {wav_path} . "
            "Chep nguyen van (verbatim) loi noi tieng Viet va BAT BUOC phan biet giong Nam/Nu theo song am that. "
            "Moi luot noi bat dau bang dung '[NAM]: ' (giong nam) hoac '[NỮ]: ' (giong nu)."
            f"{self._build_stt_glossary()} "
            "Chi in ra dung loi thoai, khong binh luan, khong moc thoi gian, khong dung dau em-dash. "
            "Neu chi la tap am hoac im lang tra ve dung: [IM LANG]."
        )
        out = self.agy_audio.ask(prompt)
        return clean_transcript_text(out), f"Antigravity · {agy_model}"

    def _transcribe_gemini(self, wav_bytes: bytes):
        from google.genai import types

        prompt = (
            "Chép nguyên văn (verbatim) lời nói tiếng Việt trong đoạn audio cuộc họp này và BẮT BUỘC phân biệt giọng Nam và giọng Nữ theo sóng âm thật. "
            "Mỗi lượt nói PHẢI bắt đầu đúng bằng một trong hai nhãn: '[NAM]: ' (giọng nam) hoặc '[NỮ]: ' (giọng nữ). "
            "Nếu trong đoạn có chuyển giọng giữa Nam và Nữ thì xuống dòng và ghi nhãn mới."
            f"{self._build_stt_glossary()} "
            "KHÔNG ghi mốc thời gian, KHÔNG mở đầu giới thiệu, KHÔNG lặp từ, KHÔNG dùng dấu em-dash. "
            "Nếu chỉ có tạp âm hoặc im lặng trả về đúng: [IM LANG]."
        )
        ordered = []
        if not self.model_name.startswith("agy:"):
            ordered.append(self.model_name)
        for fallback in ("gemini-3-flash-preview", "gemini-2.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
            if fallback not in ordered:
                ordered.append(fallback)

        last_err = None
        for m in ordered:
            if self._is_model_cooled(m) and m != "gemini-3.5-flash-lite":
                continue
            try:
                resp = self.gemini_client.models.generate_content(
                    model=m,
                    contents=[types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"), prompt],
                )
                return clean_transcript_text(resp.text or ""), m
            except Exception as e:
                last_err = e
                self._mark_model_error(m, e)
        raise RuntimeError(str(last_err))

    def _transcribe_whisper(self, wav_path: str):
        from faster_whisper import WhisperModel

        if self._whisper_model is None:
            self._whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
        segs, _ = self._whisper_model.transcribe(
            wav_path,
            language="vi",
            vad_filter=True,
            initial_prompt=self.glossary_terms.strip() or None,
        )
        return clean_transcript_text(" ".join(s.text.strip() for s in segs if s.text.strip()))

    def _worker_loop(self):
        while not self.stop_event.is_set():
            try:
                item = self.task_q.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            start_ts, end_ts, dev_name, wav_bytes, wav_path, rms = item
            try:
                self.broadcast("status", {"status": f"Đang chép đoạn {start_ts} - {end_ts}..."})
                with open(wav_path, "wb") as f:
                    f.write(wav_bytes)
                text = ""
                engine = ""

                if self.model_name.startswith("agy:") and self.agy_audio.agy_bin:
                    agy_m = self.model_name.split(":", 1)[1]
                    try:
                        text, engine = self._transcribe_agy(wav_path, agy_m)
                    except Exception as e:
                        print(f"[WARN] Antigravity audio fallback to Gemini API: {e}", flush=True)

                if not text and self.gemini_client is not None:
                    try:
                        text, engine = self._transcribe_gemini(wav_bytes)
                    except Exception as e:
                        print(f"[WARN] Gemini error, fallback whisper: {e}", flush=True)

                if not text:
                    try:
                        text = self._transcribe_whisper(wav_path)
                        engine = "faster-whisper-small"
                    except Exception as e:
                        print(f"[WARN] Offline whisper unavailable: {e}", flush=True)

                if text and "[IM LANG]" not in text.upper():
                    short_dev = dev_name[:22]
                    with self.lock:
                        self.seq += 1
                        seg = {
                            "id": self.seq,
                            "start": start_ts,
                            "end": end_ts,
                            "device": short_dev,
                            "engine": engine,
                            "text": text,
                        }
                        self.segments.append(seg)
                        t_path = self.transcript_txt
                    line = f"[{start_ts} - {end_ts}] (#{seg['id']:03d} | {short_dev} | {engine})\n{text}\n\n"
                    with open(t_path, "a", encoding="utf-8") as f:
                        f.write(line)
                        f.flush()
                    print(line, flush=True)
                    self.broadcast("segment", seg)
                self.broadcast("status", {"status": self._listening_status_text()})
            except Exception as e:
                print(f"[ERROR] Transcribe worker: {e}", flush=True)
                self.broadcast("status", {"status": f"Lỗi xử lý: {str(e)[:80]}"})
            finally:
                self.task_q.task_done()

    def _stop_audio_streams_unlocked(self):
        for st in self.active_streams:
            try:
                st.stop_stream()
            except Exception:
                pass
            try:
                st.close()
            except Exception:
                pass
        self.active_streams = []
        with self.buf_lock:
            self.chunk_map.clear()

    def _open_single_stream_unlocked(self, dev_info: dict, kind: str):
        if self.pa is None or pyaudio is None:
            return False
        name = dev_info["name"]
        rate = int(dev_info["defaultSampleRate"])
        raw_ch = max(1, int(dev_info["maxInputChannels"]))
        ch = min(2, raw_ch) if kind == "mic" else raw_ch
        stream_key = f"{kind}::{name}"
        frames_per_buf = 1024

        def _cb(in_data, frame_count, time_info, status):
            if self.stop_event.is_set():
                return (None, pyaudio.paComplete)
            if self.running and in_data:
                rms = compute_rms_fast(in_data, ch)
                now = time.monotonic()
                with self.buf_lock:
                    info = self.chunk_map.get(stream_key)
                    if info is not None:
                        info["bufs"].append(in_data)
                        info["last_rms"] = rms
                        info["last_seen"] = now
            return (None, pyaudio.paContinue)

        with self.buf_lock:
            self.chunk_map[stream_key] = {
                "kind": kind,
                "name": name,
                "rate": rate,
                "ch": ch,
                "bufs": [],
                "last_rms": 0.0,
                "last_seen": 0.0,
            }

        try:
            st = self.pa.open(
                format=pyaudio.paInt16,
                channels=ch,
                rate=rate,
                input=True,
                input_device_index=dev_info["index"],
                frames_per_buffer=frames_per_buf,
                stream_callback=_cb,
            )
            st.start_stream()
            self.active_streams.append(st)
            tag = "MIC" if kind == "mic" else "LOA"
            print(f"[AUDIO:{tag}] Da ket noi: {name} ({rate}Hz, {ch}ch)", flush=True)
            return True
        except Exception as e:
            with self.buf_lock:
                self.chunk_map.pop(stream_key, None)
            print(f"[WARN] Cannot open {kind} device {name}: {e}", flush=True)
            return False

    def _discover_all_devices_unlocked(self, reinit_pa: bool = False):
        if AUDIO_BACKEND == "none" or pyaudio is None:
            print("[WARN] Chua cai pyaudiowpatch (Windows) hoac pyaudio (macOS/Linux). Giao dien van chay binh thuong.", flush=True)
            self._raw_speaker_infos = []
            self._raw_mic_infos = []
            self.speaker_devices = []
            self.mic_devices = []
            self.devices = []
            return

        if reinit_pa and self.pa is not None:
            try:
                self.pa.terminate()
            except Exception:
                pass
            self.pa = None

        if self.pa is None:
            self.pa = pyaudio.PyAudio()

        speakers_raw = []
        mics_raw = []

        if AUDIO_BACKEND == "wasapi_loopback":
            wasapi_idx = None
            default_in_idx = -1
            default_out_name = ""
            try:
                for i in range(self.pa.get_host_api_count()):
                    api = self.pa.get_host_api_info_by_index(i)
                    if "wasapi" in str(api.get("name", "")).lower():
                        wasapi_idx = i
                        default_in_idx = int(api.get("defaultInputDevice", -1))
                        def_out_idx = int(api.get("defaultOutputDevice", -1))
                        if def_out_idx >= 0:
                            default_out_name = str(self.pa.get_device_info_by_index(def_out_idx).get("name", ""))
                        break
            except Exception:
                pass

            try:
                for lb in self.pa.get_loopback_device_info_generator():
                    item = dict(lb)
                    item["kind"] = "speaker"
                    item["is_default"] = bool(default_out_name and default_out_name in str(item.get("name", "")))
                    speakers_raw.append(item)
            except Exception as e:
                print(f"[WARN] Loopback discovery error: {e}", flush=True)

            try:
                for idx in range(self.pa.get_device_count()):
                    info = self.pa.get_device_info_by_index(idx)
                    if int(info.get("maxInputChannels", 0)) <= 0:
                        continue
                    if info.get("isLoopbackDevice", False):
                        continue
                    if wasapi_idx is not None and info.get("hostApi") != wasapi_idx:
                        continue
                    item = dict(info)
                    item["kind"] = "mic"
                    item["is_default"] = idx == default_in_idx
                    mics_raw.append(item)
            except Exception as e:
                print(f"[WARN] Microphone discovery error: {e}", flush=True)
        else:
            default_in_idx = -1
            try:
                default_in_idx = int(self.pa.get_default_input_device_info().get("index", -1))
            except Exception:
                pass
            for idx in range(self.pa.get_device_count()):
                info = self.pa.get_device_info_by_index(idx)
                if int(info.get("maxInputChannels", 0)) <= 0:
                    continue
                item = dict(info)
                name_low = str(item.get("name", "")).lower()
                if any(k in name_low for k in ("blackhole", "loopback", "monitor", "soundflower", "stereo mix")):
                    item["kind"] = "speaker"
                    item["is_default"] = False
                    speakers_raw.append(item)
                else:
                    item["kind"] = "mic"
                    item["is_default"] = idx == default_in_idx
                    mics_raw.append(item)

        # Put default devices first so UI dropdown feels immediately intuitive
        speakers_raw.sort(key=lambda d: (0 if d.get("is_default") else 1, d.get("name", "")))
        mics_raw.sort(key=lambda d: (0 if d.get("is_default") else 1, d.get("name", "")))

        self._raw_speaker_infos = speakers_raw
        self._raw_mic_infos = mics_raw
        self.speaker_devices = [
            {
                "name": d["name"],
                "rate": int(d["defaultSampleRate"]),
                "ch": int(d["maxInputChannels"]),
                "kind": "speaker",
                "is_default": bool(d.get("is_default")),
            }
            for d in speakers_raw
        ]
        self.mic_devices = [
            {
                "name": d["name"],
                "rate": int(d["defaultSampleRate"]),
                "ch": min(2, int(d["maxInputChannels"])),
                "kind": "mic",
                "is_default": bool(d.get("is_default")),
            }
            for d in mics_raw
        ]
        self.devices = self.speaker_devices + self.mic_devices

    def _open_streams_for_current_mode_unlocked(self):
        want_speaker = self.audio_mode in ("speaker", "hybrid")
        want_mic = self.audio_mode in ("mic", "hybrid")
        opened_speakers = 0
        opened_mics = 0

        if want_speaker:
            targets = (
                [d for d in self._raw_speaker_infos if d["name"] == self.selected_device]
                if self.selected_device != "auto"
                else list(self._raw_speaker_infos)
            )
            if not targets and self._raw_speaker_infos:
                targets = list(self._raw_speaker_infos)
            for dev in targets:
                if self._open_single_stream_unlocked(dev, "speaker"):
                    opened_speakers += 1

        if want_mic:
            targets = (
                [d for d in self._raw_mic_infos if d["name"] == self.selected_mic]
                if self.selected_mic != "auto"
                else list(self._raw_mic_infos)
            )
            if not targets and self._raw_mic_infos:
                targets = list(self._raw_mic_infos)
            for dev in targets:
                if self._open_single_stream_unlocked(dev, "mic"):
                    opened_mics += 1

        if self.audio_mode == "mic":
            self.active_device_kind = "mic"
            if opened_mics > 0:
                if self.selected_mic != "auto":
                    self.active_device_name = self.selected_mic
                else:
                    self.active_device_name = self.mic_devices[0]["name"] if self.mic_devices else "Micro"
            else:
                self.active_device_name = "Chưa thấy micro"
        elif self.audio_mode == "hybrid":
            self.active_device_kind = "hybrid"
            self.active_device_name = "Loa + Micro"
        else:
            self.active_device_kind = "speaker"
            if opened_speakers > 0:
                if self.selected_device != "auto":
                    self.active_device_name = self.selected_device
                else:
                    self.active_device_name = self.speaker_devices[0]["name"] if self.speaker_devices else "Loa"
            else:
                self.active_device_name = "Chưa thấy loa"

        if self.audio_mode == "mic" and opened_mics == 0:
            self.broadcast("status", {"status": "Không tìm thấy micro đầu vào. Hãy kiểm tra micro và bấm Quét lại thiết bị."})
        else:
            self.broadcast("status", {"status": self._listening_status_text()})

    def restart_audio_capture(self, reinit_pa: bool = False):
        # WASAPI (PortAudio) streams must be opened on the same thread that
        # initialised PyAudio; HTTP handlers run on fresh threads, so always
        # re-initialise PyAudio here to avoid "[Errno -9999] Unanticipated host error".
        with self.audio_lock:
            self._stop_audio_streams_unlocked()
            self._discover_all_devices_unlocked(reinit_pa=True)
            self._open_streams_for_current_mode_unlocked()

    def _chunk_scheduler_loop(self):
        chunk_start_mono = time.monotonic()
        chunk_start_dt = datetime.now()
        last_voice_mono = time.monotonic()
        had_voice = False
        last_level_emit = 0.0

        while not self.stop_event.is_set():
            try:
                time.sleep(0.12)
                now_mono = time.monotonic()

                if not self.running:
                    with self.buf_lock:
                        for info in self.chunk_map.values():
                            info["bufs"].clear()
                            info["last_rms"] = 0.0
                    chunk_start_mono = now_mono
                    chunk_start_dt = datetime.now()
                    had_voice = False
                    if now_mono - last_level_emit > 0.25:
                        self.broadcast(
                            "level",
                            {
                                "rms": 0,
                                "pct": 0,
                                "device": "Tạm dừng",
                                "kind": self.audio_mode,
                                "mode": self.audio_mode,
                                "running": False,
                            },
                        )
                        last_level_emit = now_mono
                    continue

                best_spk_rms = 0.0
                best_spk_name = ""
                best_mic_rms = 0.0
                best_mic_name = ""
                with self.buf_lock:
                    for info in self.chunk_map.values():
                        # Decay stale VU if callback has not fired recently (e.g. silent loopback)
                        live_rms = info["last_rms"] if (now_mono - info.get("last_seen", 0.0) <= 0.45) else 0.0
                        kind = info["kind"]
                        name = info["name"]
                        if kind == "speaker":
                            if self.selected_device != "auto" and name != self.selected_device:
                                continue
                            if live_rms >= best_spk_rms:
                                best_spk_rms = live_rms
                                best_spk_name = name
                        elif kind == "mic":
                            if self.selected_mic != "auto" and name != self.selected_mic:
                                continue
                            if live_rms >= best_mic_rms:
                                best_mic_rms = live_rms
                                best_mic_name = name

                if self.audio_mode == "mic":
                    best_live_rms = best_mic_rms
                    best_live_name = best_mic_name
                    active_kind = "mic"
                    voice_thresh = 65.0
                elif self.audio_mode == "hybrid":
                    if best_mic_rms > best_spk_rms and best_mic_rms >= 65.0:
                        best_live_rms = best_mic_rms
                        best_live_name = best_mic_name
                        active_kind = "mic"
                    else:
                        best_live_rms = max(best_spk_rms, best_mic_rms)
                        best_live_name = best_spk_name or best_mic_name
                        active_kind = "hybrid"
                    voice_thresh = 70.0
                else:
                    best_live_rms = best_spk_rms
                    best_live_name = best_spk_name
                    active_kind = "speaker"
                    voice_thresh = self.silence_rms_threshold

                if best_live_rms > voice_thresh:
                    had_voice = True
                    last_voice_mono = now_mono
                    if best_live_name:
                        self.active_device_name = best_live_name
                        self.active_device_kind = active_kind

                if now_mono - last_level_emit >= 0.16:
                    scale = 2200.0 if self.audio_mode == "mic" else 3200.0
                    pct = min(100, int((best_live_rms / scale) * 100))
                    short_name = (self.active_device_name or "Tự động")[:22]
                    self.broadcast(
                        "level",
                        {
                            "rms": round(best_live_rms, 1),
                            "pct": pct,
                            "device": short_name,
                            "kind": self.active_device_kind,
                            "mode": self.audio_mode,
                            "running": True,
                        },
                    )
                    last_level_emit = now_mono

                elapsed = now_mono - chunk_start_mono
                silence_dur = now_mono - last_voice_mono
                should_cut = False
                if elapsed >= self.max_chunk_sec:
                    should_cut = True
                elif elapsed >= self.min_chunk_sec and had_voice and silence_dur >= self.silence_cut_sec:
                    should_cut = True

                if should_cut:
                    end_dt = datetime.now()
                    start_ts = chunk_start_dt.strftime("%H:%M:%S")
                    end_ts = end_dt.strftime("%H:%M:%S")
                    snapshots = []
                    with self.buf_lock:
                        for info in self.chunk_map.values():
                            snapshots.append((info["kind"], info["name"], b"".join(info["bufs"]), info["rate"], info["ch"]))
                            info["bufs"] = []

                    chunk_start_mono = now_mono
                    chunk_start_dt = end_dt
                    had_voice = False

                    best_spk_samples = None
                    best_spk_label = ""
                    best_spk_chunk_rms = -1.0

                    best_mic_samples = None
                    best_mic_label = ""
                    best_mic_chunk_rms = -1.0

                    for kind, name, raw, rate, ch in snapshots:
                        if not raw:
                            continue
                        if kind == "speaker" and self.audio_mode in ("speaker", "hybrid"):
                            if self.selected_device != "auto" and name != self.selected_device:
                                continue
                            ds, rms = pcm16_to_16k_mono_samples(raw, rate, ch, normalize_mic=False)
                            if rms > best_spk_chunk_rms:
                                best_spk_chunk_rms = rms
                                best_spk_label = name
                                best_spk_samples = ds
                        elif kind == "mic" and self.audio_mode in ("mic", "hybrid"):
                            if self.selected_mic != "auto" and name != self.selected_mic:
                                continue
                            ds, rms = pcm16_to_16k_mono_samples(raw, rate, ch, normalize_mic=self.mic_gain_boost)
                            if rms > best_mic_chunk_rms:
                                best_mic_chunk_rms = rms
                                best_mic_label = name
                                best_mic_samples = ds

                    out_wav = b""
                    out_label = ""
                    out_rms = 0.0

                    if self.audio_mode == "speaker":
                        if best_spk_samples and best_spk_chunk_rms >= 30.0:
                            out_wav = samples_to_wav_bytes(best_spk_samples)
                            out_label = best_spk_label
                            out_rms = best_spk_chunk_rms
                    elif self.audio_mode == "mic":
                        if best_mic_samples and best_mic_chunk_rms >= 35.0:
                            out_wav = samples_to_wav_bytes(best_mic_samples)
                            out_label = f"MIC · {best_mic_label}"
                            out_rms = best_mic_chunk_rms
                    else:  # hybrid
                        spk_ok = bool(best_spk_samples) and best_spk_chunk_rms >= 30.0
                        mic_ok = bool(best_mic_samples) and best_mic_chunk_rms >= 45.0
                        if spk_ok and mic_ok:
                            mixed = mix_pcm16_samples(best_spk_samples, best_mic_samples)
                            out_wav = samples_to_wav_bytes(mixed)
                            out_label = "LOA+MIC"
                            out_rms = max(best_spk_chunk_rms, best_mic_chunk_rms)
                        elif spk_ok:
                            out_wav = samples_to_wav_bytes(best_spk_samples)
                            out_label = f"LOA · {best_spk_label}"
                            out_rms = best_spk_chunk_rms
                        elif mic_ok:
                            out_wav = samples_to_wav_bytes(best_mic_samples)
                            out_label = f"MIC · {best_mic_label}"
                            out_rms = best_mic_chunk_rms

                    if out_label and out_wav:
                        with self.lock:
                            cdir = self.chunks_dir
                        wav_path = os.path.join(cdir, f"chunk_{end_dt.strftime('%H%M%S_%f')[:10]}.wav")
                        self.task_q.put((start_ts, end_ts, out_label, out_wav, wav_path, out_rms))
            except MemoryError:
                print("[WARN] Chunk scheduler MemoryError - dropping buffered audio to keep recording alive", flush=True)
                with self.buf_lock:
                    for info in self.chunk_map.values():
                        info["bufs"].clear()
                chunk_start_mono = time.monotonic()
                chunk_start_dt = datetime.now()
                had_voice = False
                time.sleep(0.5)
            except Exception as e:
                print(f"[WARN] Chunk scheduler loop error: {e}", flush=True)
                time.sleep(0.25)

    def start(self):
        with self.audio_lock:
            self._discover_all_devices_unlocked(reinit_pa=False)
            self._open_streams_for_current_mode_unlocked()

        threading.Thread(target=self._worker_loop, daemon=True).start()
        threading.Thread(target=self._chunk_scheduler_loop, daemon=True).start()
        threading.Thread(target=self._radar_scheduler_loop, daemon=True).start()

        if self.agy_copilot.agy_bin:
            self.agy_copilot.warmup_async()
            if self.model_name.startswith("agy:"):
                self.agy_audio.warmup_async()

    def shutdown(self):
        self.stop_event.set()
        with self.audio_lock:
            self._stop_audio_streams_unlocked()
            if self.pa is not None:
                try:
                    self.pa.terminate()
                except Exception:
                    pass
                self.pa = None
        self.agy_copilot.close()
        self.agy_audio.close()

    def analyze_deep(self, mode: str = "all", custom_prompt: str = "", engine_override: str = ""):
        t0 = time.time()
        live_segs = self._get_live_window(minutes=5.0 if mode != "all" else 8.0, min_segs=4, max_segs=22)
        if not live_segs:
            return "Chưa có lời thoại nào trong phiên để phân tích.", "none", 0.0
        live_convo = "\n".join(f"[{s['start']}] {s['text']}" for s in live_segs)
        memory_block = self._format_memory_block()
        bg_block = self._match_background_facts(live_convo)

        sys_ctx = (
            f"Bạn là Cố vấn Phản biện Chiến lược trực tiếp cho người dùng đang tham gia {self._meeting_context_label()}. "
            "KHÔNG gọi bất kỳ công cụ hay đọc thêm file nào, trả lời trực tiếp ngay từ Sổ Ký Ức toàn buổi và đoạn thoại gần nhất bên dưới. "
            "BÁM SÁT diễn biến thực tế của buổi họp. "
            "QUY TẮC BẮT BUỘC: Trả lời tiếng Việt sắc bén, súc tích, dễ liếc mắt khi đang họp, TUYỆT ĐỐI KHÔNG dùng dấu em-dash."
        )
        if self.custom_meeting_brief.strip():
            sys_ctx += f"\nMục tiêu cuộc họp: {self.custom_meeting_brief.strip()}"

        if custom_prompt.strip():
            task = f"Yêu cầu cụ thể của người dùng: {custom_prompt.strip()}"
        elif mode == "all":
            task = (
                "Tổng hợp TOÀN BỘ diễn biến buổi họp từ đầu đến giờ dựa trên Sổ Ký Ức + đoạn mới nhất theo 4 mục rõ ràng:\n"
                "1) Các chặng nội dung chính & những gì đã chốt;\n"
                "2) Các cam kết / tuyên bố lớn của các bên (kèm mốc giờ nếu có);\n"
                "3) Những mâu thuẫn nội tại hoặc điểm hở lớn nhất đã lộ ra trong suốt buổi;\n"
                "4) 3 câu chốt quan trọng nhất nên đặt ra trước khi kết thúc cuộc họp."
            )
        else:
            task = (
                "Phân tích CHUYÊN SÂU chủ đề đang nói hiện tại (so sánh với Sổ Ký Ức từ đầu buổi):\n"
                "1) Bản chất vấn đề đang bàn & rủi ro ẩn đằng sau;\n"
                "2) Mâu thuẫn hoặc điểm thiếu nhất quán với các phát biểu trước đó;\n"
                "3) 4 câu hỏi phản biện sắc bén (Vận hành, Tiền/Pháp lý, Thực chứng, Câu nối mềm)."
            )

        bg_txt = f"\n\n=== KHO ĐỐI CHIẾU NỀN KHỚP TỪ KHÓA (CHỈ DÙNG NẾU TRÙNG CHỦ ĐỀ) ===\n{bg_block}" if bg_block else ""
        full_prompt = (
            f"{sys_ctx}\n\n{task}\n\n"
            f"=== SỔ KÝ ỨC TOÀN BUỔI HỌP ===\n{memory_block}\n\n"
            f"=== ĐOẠN THOẠI GẦN NHẤT ===\n{live_convo}"
            f"{bg_txt}"
        )

        chosen = (engine_override or self.copilot_engine or "agy:gemini-4-hydrogen-low").strip()
        if chosen.startswith("agy:") and self.agy_copilot.agy_bin:
            agy_slug = chosen.split(":", 1)[1]
            try:
                if self.agy_copilot.model_slug != agy_slug:
                    self.agy_copilot.switch_model(agy_slug, warmup=False)
                ans = self.agy_copilot.ask(full_prompt)
                return ans, f"Antigravity · {agy_slug}", round(time.time() - t0, 1)
            except Exception as e:
                print(f"[WARN] Antigravity deep analysis fallback API: {e}", flush=True)

        try:
            ans, used = self._call_fast_llm(full_prompt, prefer_agy=False)
            return ans, used, round(time.time() - t0, 1)
        except Exception as e:
            return f"Chưa gọi được model AI lúc này ({str(e)[:120]}). Hãy kiểm tra GEMINI_API_KEY trong .env hoặc đăng nhập agy CLI.", "error", round(time.time() - t0, 1)

    def ingest_uploaded_audio(
        self,
        raw_bytes: bytes,
        device_label: str = "Micro Điện thoại",
        start_ts: str = "",
        end_ts: str = "",
        content_type: str = "audio/wav",
        force: bool = False,
    ) -> dict:
        """Accept audio chunk uploaded from a phone browser (16kHz WAV or voice memo file) and enqueue for live transcription."""
        if not raw_bytes or len(raw_bytes) < 200:
            return {"ok": False, "queued": False, "error": "Đoạn âm thanh quá ngắn."}

        now_dt = datetime.now()
        end_label = end_ts.strip() or now_dt.strftime("%H:%M:%S")
        start_label = start_ts.strip() or (now_dt - timedelta(seconds=10)).strftime("%H:%M:%S")
        wav_bytes = b""
        rms = 0.0

        # Case 1: Standard WAV (produced directly by phone Web Audio recorder)
        if raw_bytes[:4] == b"RIFF":
            try:
                with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
                    ch = wf.getnchannels()
                    rate = wf.getframerate()
                    sw = wf.getsampwidth()
                    frames = wf.readframes(wf.getnframes())
                if sw == 2 and frames:
                    ds, rms = pcm16_to_16k_mono_samples(
                        frames, rate, ch, normalize_mic=self.mic_gain_boost
                    )
                    wav_bytes = samples_to_wav_bytes(ds)
            except Exception as e:
                return {"ok": False, "queued": False, "error": f"Không đọc được file WAV: {e}"}
        else:
            # Case 2: Mobile browser file upload / voice memo (.m4a, .webm, .ogg, .mp3) -> convert via ffmpeg
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                return {
                    "ok": False,
                    "queued": False,
                    "error": "File không phải WAV và máy tính chưa cài ffmpeg để chuyển đổi định dạng.",
                }
            ext = ".webm"
            ct = (content_type or "").lower()
            if "mp4" in ct or "m4a" in ct or "aac" in ct:
                ext = ".m4a"
            elif "ogg" in ct:
                ext = ".ogg"
            elif "mpeg" in ct or "mp3" in ct:
                ext = ".mp3"
            in_tmp = None
            out_tmp = None
            try:
                with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as fin:
                    fin.write(raw_bytes)
                    in_tmp = fin.name
                out_tmp = in_tmp + ".wav"
                subprocess.run(
                    [ffmpeg_bin, "-y", "-i", in_tmp, "-ac", "1", "-ar", str(TARGET_RATE), "-sample_fmt", "s16", out_tmp],
                    check=True,
                    capture_output=True,
                )
                conv_bytes = open(out_tmp, "rb").read()
                with wave.open(io.BytesIO(conv_bytes), "rb") as wf:
                    frames = wf.readframes(wf.getnframes())
                ds, rms = pcm16_to_16k_mono_samples(frames, TARGET_RATE, 1, normalize_mic=self.mic_gain_boost)
                wav_bytes = samples_to_wav_bytes(ds)
            except Exception as e:
                return {"ok": False, "queued": False, "error": f"Lỗi chuyển đổi âm thanh trên server: {str(e)[:100]}"}
            finally:
                for p in (in_tmp, out_tmp):
                    if p and os.path.exists(p):
                        try:
                            os.remove(p)
                        except Exception:
                            pass

        if not wav_bytes:
            return {"ok": False, "queued": False, "error": "Không trích xuất được dữ liệu âm thanh."}

        if not force and rms < 22.0:
            return {"ok": True, "queued": False, "rms": round(rms, 1), "reason": "silence"}

        with self.lock:
            cdir = self.chunks_dir
        wav_path = os.path.join(cdir, f"phone_{now_dt.strftime('%H%M%S_%f')[:10]}.wav")
        clean_dev = sanitize_text(device_label or "Micro Điện thoại")[:22]
        self.task_q.put((start_label, end_label, clean_dev, wav_bytes, wav_path, rms))
        self.broadcast("status", {"status": f"Đã nhận đoạn từ {clean_dev} ({start_label} - {end_label})..."})
        return {"ok": True, "queued": True, "rms": round(rms, 1), "device": clean_dev}


ENGINE = RealtimeEngine()


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        exc_type = sys.exc_info()[0]
        if exc_type in (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, ssl.SSLError, TimeoutError, OSError):
            return
        super().handle_error(request, client_address)


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_bytes(self, raw: bytes, content_type: str, cache_control: str = "no-store"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(raw)

    def _send_json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _build_network_payload(self) -> dict:
        lan_list = discover_lan_ips()
        urls = []
        tunnel_url = TUNNEL.url
        if tunnel_url:
            urls.append(
                {
                    "id": "tunnel",
                    "label": "Cloudflare 4G / Internet (HTTPS chuẩn)",
                    "url": tunnel_url,
                    "https": True,
                    "supports_phone_mic": True,
                    "recommended": True,
                }
            )
        for idx, item in enumerate(lan_list):
            ip = item["ip"]
            lbl = item["label"]
            if HTTPS_RUNTIME["enabled"]:
                urls.append(
                    {
                        "id": f"https_{idx}",
                        "label": f"{lbl} · HTTPS (Mở được Micro ĐT)",
                        "url": f"https://{ip}:{HTTPS_RUNTIME['port']}",
                        "https": True,
                        "supports_phone_mic": True,
                        "recommended": (not tunnel_url and idx == 0),
                    }
                )
            urls.append(
                {
                    "id": f"http_{idx}",
                    "label": f"{lbl} · HTTP (Xem & điều khiển nhanh)",
                    "url": f"http://{ip}:{PORT}",
                    "https": False,
                    "supports_phone_mic": False,
                    "recommended": (not tunnel_url and not HTTPS_RUNTIME["enabled"] and idx == 0),
                }
            )
        if not urls:
            urls.append(
                {
                    "id": "local",
                    "label": "Localhost",
                    "url": f"http://127.0.0.1:{PORT}",
                    "https": False,
                    "supports_phone_mic": True,
                    "recommended": True,
                }
            )
        return {
            "host": HOST,
            "http_port": PORT,
            "https_port": HTTPS_RUNTIME["port"],
            "https_enabled": HTTPS_RUNTIME["enabled"],
            "lan_ips": lan_list,
            "has_cloudflared": TUNNEL.has_binary(),
            "tunnel_url": tunnel_url,
            "urls": urls,
        }

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html_path = os.path.join(RES_DIR, "index.html")
            with open(html_path, "rb") as f:
                raw = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.end_headers()
            self.wfile.write(raw)
            return

        brand_assets = {
            "/assets/bs-hieu-oncology.svg": "bs-hieu-oncology.svg",
            "/assets/bs-hieu-oncology-white.svg": "bs-hieu-oncology-white.svg",
            "/assets/bs-hieu-oncology-icon.svg": "bs-hieu-oncology-icon.svg",
        }
        asset_name = brand_assets.get(parsed.path)
        if asset_name:
            asset_path = os.path.join(RES_DIR, "assets", asset_name)
            with open(asset_path, "rb") as f:
                raw = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/manifest.json":
            manifest = {
                "name": "Bs Hiếu - Ung bướu Buôn Ma Thuột",
                "short_name": "Bs Hiếu UB",
                "description": "Trợ lý AI chép lời cuộc họp trực tiếp và Radar phản biện 3 tầng.",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "orientation": "any",
                "background_color": "#FAF7F0",
                "theme_color": "#FAF7F0",
                "icons": [
                    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
                ],
            }
            self._send_bytes(json.dumps(manifest, ensure_ascii=False).encode("utf-8"), "application/manifest+json; charset=utf-8")
            return

        if parsed.path == "/sw.js":
            sw_js = (
                "self.addEventListener('install', () => self.skipWaiting());\n"
                "self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\n"
                "self.addEventListener('fetch', (e) => {\n"
                "  const u = new URL(e.request.url);\n"
                "  if (u.pathname.startsWith('/api/') || u.pathname === '/events') return;\n"
                "});\n"
            )
            self._send_bytes(sw_js.encode("utf-8"), "application/javascript; charset=utf-8")
            return

        if parsed.path in ("/icon-192.png", "/icon-512.png", "/apple-touch-icon.png"):
            fname = "minhdo-app-icon-192.png" if parsed.path == "/icon-192.png" else "minhdo-app-icon-512.png"
            icon_path = os.path.join(RES_DIR, "assets", fname)
            if not os.path.exists(icon_path):
                icon_path = os.path.join(RES_DIR, "assets", "minhdo-favicon.png")
            if os.path.exists(icon_path):
                self._send_bytes(open(icon_path, "rb").read(), "image/png", cache_control="public, max-age=86400")
                return
            self.send_error(404)
            return

        if parsed.path == "/api/network":
            self._send_json(self._build_network_payload())
            return

        if parsed.path == "/api/qr":
            qs = parse_qs(parsed.query)
            target_url = (qs.get("url") or [""])[0].strip()
            if not target_url:
                net = self._build_network_payload()
                target_url = net["urls"][0]["url"] if net["urls"] else f"http://127.0.0.1:{PORT}"
            svg = generate_qr_svg(target_url)
            self._send_bytes(svg.encode("utf-8"), "image/svg+xml; charset=utf-8")
            return

        if parsed.path == "/api/state":
            with ENGINE.lock:
                segs = list(ENGINE.segments)
                t_path = ENGINE.transcript_txt
            with ENGINE.radar_lock:
                cards = list(ENGINE.radar_cards)
            with ENGINE.memory_lock:
                mem = json.loads(json.dumps(ENGINE.meeting_memory, ensure_ascii=False))
            self._send_json(
                {
                    "running": ENGINE.running,
                    "audio_backend": AUDIO_BACKEND,
                    "audio_mode": ENGINE.audio_mode,
                    "has_agy": bool(ENGINE.agy_copilot.agy_bin),
                    "has_gemini_key": ENGINE.gemini_client is not None,
                    "knowledge_count": len(ENGINE.knowledge_modules),
                    "model": ENGINE.model_name,
                    "copilot_engine": ENGINE.copilot_engine,
                    "speed_preset": ENGINE.speed_preset,
                    "auto_radar": ENGINE.auto_radar,
                    "use_bg_context": ENGINE.use_bg_context,
                    "custom_meeting_brief": ENGINE.custom_meeting_brief,
                    "glossary_terms": ENGINE.glossary_terms,
                    "agy_state": ENGINE.agy_copilot.state,
                    "agy_model": ENGINE.agy_copilot.model_slug,
                    "selected_device": ENGINE.selected_device,
                    "selected_mic": ENGINE.selected_mic,
                    "mic_gain_boost": ENGINE.mic_gain_boost,
                    "min_chunk_sec": ENGINE.min_chunk_sec,
                    "max_chunk_sec": ENGINE.max_chunk_sec,
                    "devices": ENGINE.devices,
                    "speaker_devices": ENGINE.speaker_devices,
                    "mic_devices": ENGINE.mic_devices,
                    "transcript_path": t_path,
                    "segments": segs,
                    "radar_cards": cards,
                    "memory": mem,
                }
            )
            return

        if parsed.path == "/api/export":
            with ENGINE.lock:
                lines = [
                    "# BIÊN BẢN TRANSCRIPT CUỘC HỌP - ZOOM RADAR STUDIO",
                    f"Xuất lúc: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                    "",
                ]
                for s in ENGINE.segments:
                    lines.append(f"### [{s['start']} - {s['end']}] (#{s['id']:03d} | {s['device']} | {s['engine']})")
                    lines.append(s["text"])
                    lines.append("")
            raw = "\n".join(lines).encode("utf-8")
            fname = f"meeting_transcript_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = ENGINE.add_client()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                ENGINE.remove_client(q)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or "0")

        # Binary audio upload from Mobile Phone Microphone (bypass JSON parse!)
        if parsed.path == "/api/audio/upload":
            if length <= 0 or length > 25 * 1024 * 1024:
                self._send_json({"ok": False, "error": "Kích thước đoạn âm thanh không hợp lệ (tối đa 25MB)."}, code=400)
                return
            raw_audio = self.rfile.read(length)
            dev_name = self.headers.get("X-Device-Name", "Micro Điện thoại")
            start_ts = self.headers.get("X-Start-Ts", "")
            end_ts = self.headers.get("X-End-Ts", "")
            force_flag = self.headers.get("X-Force", "0") == "1"
            ctype = self.headers.get("Content-Type", "audio/wav")
            res = ENGINE.ingest_uploaded_audio(
                raw_audio,
                device_label=dev_name,
                start_ts=start_ts,
                end_ts=end_ts,
                content_type=ctype,
                force=force_flag,
            )
            self._send_json(res, code=200 if res.get("ok") else 400)
            return

        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            data = {}

        if parsed.path == "/api/tunnel/start":
            res = TUNNEL.start(PORT)
            res["network"] = self._build_network_payload()
            self._send_json(res)
            return

        if parsed.path == "/api/tunnel/stop":
            TUNNEL.stop()
            self._send_json({"ok": True, "network": self._build_network_payload()})
            return

        if parsed.path == "/api/toggle":
            ENGINE.running = bool(data.get("running", not ENGINE.running))
            ENGINE.broadcast("status", {"status": ENGINE._listening_status_text()})
            self._send_json({"running": ENGINE.running})
            return

        if parsed.path == "/api/audio/refresh":
            ENGINE.restart_audio_capture(reinit_pa=True)
            self._send_json(
                {
                    "ok": True,
                    "audio_mode": ENGINE.audio_mode,
                    "selected_device": ENGINE.selected_device,
                    "selected_mic": ENGINE.selected_mic,
                    "speaker_devices": ENGINE.speaker_devices,
                    "mic_devices": ENGINE.mic_devices,
                    "devices": ENGINE.devices,
                }
            )
            return

        if parsed.path == "/api/session/new":
            t_path = ENGINE.start_new_session()
            self._send_json({"ok": True, "transcript_path": t_path})
            return

        if parsed.path == "/api/settings":
            allowed_models = (
                "gemini-3-flash-preview",
                "gemini-2.5-flash",
                "agy:gemini-4-hydrogen-low",
                "gemini-3.1-flash-lite",
                "gemini-4-hydrogen",
                "gemini-3.5-flash-lite",
            )
            allowed_copilot = (
                "agy:gemini-4-hydrogen-low",
                "agy:gemini-4-carbon-low",
                "agy:gemini-4-neon-low",
                "api:gemini-3-flash-preview",
                "api:gemini-2.5-flash",
            )
            audio_changed = False
            if "audio_mode" in data and data["audio_mode"] in ("speaker", "mic", "hybrid"):
                if data["audio_mode"] != ENGINE.audio_mode:
                    ENGINE.audio_mode = data["audio_mode"]
                    audio_changed = True
            if "model" in data and data["model"] in allowed_models:
                ENGINE.model_name = data["model"]
                if ENGINE.model_name.startswith("agy:"):
                    ENGINE.agy_audio.switch_model(ENGINE.model_name.split(":", 1)[1], warmup=True)
            if "copilot_engine" in data and data["copilot_engine"] in allowed_copilot:
                ENGINE.copilot_engine = data["copilot_engine"]
                if ENGINE.copilot_engine.startswith("agy:"):
                    ENGINE.agy_copilot.switch_model(ENGINE.copilot_engine.split(":", 1)[1], warmup=True)
            if "device" in data:
                new_dev = str(data["device"])
                if new_dev != ENGINE.selected_device:
                    ENGINE.selected_device = new_dev
                    audio_changed = True
            if "mic_device" in data:
                new_mic = str(data["mic_device"])
                if new_mic != ENGINE.selected_mic:
                    ENGINE.selected_mic = new_mic
                    audio_changed = True
            if "mic_gain_boost" in data:
                ENGINE.mic_gain_boost = bool(data["mic_gain_boost"])
            if "auto_radar" in data:
                ENGINE.auto_radar = bool(data["auto_radar"])
                ENGINE.broadcast("radar_status", {"text": "Auto-Radar: Bật" if ENGINE.auto_radar else "Auto-Radar: Tắt"})
            if "use_bg_context" in data:
                ENGINE.use_bg_context = bool(data["use_bg_context"])
            if "custom_meeting_brief" in data:
                ENGINE.custom_meeting_brief = sanitize_text(str(data["custom_meeting_brief"]))
            if "glossary_terms" in data:
                ENGINE.glossary_terms = sanitize_text(str(data["glossary_terms"]))
            if "speed" in data:
                sp = data["speed"]
                ENGINE.speed_preset = sp
                if sp == "fast":
                    ENGINE.min_chunk_sec, ENGINE.max_chunk_sec = 4.5, 8.0
                elif sp == "balanced":
                    ENGINE.min_chunk_sec, ENGINE.max_chunk_sec = 6.0, 11.0
                elif sp == "long":
                    ENGINE.min_chunk_sec, ENGINE.max_chunk_sec = 12.0, 20.0
                elif sp == "agy_long":
                    ENGINE.min_chunk_sec, ENGINE.max_chunk_sec = 22.0, 30.0
            ENGINE._save_settings()
            if audio_changed:
                ENGINE.restart_audio_capture(reinit_pa=False)
            self._send_json(
                {
                    "ok": True,
                    "audio_mode": ENGINE.audio_mode,
                    "selected_device": ENGINE.selected_device,
                    "selected_mic": ENGINE.selected_mic,
                    "mic_gain_boost": ENGINE.mic_gain_boost,
                    "model": ENGINE.model_name,
                    "copilot_engine": ENGINE.copilot_engine,
                }
            )
            return

        if parsed.path == "/api/radar/now":
            eng_mode = str(data.get("engine_mode", "fast"))
            card = ENGINE.generate_radar_card(source="manual", engine_mode=eng_mode)
            if not card:
                self._send_json({"ok": False, "error": "Chưa đủ dữ liệu hội thoại để quét Radar."})
            else:
                self._send_json({"ok": True, "card": card})
            return

        if parsed.path == "/api/memory/refresh":
            ok = ENGINE.update_meeting_memory(force=True)
            with ENGINE.memory_lock:
                mem = json.loads(json.dumps(ENGINE.meeting_memory, ensure_ascii=False))
            self._send_json({"ok": ok, "memory": mem})
            return

        if parsed.path == "/api/memory/resolve":
            idx = int(data.get("index", -1))
            with ENGINE.memory_lock:
                open_u = list(ENGINE.meeting_memory.get("open_unresolved") or [])
                if 0 <= idx < len(open_u):
                    item = open_u.pop(idx)
                    res_list = list(ENGINE.meeting_memory.get("resolved_points") or [])
                    res_list.append(item)
                    ENGINE.meeting_memory["open_unresolved"] = open_u
                    ENGINE.meeting_memory["resolved_points"] = res_list[-10:]
                    ENGINE._save_memory()
                mem = json.loads(json.dumps(ENGINE.meeting_memory, ensure_ascii=False))
            ENGINE.broadcast("memory", mem)
            self._send_json({"ok": True, "memory": mem})
            return

        if parsed.path == "/api/analyze":
            mode = str(data.get("mode", "all"))
            custom = str(data.get("prompt", ""))
            eng = str(data.get("engine", ""))
            ans, used_engine, elapsed = ENGINE.analyze_deep(mode=mode, custom_prompt=custom, engine_override=eng)
            self._send_json(
                {
                    "ok": True,
                    "analysis": ans,
                    "engine": used_engine,
                    "elapsed": elapsed,
                    "time": datetime.now().strftime("%H:%M:%S"),
                }
            )
            return

        self.send_error(404)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ENGINE.start()
    server = QuietThreadingHTTPServer((HOST, PORT), AppHandler)

    # Start companion HTTPS server for Mobile Phone Microphone (getUserMedia requires Secure Context!)
    https_server = None
    lan_items = discover_lan_ips()
    lan_ips = [x["ip"] for x in lan_items]
    if HTTPS_PORT > 0:
        cert_path, key_path = ensure_local_tls_cert(lan_ips)
        if cert_path and key_path:
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
                https_server = QuietThreadingHTTPServer((HOST, HTTPS_PORT), AppHandler)
                https_server.socket = ctx.wrap_socket(https_server.socket, server_side=True)
                HTTPS_RUNTIME["enabled"] = True
                HTTPS_RUNTIME["port"] = HTTPS_PORT
                threading.Thread(target=https_server.serve_forever, daemon=True).start()
            except Exception as e:
                HTTPS_RUNTIME["enabled"] = False
                print(f"[WARN] Khong the bat HTTPS cong {HTTPS_PORT}: {e}", flush=True)

    print(f"[APP] Bs Hieu Oncology Meeting Assistant v5.2 dang chay tai: http://127.0.0.1:{PORT}", flush=True)
    for item in lan_items:
        ip = item["ip"]
        lbl = item["label"]
        if HTTPS_RUNTIME["enabled"]:
            print(f"[MOBILE:{lbl}] HTTPS (mo duoc Micro DT): https://{ip}:{HTTPS_PORT} | HTTP: http://{ip}:{PORT}", flush=True)
        else:
            print(f"[MOBILE:{lbl}] HTTP: http://{ip}:{PORT}", flush=True)
    print(f"[APP] OS: {platform.system()} | Audio backend: {AUDIO_BACKEND} | Mode: {ENGINE.audio_mode} (Loa: {len(ENGINE.speaker_devices)}, Micro: {len(ENGINE.mic_devices)})", flush=True)
    print(f"[APP] Transcript phien nay: {ENGINE.transcript_txt}", flush=True)
    print(f"[APP] Audio STT: {ENGINE.model_name} | Copilot: {ENGINE.copilot_engine}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        TUNNEL.stop()
        ENGINE.shutdown()
        server.server_close()
        if https_server is not None:
            try:
                https_server.shutdown()
                https_server.server_close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
