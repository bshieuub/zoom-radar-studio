# Kiến Trúc Kỹ Thuật - Zoom Radar Studio

Tài liệu này mô tả chi tiết luồng dữ liệu, kiến trúc bộ nhớ 3 tầng và hợp đồng API/SSE để lập trình viên hoặc AI Agent dễ dàng mở rộng và bảo trì.

---

## 1. Sơ đồ Luồng Dữ Liệu Tổng Thể

```text
[Nguồn âm thanh: Loa Zoom (WASAPI Loopback) | Micro Laptop (Offline) | Loa + Micro (Hybrid)]
          │
          ▼  (Non-blocking stream_callback via pyaudiowpatch / pyaudio)
  _open_single_stream_unlocked() ──► Tính RMS realtime ──► SSE "level" (VU Meter)
          │
          ▼  _chunk_scheduler_loop() (Cắt đoạn thông minh + Auto-Gain cho Micro + Mix Hybrid)
  pcm16_to_16k_mono_samples() / mix_pcm16_samples() (Thuần Python array PCM16, Python 3.10-3.14)
          │
          ▼  task_q -> _worker_loop()
  [Audio STT Engine]
   ├─ Priority 1: Antigravity CLI (agy stream-json · read_file audio)
   ├─ Priority 2: Gemini API (gemini-3-flash-preview -> 2.5-flash -> 3.1-flash-lite)
   └─ Priority 3: Local Offline (faster-whisper-small)
          │
          ▼  clean_transcript_text() + luu sessions/<id>/live_transcript.txt
  SSE "segment" ──► Giao dien Cot Trai (Transcript tach [NAM] / [NU])
          │
          ▼  _radar_scheduler_loop() (Chay ngam song song)
  ┌──────────────────────────────────────────────────────────────────┐
  │                 KIEN TRUC RADAR 3 TANG                           │
  │  Tang 1 (80%): ~3 phut thoai gan nhat (_get_live_window)         │
  │  Tang 2 (15%): So Ky Uc truot toan buoi (meeting_memory.json)    │
  │  Tang 3 (5%) : Kho doi chieu theo tu khoa (knowledge.json)       │
  └──────────────────────────────────────────────────────────────────┘
          │
          ▼
  SSE "radar_card" + SSE "memory" ──► Giao dien Cot Phai & Cot 3 War-Room
```

---

## 2. Cơ chế Cầu nối Antigravity CLI (`AntigravityBridge`)

Thay vì khởi chạy lệnh `agy -p` mới cho mỗi lượt (mất ~35-45 giây khởi động lại), `server.py` duy trì tiến trình nền chính thức theo chuẩn headless streaming của Google Antigravity CLI:

```bash
agy --input-format stream-json --output-format stream-json \
    --model gemini-4-hydrogen-low \
    --disable-slash-commands --dangerously-skip-permissions
```

- Mỗi lượt gửi 1 dòng NDJSON vào `stdin`:
  `{"event": "user", "message": {"content": "<prompt>"}}`
- Đọc `stdout` từng dòng đến khi gặp `"event": "result"`, trích xuất `result.response`.
- Tự động tái khởi động tiến trình sạch sau mỗi `10-12` lượt để ngữ cảnh không phình to và luôn giữ tốc độ ổn định.

---

## 3. Hợp đồng HTTP API & SSE

| Endpoint | Method | Mô tả |
| :--- | :---: | :--- |
| `/` | `GET` | Trả về `index.html` kèm header `Cache-Control: no-store`. |
| `/events` | `GET` | Luồng Server-Sent Events (SSE): `segment`, `radar_card`, `memory`, `radar_status`, `level`, `status`, `agy_status`, `session_reset`. |
| `/api/state` | `GET` | Trạng thái đầy đủ (chế độ âm thanh `audio_mode`, danh sách `speaker_devices` và `mic_devices`, transcript, radar cards, Sổ Ký Ức, tình trạng `agy` và `GEMINI_API_KEY`). |
| `/api/toggle` | `POST` | Tạm dừng hoặc tiếp tục ghi âm (`{"running": true/false}`). |
| `/api/audio/refresh` | `POST` | Quét lại nóng toàn bộ thiết bị loa và micro (khi cắm/rút micro rời) và mở lại luồng thu. |
| `/api/session/new` | `POST` | Đóng phiên cũ (vẫn giữ file trên đĩa) và tạo thư mục phiên mới sạch sẽ trong `sessions/`. |
| `/api/settings` | `POST` | Cập nhật và lưu vĩnh viễn vào `app_settings.json` (`audio_mode`, `device`, `mic_device`, `mic_gain_boost`, `model`, `copilot_engine`, `speed`, `auto_radar`, `use_bg_context`, `custom_meeting_brief`, `glossary_terms`). |
| `/api/radar/now` | `POST` | Kích hoạt quét thẻ Radar cấu trúc JSON ngay lập tức (`{"engine_mode": "fast" | "agy"}`). |
| `/api/analyze` | `POST` | Chạy Tóm tắt toàn buổi (`mode: "all"`) hoặc Hỏi đáp tự do (`mode: "custom"`). |
| `/api/memory/refresh` | `POST` | Ép nén lại Sổ Ký Ức toàn buổi ngay lập tức. |
| `/api/memory/resolve` | `POST` | Đánh dấu 1 điểm chưa chốt thành Đã chốt (`{"index": 0}`). |
| `/manifest.json`, `/sw.js`, `/icon-*.png` | `GET` | Tài nguyên Progressive Web App (PWA) để cài lên màn hình chính iPhone / Android với icon thương hiệu. |
| `/api/network` | `GET` | Trả về các địa chỉ LAN / Tailscale IPv4, trạng thái HTTPS (`:8443`) và Cloudflare Tunnel để ghép nối điện thoại. |
| `/api/qr` | `GET` | Trả về mã QR dạng vector `image/svg+xml` cho đường dẫn `url` chỉ định. |
| `/api/audio/upload` | `POST` | Nhận đoạn âm thanh 16kHz WAV (từ Micro trình duyệt điện thoại) hoặc file ghi âm (`.m4a`/`.webm`/`.ogg`), áp dụng Auto-Gain và đẩy vào hàng đợi chép lời + Radar realtime. |
| `/api/tunnel/start`, `/api/tunnel/stop` | `POST` | Bật/tắt Cloudflare Quick Tunnel (`cloudflared`) tùy chọn để truy cập HTTPS qua 4G/5G ngoài mạng LAN. |
| `/api/export` | `GET` | Tải biên bản toàn buổi dạng file `.md`. |
