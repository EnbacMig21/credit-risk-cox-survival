# Hệ số & Chỉ số đối chiếu (`reference-coefficients/`)

Thư mục này lưu 7 tệp CSV xuất từ thư viện `lifelines` ở giai đoạn đánh giá cố định trên Sample 2015, đóng vai trò **chuẩn đối chứng độc lập** cho script hợp nhất [`run_unified_2015_2016_imbalance.py`](../run_unified_2015_2016_imbalance.py).

| Tên tệp | Mô tả |
| :--- | :--- |
| [`coefficients_90_linear.csv`](./coefficients_90_linear.csv) | Hệ số hồi quy Cox 1 (quá hạn 90+) tuyến tính **M0** (7 biến) |
| [`coefficients_competing_linear.csv`](./coefficients_competing_linear.csv) | Hệ số hồi quy Cox 2 (kết thúc 01/09) tuyến tính **M0** (7 biến) |
| [`coefficients_90_nonlinear_time.csv`](./coefficients_90_nonlinear_time.csv) | Hệ số hồi quy Cox 1 mở rộng **M5** (`nonlinear_time`, 11 biến) |
| [`coefficients_competing_nonlinear_time.csv`](./coefficients_competing_nonlinear_time.csv) | Hệ số hồi quy Cox 2 mở rộng **M5** (`nonlinear_time`, 13 biến) |
| [`test_metrics.csv`](./test_metrics.csv) | C-index động và IPCW Brier Score đối chiếu trên Test 2015 (200 lần bootstrap) |
| [`null_brier.csv`](./null_brier.csv) | Brier Score mốc Aalen–Johansen hằng tập train tại các mốc 12–120 tháng |
| [`calibration_60_linear.csv`](./calibration_60_linear.csv) | Bảng hiệu chuẩn 5 nhóm rủi ro tại 60 tháng trên Test 2015 |

> **Kết quả kiểm chứng chéo:** Bộ giải Newton–Raphson Efron tự cài đặt khớp với `lifelines` tới sai số cực đại **$8,38 \times 10^{-12}$** (Cox 1), **$5,01 \times 10^{-10}$** (Cox 2), **$4,50 \times 10^{-14}$** (Brier Score) và **$0,0$** (hiệu chuẩn 5 nhóm).
