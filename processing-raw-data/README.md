# Thu thập, Tiền xử lý & Làm sạch dữ liệu

Thư mục này chứa toàn bộ quy trình biến đổi dữ liệu thô cấp giao dịch tháng của **Freddie Mac** thành bảng dữ liệu phân tích sống sót cấp khoản vay (loan-level survival table), đảm bảo nhất quán tuyệt đối giữa hai thế hệ **Sample 2015** và **OOT Cohort 2016** và không rò rỉ dữ liệu (data leakage).

## Danh mục nội dung
- [Nguồn dữ liệu gốc](#nguồn-dữ-liệu-gốc)
- [Quy trình làm sạch & Gắn nhãn biến cố](#quy-trình-làm-sạch--gắn-nhãn-biến-cố)
- [Data Dictionary — 7 đặc trưng mô hình & Các trường sống sót chính](#data-dictionary--7-đặc-trưng-mô-hình--các-trường-sống-sót-chính)
- [Kiểm soát dịch chuyển phân phối (PSI) giữa 2015 và 2016](#kiểm-soát-dịch-chuyển-phân-phối-psi-giữa-2015-và-2016)
- [Giải thích các script trong thư mục `scripts/`](#giải-thích-các-script-trong-thư-mục-scripts)

---

## Nguồn dữ liệu gốc

Dữ liệu được lấy từ **Freddie Mac — Single-Family Loan-Level Dataset** (*General User Guide, Release 47*), bao gồm 2 tập độc lập theo năm khởi tạo:

| Tập dữ liệu | Số khoản vay gốc | Số bản ghi tháng (Performance) | Cửa sổ theo dõi | Số khoản bị loại | Số khoản hợp lệ sau làm sạch |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Sample 2015** (Train/Test) | 50.000 | 3.467.166 dòng (135 tháng) | 01/2015 – 03/2026 | 26 (24 UPB đầu = 0; 2 đứt quãng) | **49.974 khoản** (44 cột) |
| **OOT Cohort 2016** (Ngoài mẫu) | 50.000 | 3.421.458 dòng (126 tháng) | 01/2016 – 06/2026 | 23 (23 UPB đầu = 0; 0 đứt quãng) | **49.977 khoản** (44 cột) |

> *Lưu ý về dung lượng:* File lịch sử diễn biến gốc `sample_perf_2016.txt` có dung lượng ~385 MB nên không lưu trực tiếp trên GitHub; toàn bộ bảng dữ liệu sạch sau tổng hợp (`cox_analysis_2015.txt`, `cox_analysis_2016.txt` và `cox_split_assignments.txt`) đã được đóng gói đầy đủ tại [`processed/`](./processed/README.md) để người đọc có thể chạy tái lập ngay toàn bộ mô hình và kết quả.

---

## Quy trình làm sạch & Gắn nhãn biến cố

1. **Loại bỏ cột hằng số không mang thông tin:** Loại 5 cột hằng số (`amort_type = FRM`, `io_flag = N`, `prepay_penalty = N`, `valuation_method = 7`, `vantage4 = 9999`).
2. **Kiểm tra chất lượng & ngoại lai (Quality Control):**
   - Loại bỏ khoản vay có dư nợ gốc ban đầu bằng 0 (`excluded_first_upb_zero`) hoặc có khoảng trống đứt quãng lịch sử tháng (`excluded_history_gap`).
   - Gắn cờ và chuyển về giá trị thiếu đối với các bản ghi ngoại lai ngoài miền hợp lệ (`cltv_outside_range`, `oltv_outside_range`) và lưu riêng cờ `dti_missing` (4.019 khoản ở 2015; 2.527 khoản ở 2016).
   - **Không rò rỉ dữ liệu:** Giá trị trung vị điền thiếu (`CLTV = 79%`, `DTI = 35%`) được học **duy nhất trên tập Train 2015** và áp nguyên sang Test 2015 cũng như OOT Cohort 2016.
3. **Định nghĩa thời lượng sống sót & biến cố cạnh tranh:**
   - Gốc thời gian $t = 0$ đặt tại tháng đầu tiên khoản vay xuất hiện trong dữ liệu báo cáo ($M_i^{\text{đầu}}$); tuổi khoản vay lúc vào mẫu $A_i = M_i^{\text{đầu}} - M_i^{\text{FPD}} + 1$ được đưa vào làm đặc trưng kiểm soát nhập trễ.
   - Thời lượng theo dõi: $T_i = M_i^{\text{dừng}} - M_i^{\text{đầu}} > 0$ (đơn vị: tháng).
   - Ba trạng thái kết cục đầu tiên loại trừ nhau:
     - $J_i = 1$ (**Quá hạn 90+**): Lần đầu ghi nhận quá hạn từ 90 ngày trở lên. Nếu khoản vay vừa đạt 90+ vừa kết thúc trong cùng một tháng (`same_month_event_terminal`), ưu tiên gán $J_i = 1$.
     - $J_i = 2$ (**Biến cố cạnh tranh — Tất toán/Mãn hạn**): Khoản vay kết thúc trước khi xảy ra 90+ với mã kết thúc `01` (Prepaid/Matured) hoặc `09` (REO Disposition).
     - $J_i = 0$ (**Kiểm duyệt phải**): Hết cửa sổ quan sát mà chưa xảy ra biến cố nào, hoặc kết thúc hành chính mã `16` / `96`.
4. **Phân chia Train / Test cố định (`split_cox_data.py`):**
   - Chia Sample 2015 theo tỷ lệ **80% Train (39.979 khoản, 1.638 ca 90+) / 20% Test (9.995 khoản, 410 ca 90+)**, phân tầng theo biến cố 90+ với `seed = 42` và lưu cố định trong [`processed/cox_split_assignments.txt`](./processed/cox_split_assignments.txt).

---

## Data Dictionary — 7 đặc trưng mô hình & Các trường sống sót chính

### 1. Bộ 7 đặc trưng đầu vào mô hình Cox (chuẩn hóa thang đo cố định)

| Biến | Tên cột trong file sạch | Ý nghĩa & Đơn vị | Công thức chuẩn hóa đưa vào mô hình | Ý nghĩa 1 đơn vị tăng của hệ số HR |
| :--- | :--- | :--- | :--- | :--- |
| **FICO** | `classic_fico` | Điểm tín dụng cá nhân (300–850) | $z_F = (\text{FICO} - 750) / 50$ | Tăng thêm **+50 điểm FICO** |
| **Lãi suất ($r$)** | `orig_rate` | Lãi suất vay hợp đồng ban đầu (%) | $z_r = r - 4$ | Tăng thêm **+1 điểm % lãi suất** |
| **UPB** | `orig_upb` | Dư nợ gốc ban đầu (USD) | $z_U = \text{UPB} / 100.000$ | Tăng thêm **+100.000 USD dư nợ** |
| **CLTV** | `cltv` | Tỷ lệ tổng dư nợ / giá trị tài sản (%) | $z_C = \text{CLTV} / 10$ *(điền thiếu 79%)* | Tăng thêm **+10 điểm % CLTV** |
| **DTI** | `dti` | Tỷ lệ tổng nợ / thu nhập (%) | $z_D = \text{DTI} / 10$ *(điền thiếu 35%)* | Tăng thêm **+10 điểm % DTI** |
| **Tuổi vào mẫu ($A$)** | `entry_age_months` | Số tháng từ kỳ trả đầu (FPD) tới lúc vào mẫu | $z_A = A / 12$ | Vào mẫu muộn hơn **+12 tháng (1 năm)** |
| **Cờ thiếu DTI** | `dti_missing` | Chỉ báo hồ sơ thiếu thông tin DTI (`0/1`) | $z_M = \mathbb{1}\{\text{DTI thiếu}\}$ | Hồ sơ thiếu DTI so với có DTI |

### 2. Các trường theo dõi thời gian & trạng thái sống sót (trong bộ 44 cột)

| Tên cột | Ý nghĩa |
| :--- | :--- |
| `loan_id` | Mã định danh duy nhất của khoản vay |
| `first_period` / `exit_period` | Tháng đầu tiên và tháng dừng quan sát (`YYYYMM`) |
| `duration_months` | Thời lượng theo dõi $T_i$ (từ 1 đến 134 tháng ở 2015; 1 đến 125 tháng ở 2016) |
| `event` | Chỉ báo biến cố 90+ (`1`: có quá hạn 90+, `0`: không) |
| `exit_reason` | Lý do rời tập nguy cơ (`delinquency_90`, `terminal_01`, `terminal_09`, `terminal_16`, `terminal_96`, `end_of_observation`) |
| `terminal_code` | Mã kết thúc khoản vay từ dữ liệu gốc Freddie Mac |
| `same_month_event_terminal` | Cờ nhận diện khoản vay có 90+ trùng tháng kết thúc (30 khoản ở 2015; 23 khoản ở 2016) |

---

## Kiểm soát dịch chuyển phân phối (PSI) giữa 2015 và 2016

| Đặc trưng | TB 2015 | Trung vị 2015 | ĐLC 2015 | TB 2016 | Trung vị 2016 | ĐLC 2016 | **PSI (Train 2015 vs OOT 2016)** | Đánh giá |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **FICO (điểm)** | 749,75 | 760,0 | 47,51 | 748,78 | 757,0 | 46,71 | `0,0016` | Rất ổn định |
| **Lãi suất ban đầu (%)** | 3,97 | 4,00 | 0,45 | 3,79 | 3,75 | 0,47 | **`0,2504`** | **Dịch chuyển đáng kể ($\ge 0,25$)** |
| **UPB ban đầu (USD)** | 224.003 | 200.000 | 119.982 | 234.005 | 215.000 | 118.969 | `0,0109` | Rất ổn định |
| **CLTV đã làm sạch (%)** | 74,37 | 79,0 | 17,62 | 73,82 | 78,0 | 17,29 | `0,0007` | Rất ổn định |
| **DTI đã làm sạch (%)** | 33,84 | 35,0 | 9,39 | 34,09 | 35,0 | 9,37 | `0,0012` | Rất ổn định |
| **Tuổi vào mẫu (tháng)** | 1,34 | 0,0 | 7,15 | 0,40 | 0,0 | 2,94 | `0,0004` | Rất ổn định |
| **Cờ thiếu DTI (tỷ lệ)** | 0,0804 | 0,0 | 0,2719 | 0,0506 | 0,0 | 0,2191 | `0,0148` | Rất ổn định |

> **Nhận xét nhanh:** 6/7 đặc trưng hoàn toàn ổn định ($\text{PSI} < 0,02$). Duy nhất **lãi suất hợp đồng ban đầu** có $\text{PSI} = 0,2504$ do mặt bằng lãi suất thế chấp năm 2016 giảm xuống thấp hơn năm 2015 (trung vị từ 4,00% xuống 3,75%).

---

## Giải thích các script trong thư mục `scripts/`

- [`preprocess_cox_handover.py`](./scripts/preprocess_cox_handover.py): Pipeline tiền xử lý chuẩn bàn giao cho Sample 2015 (sinh ra `cox_analysis_2015.txt` và `processing_summary_2015.json` kèm 16 bộ kiểm thử chất lượng tự động).
- [`preprocess_loans.py`](./scripts/preprocess_loans.py): Phiên bản tiền xử lý Sample 2015 trước bước đóng gói bàn giao.
- [`build_cox_data.py`](./scripts/build_cox_data.py): Tạo bảng sống sót cấp khoản vay từ tệp khởi tạo (origination) và lịch sử tháng (performance).
- [`split_cox_data.py`](./scripts/split_cox_data.py): Chia mẫu Train/Test phân tầng theo trạng thái 90+ (80/20, `seed = 42`).
- [`build_handover_docs.py`](./scripts/build_handover_docs.py): Sinh tài liệu mô tả bảng dữ liệu bàn giao.
