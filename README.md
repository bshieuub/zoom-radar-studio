# Bs Hiếu - Ung bướu Buôn Ma Thuột (v5.2)

Ứng dụng Web App & **Mobile PWA** chạy cục bộ (Local-first) hỗ trợ **cả họp trực tuyến (Zoom / Google Meet / Microsoft Teams / YouTube · 0 bot vào phòng), họp trực tiếp Offline qua micro laptop, và chạy trực tiếp trên điện thoại iPhone / Android (quét mã QR, thu âm bằng micro điện thoại hoặc điều khiển từ xa)**, tự động chép lời tiếng Việt theo thời gian thực có tách giọng **`Nam` / `Nữ`**, đồng thời chạy **Live Meeting Radar 3 Tầng** để soi điểm hở logic, bắt mâu thuẫn xuyên suốt buổi họp và gợi ý 4-5 câu hỏi phản biện tức thì.

> Trợ lý họp cục bộ dành cho công việc ung bướu, mang thương hiệu **Bs Hiếu - Ung bướu Buôn Ma Thuột**. Ứng dụng giữ lại các công cụ ghi nhận và phân tích cuộc họp, đồng thời bổ sung checklist chuẩn bị theo chủ đề ung bướu.

---

## 1. Tính năng nổi bật

- **Chuẩn bị cuộc họp ung bướu:** Nhập chủ đề để tạo checklist hồ sơ, nội dung thảo luận và đầu việc cần chốt; hỗ trợ hội chẩn đa chuyên khoa, điều trị toàn thân, xạ trị, phẫu thuật, chăm sóc giảm nhẹ, nghiên cứu và mô bệnh học. Tạo tại trình duyệt, không gửi chủ đề đi đâu.
- **Thương hiệu Bs Hiếu:** Logo y khoa SVG nền sáng/tối và biểu tượng favicon riêng cho Buôn Ma Thuột.
- **Lưu ý lâm sàng:** Checklist chỉ để tổ chức cuộc họp, không thay thế đánh giá lâm sàng, hồ sơ bệnh án, hướng dẫn chuyên môn hoặc quyết định của nhóm điều trị. Không nhập thông tin định danh người bệnh.
- **3 chế độ thu âm đổi 1 chạm ngay trên thanh bên (Online · Offline · Hybrid):**
  - **Loa Zoom (`speaker`):** Bắt tiếng trực tiếp từ loa hệ thống qua WASAPI Loopback trên Windows (0 bot vào phòng, không đụng micro Zoom) và hỗ trợ BlackHole / Loopback trên macOS, Linux.
  - **Micro laptop (`mic` · Họp Offline):** Thu trực tiếp từ micro tích hợp trên laptop (như Realtek Microphone Array) hoặc micro rời USB/Bluetooth để xử lý cuộc họp trực tiếp tại phòng họp, tích hợp **Auto-Gain tự khuếch đại giọng ngồi xa** giúp AI nghe rõ cả phòng.
  - **Loa + Micro song song (`hybrid`):** Trộn đồng thời cả tiếng từ loa Zoom và micro tại chỗ vào chung một luồng biên bản (khuyên đeo tai nghe khi bật chế độ này để tránh vọng tiếng).
  - Hỗ trợ nút **Quét lại thiết bị** khi cắm/rút micro giữa chừng mà không cần khởi động lại app.
- **Chạy mượt như App thật trên Điện thoại (iPhone / Android PWA + Micro Điện thoại):**
  - Bấm **Mở trên Điện thoại (QR)** ở thanh bên trái trên máy tính để hiện ngay mã QR cho mạng **Wi-Fi / LAN**, **Tailscale / VPN**, hoặc **Cloudflare Tunnel (4G/5G)**.
  - Tự động chạy song song **HTTPS nội bộ (`:8443`)** kèm chứng chỉ tự ký cục bộ (tự tạo trong `certs/`, không đẩy lên Git) giúp trình duyệt iOS Safari & Android Chrome **mở được Micro trực tiếp trên điện thoại** (`Web Audio 16kHz WAV`, có Wake Lock giữ sáng màn hình khi họp offline).
  - Giao diện di động chuyên biệt **4 Tab dưới đáy** (`Hội thoại` · `Radar` · `Ký ức` · `Micro & App`), hỗ trợ cài ra màn hình chính (PWA) kèm icon thương hiệu `minhdo`.
- **Chép lời tiếng Việt chuẩn + Tách giọng `Nam` / `Nữ`:** Hỗ trợ chạy trực tiếp bằng **model nền tảng Antigravity (`agy` CLI · Gemini 4 Hydrogen, không tốn API key ngoài)** hoặc **Gemini API (`GEMINI_API_KEY`)**, có phương án dự phòng Offline (`faster-whisper`).
- **Live Meeting Radar 3 Tầng (không bị lệch mạch khi họp dài):**
  - **Tầng 1 (80%):** Luồng nói thực tế ~3 phút gần nhất.
  - **Tầng 2 (15%):** **Sổ Ký Ức toàn buổi họp** tự động nén theo thời gian thực (lưu chủ đề hiện tại, các cam kết kèm mốc giờ, các ý đã chốt để không hỏi lặp và các điểm đối tác còn né tránh).
  - **Tầng 3 (5%):** **Kho đối chiếu nền kích hoạt theo từ khóa (`knowledge.json`)**, chỉ nạp khi đoạn hội thoại nhắc trúng từ khóa liên quan.
- **6 giao diện thủ công đổi 1 chạm (không AI Slop):**
  - `01 Cream`: Bs Hiếu Clinical Cream (`#FAF7F0` + Vàng Champagne `#D3B073`).
  - `02 Paper`: Granola Paper Notes (giấy trắng tối giản, 1 màu nhấn xanh dương).
  - `05 Swiss`: Swiss International Grid (Bauhaus, lưới đen sắc nét, đánh số `01` `02` `03`).
  - `06 macOS`: Apple macOS Sequoia Native (kính mờ, bo góc squircle mềm).
  - `08 FT`: Executive Briefing phong cách Financial Times (nền kem hồng dịu mắt, tiêu đề serif).
  - `09 War-Room`: Phòng tác chiến 3 cột nền tối đích thực (`Live Transcript` + `Radar Câu hỏi` + `Sổ Cam Kết & Mâu Thuẫn`).
- **Tiện ích thực chiến khi đang họp:** Chế độ **Nhắc bài** phóng lớn câu hỏi (giữ `Shift + Bấm` để gạch câu đã hỏi), **Tóm tắt toàn buổi** tự tính thời lượng thực kèm nút **Copy sạch** dán thẳng vào Zalo/Slack không dính ký tự Markdown, và nút **Phiên họp mới** tách riêng từng buổi họp vào thư mục `sessions/`.

---

## 2. Triển khai siêu tốc bằng AI Agent

Nếu bạn đang dùng **Google Antigravity**, **Claude Code**, **Cursor**, **Windsurf**, hoặc **Codex**, bạn **không cần gõ tay bất kỳ lệnh nào**. Chỉ cần mở thư mục dự án này trong công cụ AI của bạn và dán nguyên văn đoạn lệnh sau:

```text
Hãy đọc file AGENTS.md và README.md trong thư mục này, sau đó tự động thực hiện toàn bộ quy trình kiểm tra môi trường (scripts/doctor.py), cài đặt thư viện, cấu hình kết nối AI (ưu tiên Antigravity agy CLI nếu máy đã đăng nhập, hoặc hỏi tôi GEMINI_API_KEY để lưu vào file .env), rồi khởi chạy trợ lý họp Bs Hiếu và kiểm tra trạng thái hoạt động tại http://127.0.0.1:8765/api/state.
```

> Lưu ý dành cho các AI Agent đọc repo này: toàn bộ quy trình kỹ thuật chuẩn xác từng bước, xử lý lỗi theo từng hệ điều hành và hợp đồng API nằm tại **[AGENTS.md](AGENTS.md)**.

---

## 3. Tự triển khai thủ công (Không cần biết lập trình)

### Yêu cầu tối thiểu
- **Python 3.10 trở lên** (khuyên dùng 3.11 đến 3.14; đã tối ưu sẵn không phụ thuộc thư viện cũ `audioop`). Tải tại: https://www.python.org/downloads/ (trên Windows nhớ tích ô **"Add Python to PATH"**).
- **Chọn 1 trong 2 nguồn AI (hoặc dùng cả 2):**
  1. **Cách A (Khuyên dùng cho người dùng Antigravity):** Đã cài và đăng nhập `agy` CLI (dùng trực tiếp model nền tảng `Gemini 4 Hydrogen / Carbon / Neon`, không bị giới hạn quota API key miễn phí).
  2. **Cách B (Dùng API Key Gemini miễn phí):** Lấy key tại https://aistudio.google.com/apikey, sao chép file `.env.example` thành `.env` rồi dán vào dòng `GEMINI_API_KEY=...`.

### Chạy trên Windows (1 click)
1. Tải (clone hoặc giải nén) thư mục dự án về máy.
2. Nếu dùng Gemini API Key: sao chép `.env.example` thành `.env` và điền `GEMINI_API_KEY`.
3. Bấm đúp chuột vào file **`scripts\start_windows.bat`**.
   - Lần chạy đầu tiên, script sẽ tự tạo môi trường ảo `.venv`, tự cài thư viện trong `requirements.txt`, bật server nền và mở sẵn cửa sổ ứng dụng độc lập tại `http://127.0.0.1:8765`.
   - Không cần cài thêm phần mềm cáp âm thanh ảo (WASAPI Loopback chạy sẵn trên Windows 10/11).

### Chạy trên macOS / Linux
1. Trên **macOS**, để bắt âm thanh loa từ Zoom/Meet, cài thêm driver ảo miễn phí BlackHole:
   ```bash
   brew install portaudio blackhole-2ch
   ```
   Sau đó mở **Audio MIDI Setup** trên macOS -> tạo **Multi-Output Device** gồm `Loa/Tai nghe của bạn` + `BlackHole 2ch` và chọn làm loa đầu ra trong Zoom.
2. Chạy ứng dụng:
   ```bash
   chmod +x scripts/start_macos_linux.sh
   ./scripts/start_macos_linux.sh
   ```
   (Trên macOS/Linux, cài thêm `.venv/bin/pip install pyaudio` nếu cần bắt audio trực tiếp.)

### Kiểm tra sức khỏe hệ thống trước khi họp
Chạy lệnh kiểm tra tự động:
```bash
python scripts/doctor.py
```
Kết quả trả về JSON báo rõ trạng thái Python, nguồn loa Loopback đã nhận, tình trạng `agy` CLI, `GEMINI_API_KEY` và cổng `8765`.

---

## 4. Cá nhân hóa cho doanh nghiệp & khóa học của bạn

1. **Nạp kho tri thức đối chiếu riêng (Tầng 3):**
   - Sao chép file `knowledge.example.json` thành `knowledge.json`.
   - Điền các quy định báo giá, điều khoản pháp lý, thông số sản phẩm hoặc dữ liệu đối thủ của riêng bạn cùng danh sách từ khóa kích hoạt (`keywords`).
   - File `knowledge.json` đã được đưa vào `.gitignore` để bảo mật, tuyệt đối không bị đẩy nhầm lên GitHub.
2. **Đổi Logo & Thương hiệu cá nhân:**
   - Xem hướng dẫn chi tiết (kèm prompt 1 dòng để giao cho AI tự thay logo của bạn) tại **[docs/CUSTOMIZE_BRAND.md](docs/CUSTOMIZE_BRAND.md)**.
3. **Đóng gói thành file `.exe` độc lập (Windows) để gửi người không cài Python:**
   ```bash
   python scripts/build_exe.py
   ```
   Thư mục đóng gói hoàn chỉnh sẽ nằm tại `dist/ZoomRadarStudio/`. Bạn chỉ cần nén cả thư mục đó thành file `.zip` gửi cho người dùng cuối (họ chỉ cần đặt file `.env` cạnh `ZoomRadarStudio.exe` rồi chạy).

---

## 5. Cấu trúc thư mục dự án

```text
zoom-radar-studio/
├── README.md                  # Tài liệu chính cho học viên & hướng dẫn tổng quan
├── AGENTS.md                  # Playbook triển khai chuẩn cho mọi AI Agent thực thi tự động
├── server.py                  # Backend Python (HTTP+HTTPS LAN, PWA, QR, Micro ĐT/Laptop, Loopback, 3-Tier Radar)
├── index.html                 # Frontend độc lập 6 giao diện + Mobile PWA 4 tab v5.2 (không cần Node build)
├── requirements.txt           # Danh sách thư viện Python gọn nhẹ
├── .env.example               # File cấu hình môi trường mẫu
├── .gitignore                 # Bảo vệ tuyệt đối .env, sessions/, knowledge.json, file ghi âm
├── knowledge.example.json     # Kho tri thức đối chiếu Tầng 3 mẫu
├── assets/                    # Bộ logo (nền sáng, nền tối, favicon)
├── scripts/
│   ├── start_windows.bat      # Khởi chạy 1-click trên Windows
│   ├── start_macos_linux.sh   # Khởi chạy 1-click trên macOS / Linux
│   ├── doctor.py              # Công cụ tự chẩn đoán môi trường dạng JSON
│   └── build_exe.py           # Script đóng gói thành bản Windows .exe (PyInstaller)
└── docs/
    ├── ARCHITECTURE.md        # Kiến trúc kỹ thuật chi tiết & tài liệu API/SSE
    └── CUSTOMIZE_BRAND.md     # Hướng dẫn đổi logo, thêm giao diện & tùy biến cho từng ngành
```

---

## 6. Bảo mật & Quyền riêng tư

- **100% chạy cục bộ trên máy của bạn (`127.0.0.1`):** Ứng dụng không gửi dữ liệu lên bất kỳ server trung gian thứ ba nào ngoài API AI do chính bạn cấu hình (`agy` CLI hoặc `GEMINI_API_KEY` của bạn).
- **Không lưu nhầm dữ liệu nhạy cảm lên Git:** Toàn bộ file `.env`, `app_settings.json`, `knowledge.json`, thư mục `sessions/` (chứa file `.wav`, `live_transcript.txt`, `meeting_memory.json`) đã được chặn trong `.gitignore`.
- **Trách nhiệm sử dụng:** Hãy tuân thủ quy định bảo mật và sự đồng thuận của các bên tham gia cuộc họp khi ghi âm và chép lời.

---

## 7. Thương hiệu

Ứng dụng được tùy biến cho thương hiệu **Bs Hiếu - Ung bướu Buôn Ma Thuột**.
