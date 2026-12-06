# Hướng Dẫn Cá Nhân Hóa Thương Hiệu & Kho Tri Thức

Ứng dụng này được tùy biến thành trợ lý họp mang thương hiệu **Bs Hiếu - Ung bướu Buôn Ma Thuột**.

---

## 1. Logo & thương hiệu hiện tại

Ứng dụng dùng `assets/bs-hieu-oncology.svg` cho giao diện sáng, `assets/bs-hieu-oncology-white.svg` cho War-Room và `assets/bs-hieu-oncology-icon.svg` làm favicon. `server.py` chỉ phục vụ ba đường dẫn asset này; nếu thay tên tệp, cập nhật cả allowlist trong `do_GET`. Tiêu đề trình duyệt, tên hiển thị và logo nằm trong `index.html`.

Logo được thiết kế riêng cho **Bs Hiếu - Ung bướu Buôn Ma Thuột**, với biểu tượng chữ thập y tế và dải ruy-băng hồng.

## 2. Chuẩn bị cuộc họp ung bướu

Mở **Công cụ ung bướu → Chuẩn bị cuộc họp**, nhập chủ đề chung (không nhập thông tin định danh người bệnh) để tạo checklist hồ sơ, trọng tâm thảo luận và kết quả cần chốt. Việc tạo checklist chạy hoàn toàn trong trình duyệt; các nhóm chủ đề hiện nhận diện gồm hội chẩn đa chuyên khoa, điều trị toàn thân, xạ trị, phẫu thuật, chăm sóc giảm nhẹ, nghiên cứu và mô bệnh học/dấu ấn sinh học.

Checklist chỉ hỗ trợ tổ chức cuộc họp, không thay thế đánh giá lâm sàng, hồ sơ bệnh án, hướng dẫn chuyên môn hoặc quyết định của nhóm điều trị.

---

## 3. Tạo Kho Tri Thức Đối Chiếu Riêng (`knowledge.json`)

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

## 4. Tối ưu chép lời cho tên riêng chuyên ngành

Trong ngăn **Cài đặt (Model · Loa)** -> ô **Tên riêng / Thuật ngữ chuyên ngành**, nhập danh sách tên công ty, mã sản phẩm, tên viết tắt cách nhau bằng dấu phẩy (ví dụ: `CRM, ERP, SaaS, VNPAY, VietQR, Hợp đồng nguyên tắc`). Cả Antigravity Hydrogen, Gemini API và Whisper đều sẽ đọc danh sách này để chép chính xác tên riêng tiếng Việt lẫn tiếng Anh.

---

## 5. Dùng cho các nền tảng họp khác ngoài Zoom

Vì ứng dụng lấy âm thanh trực tiếp từ **loa đầu ra của máy tính (System Audio Loopback)**, bạn không cần chỉnh gì thêm để dùng với:
- **Google Meet** (trên Chrome / Edge)
- **Microsoft Teams**
- **Zalo Call / Lark / Discord**
- **Livestream YouTube / Webinar / Khóa học video** (chỉ cần phát tiếng qua loa là app tự chép lời và phân tích ngay).
