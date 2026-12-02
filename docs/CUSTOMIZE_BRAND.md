# Hướng Dẫn Cá Nhân Hóa Thương Hiệu & Kho Tri Thức

Bạn có thể biến **Zoom Radar Studio** thành ứng dụng mang thương hiệu cá nhân hoặc công ty của riêng bạn trong 2 phút.

---

## 1. Đổi Logo & Tên ứng dụng (Cách nhanh nhất: Giao cho AI)

1. Chép 2 file logo nền trong suốt (`.png`) của bạn vào thư mục `assets/`:
   - `assets/my-logo-dark.png`: Logo chữ tối (dùng cho 5 giao diện nền sáng: Cream, Paper, Swiss, macOS, FT).
   - `assets/my-logo-white.png`: Logo chữ sáng (dùng cho giao diện nền tối: War-Room).
2. Mở AI Agent trong thư mục dự án và dán prompt sau:

```text
Hãy thay thế logo trong index.html bằng 2 file assets/my-logo-dark.png (cho nền sáng) và assets/my-logo-white.png (cho nền tối War-Room) dưới dạng Base64, đồng thời đổi tiêu đề trang và dòng chữ dưới logo thành "[TÊN THƯƠNG HIỆU CỦA BẠN]". Giữ nguyên toàn bộ 6 giao diện và chức năng hiện có.
```

---

## 2. Tạo Kho Tri Thức Đối Chiếu Riêng (`knowledge.json`)

Khi đi đàm phán bán hàng, tuyển dụng, hoặc họp với nhà cung cấp, bạn có thể nạp sẵn các nguyên tắc, bảng giá hoặc dữ liệu kiểm chứng để **Radar Tầng 3** tự bật cảnh báo khi đối phương nói sai lệch:

1. Sao chép file `knowledge.example.json` thành `knowledge.json`.
2. Chỉnh sửa mảng `modules` theo mẫu sau:

```json
{
  "modules": [
    {
      "id": "bang_gia_dich_vu",
      "keywords": ["báo giá", "gói pro", "chiết khấu", "thanh toán"],
      "fact": "Bảng giá chuẩn: Gói Pro là 25 triệu/tháng, chiết khấu tối đa 10% nếu thanh toán theo năm, không miễn phí triển khai."
    }
  ]
}
```

3. Khởi động lại `server.py`. Trong mục **Cài đặt -> Đối chiếu tài liệu nền theo từ khóa**, bật công tắc để sử dụng (hoặc tắt đi khi họp chủ đề khác).

---

## 3. Tối ưu chép lời cho tên riêng chuyên ngành

Trong ngăn **Cài đặt (Model · Loa)** -> ô **Tên riêng / Thuật ngữ chuyên ngành**, nhập danh sách tên công ty, mã sản phẩm, tên viết tắt cách nhau bằng dấu phẩy (ví dụ: `CRM, ERP, SaaS, VNPAY, VietQR, Hợp đồng nguyên tắc`). Cả Antigravity Hydrogen, Gemini API và Whisper đều sẽ đọc danh sách này để chép chính xác tên riêng tiếng Việt lẫn tiếng Anh.

---

## 4. Dùng cho các nền tảng họp khác ngoài Zoom

Vì ứng dụng lấy âm thanh trực tiếp từ **loa đầu ra của máy tính (System Audio Loopback)**, bạn không cần chỉnh gì thêm để dùng với:
- **Google Meet** (trên Chrome / Edge)
- **Microsoft Teams**
- **Zalo Call / Lark / Discord**
- **Livestream YouTube / Webinar / Khóa học video** (chỉ cần phát tiếng qua loa là app tự chép lời và phân tích ngay).
