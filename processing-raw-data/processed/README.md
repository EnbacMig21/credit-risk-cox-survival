# Dữ liệu đã qua xử lý (`processed/`)

Thư mục này lưu trữ các tệp dữ liệu sạch sau quy trình tiền xử lý để làm đầu vào trực tiếp cho bước xây dựng và kiểm định mô hình trong [`model-formulation/`](../../model-formulation/README.md).

## Danh sách các tệp dữ liệu

| Tên tệp | Dung lượng | Mô tả chi tiết |
| :--- | :---: | :--- |
| [`cox_analysis_2015.txt`](./cox_analysis_2015.txt) | ~8,6 MB | Bảng sống sót sạch **Sample 2015** (49.974 khoản vay, 44 cột, phân cách `\|`, cửa sổ 01/2015 – 03/2026) |
| [`cox_analysis_2016.txt`](./cox_analysis_2016.txt) | ~8,6 MB | Bảng sống sót sạch **OOT Cohort 2016** (49.977 khoản vay, 44 cột, phân cách `\|`, cửa sổ 01/2016 – 06/2026) |
| [`cox_split_assignments.txt`](./cox_split_assignments.txt) | ~0,9 MB | Bảng phân chia cố định **Train (39.979)** / **Test (9.995)** cho Sample 2015 (phân tầng theo 90+, `seed = 42`) |
| [`processing_summary_2015.json`](./processing_summary_2015.json) | 4 KB | Nhật ký thống kê kiểm soát chất lượng & 16 bài kiểm thử tự động (`checks: true`) của Sample 2015 |
| [`processing_summary_2016.json`](./processing_summary_2016.json) | 1 KB | Nhật ký thống kê kiểm soát chất lượng của OOT Cohort 2016 |
| [`HUONG_DAN_DU_LIEU_GOC.txt`](./HUONG_DAN_DU_LIEU_GOC.txt) | 2 KB | Ghi chú nguồn gốc tệp dữ liệu thô Freddie Mac 2015–2016 |

## Phân bố 3 kết cục đầu tiên trên các tập dữ liệu

| Tập dữ liệu | Tổng số khoản ($N$) | Quá hạn 90+ ($J = 1$) | Kết thúc 01/09 ($J = 2$) | Kiểm duyệt ($J = 0$) | Tỷ số mất cân bằng (IR) | EPV (7 biến) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Sample 2015 (Toàn mẫu)** | 49.974 | 2.048 (4,10%) | 37.237 (74,51%) | 10.689 (21,39%) | 23,40 | 292,6 |
| **Train 2015 (80%)** | 39.979 | 1.638 (4,10%) | 29.792 (74,52%) | 8.549 (21,38%) | 23,41 | **234,0** |
| **Test 2015 (20%)** | 9.995 | 410 (4,10%) | 7.445 (74,49%) | 2.140 (21,41%) | 23,38 | 58,6 |
| **OOT Cohort 2016** | 49.977 | 2.369 (4,74%) | 34.884 (69,80%) | 12.724 (25,46%) | 20,10 | 338,4 |
