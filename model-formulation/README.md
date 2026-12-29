# Xây dựng mô hình Cox PH, Kiểm định & Benchmark xử lý mất cân bằng

Thư mục này trình bày toàn bộ nền tảng toán học, mã nguồn thực nghiệm tái lập 100% và các bảng hệ số đối chiếu cho mô hình **Cause-Specific Cox Proportional Hazards** trong bài toán rủi ro tín dụng thế chấp.

## Danh mục nội dung
- [I. Ký hiệu và thiết lập bài toán sống sót](#i-ký-hiệu-và-thiết-lập-bài-toán-sống-sót)
- [II. Mô hình Cause-Specific Cox PH (M0 và M5)](#ii-mô-hình-cause-specific-cox-ph-m0-và-m5)
- [III. Ước lượng Efron, Hazard nền Breslow và Đệ quy CIF](#iii-ước-lượng-efron-hazard-nền-breslow-và-đệ-quy-cif)
- [IV. Bộ thước đo đánh giá & Benchmark mất cân bằng](#iv-bộ-thước-đo-đánh-giá--benchmark-mất-cân-bằng)
- [V. Hướng dẫn chạy lại toàn bộ thực nghiệm](#v-hướng-dẫn-chạy-lại-toàn-bộ-thực-nghiệm)
- [VI. Giải thích các tệp mã nguồn](#vi-giải-thích-các-tệp-mã-nguồn)

---

## I. Ký hiệu và thiết lập bài toán sống sót

- $T_i = \min(T_i^*, C_i) > 0$: Thời lượng theo dõi quan sát được của khoản vay $i$ (đơn vị: tháng, tính từ tháng đầu tiên khoản vay xuất hiện trên báo cáo).
- $J_i \in \{0, 1, 2\}$: Loại biến cố xảy ra đầu tiên:
  - $J_i = 1$: Lần đầu quá hạn từ 90 ngày trở lên (**90+**, biến cố đích).
  - $J_i = 2$: Tất toán / mãn hạn mã `01/09` (**biến cố cạnh tranh**).
  - $J_i = 0$: **Kiểm duyệt phải** (hết cửa sổ quan sát hoặc kết thúc mã `16/96`).
- $R(t) = \{j : T_j \ge t\}$: Tập nguy cơ tại tháng $t$; $D_k(t) = \{i : T_i = t, J_i = k\}$ với $d_k(t) = |D_k(t)|$.
- $\mathbf{x}_i \in \mathbb{R}^7$: Vector 7 đặc trưng đã chuẩn hóa (`fico`, `rate`, `upb`, `cltv`, `dti`, `age`, `missing`).

---

## II. Mô hình Cause-Specific Cox PH (M0 và M5)

Với hai nguyên nhân loại trừ nhau ($k \in \{1, 2\}$), hàm nguy cơ nguyên nhân cụ thể (cause-specific hazard) được biểu diễn dưới dạng bán tham số:

$$
h_k(t \mid \mathbf{x}) = h_{0k}(t) \exp\left(\boldsymbol{\beta}_k^\top \mathbf{x}\right), \quad k \in \{1, 2\}
$$

Khi ước lượng cho nhánh nguyên nhân $k$, các biến cố thuộc nguyên nhân còn lại được xử lý như quan sát kiểm duyệt phải tại thời điểm xảy ra.

- **Mô hình chính M0 (Cox tuyến tính 7 biến):** Giữ 7 đặc trưng tuyến tính chuẩn hóa cho cả hai nhánh Cox 1 (`90+`) và Cox 2 (`01/09`), được chọn nhờ quy tắc 1-SE trên 5-fold CV và khả năng diễn giải minh bạch cho quản trị rủi ro.
- **Mô hình mở rộng M5 (`nonlinear_time`):** Bổ sung tính phi tuyến bậc hai của điểm tín dụng ($\text{FICO}^2$) và các tương tác đổi hệ số sau tháng thứ 36 ($\mathbb{1}\{t > 36\} \times \text{FICO}, \text{UPB}, \text{Age}$) để xử lý các biến có bằng chứng vi phạm giả định nguy cơ tỷ lệ (kiểm định Schoenfeld rank + Benjamini–Hochberg).

---

## III. Ước lượng Efron, Hazard nền Breslow và Đệ quy CIF

### 1. Hàm hợp lý bộ phận Efron (có trọng số $w_i$)
Vì dữ liệu được báo cáo theo lưới tháng, nhiều khoản vay cùng xảy ra biến cố tại cùng một tháng $t$. Phương pháp xấp xỉ **Efron** được giải bằng thuật toán Newton–Raphson tự xây dựng (khớp chính xác với thư viện `lifelines` tới sai số cực đại $8,38 \times 10^{-12}$ ở Cox 1 và $5,01 \times 10^{-10}$ ở Cox 2):

$$
L_k(\boldsymbol{\beta}_k) = \prod_{t} \frac{\exp\left(\sum_{i \in D_k(t)} w_i \boldsymbol{\beta}_k^\top \mathbf{x}_i\right)}{\prod_{l=0}^{d_k(t)-1} \left[\sum_{j \in R(t)} w_j e^{\boldsymbol{\beta}_k^\top \mathbf{x}_j} - \frac{l}{d_k(t)} \sum_{j \in D_k(t)} w_j e^{\boldsymbol{\beta}_k^\top \mathbf{x}_j}\right]}
$$

### 2. Ước lượng hazard tích lũy nền Breslow

$$
\Delta \hat{H}_{0k}(t) = \frac{\sum_{i \in D_k(t)} w_i}{\sum_{j \in R(t)} w_j \exp(\hat{\boldsymbol{\beta}}_k^\top \mathbf{x}_j)}
$$

### 3. Đệ quy hàm mũ tính Xác suất biến cố tích lũy (CIF)
Tại mỗi tháng $m \in \{1, \dots, 120\}$, đặt $a_{km} = \Delta \hat{H}_{0k}(m) \exp(\hat{\boldsymbol{\beta}}_k^\top \mathbf{x})$ và $a_m = a_{1m} + a_{2m}$:

$$
S_m = S_{m-1} e^{-a_m}, \qquad F_{km} = F_{k,m-1} + S_{m-1}\left(1 - e^{-a_m}\right)\frac{a_{km}}{a_m}, \quad k \in \{1, 2\}
$$

Khởi tạo $S_0 = 1, F_{10} = F_{20} = 0$. Phép cập nhật đệ quy bảo toàn chính xác tuyệt đối tổng xác suất:

$$
S_m + F_{1m} + F_{2m} = 1, \quad \forall m
$$

---

## IV. Bộ thước đo đánh giá & Benchmark mất cân bằng

### 1. Bộ thước đo đánh giá sống sót có kiểm duyệt
- **Dynamic C-index:** Xếp hạng thứ tự nguy cơ trên tất cả các cặp so sánh được ($T_i < T_j, J_i = 1$) — 2.331.530 cặp trên Test 2015 và 76.775.919 cặp trên OOT 2016; khoảng tin cậy 95% bằng 200 lần bootstrap (`seed = 20261114`).
- **IPCW Brier Score & Brier Skill Score (BSS):** Đánh giá độ chính xác xác suất tích lũy $F_1(h \mid \mathbf{x})$ tại 5 mốc $h \in \{12, 24, 36, 60, 120\}$ tháng bằng trọng số nghịch đảo xác suất kiểm duyệt $w_i(h)$ từ Kaplan–Meier kiểm duyệt $\hat{G}(t)$, đối chiếu với mốc **Aalen–Johansen hằng** ước lượng trên Train 2015.
- **IPCW ROC-AUC, IPCW PR-AUC, Hiệu chuẩn 5 nhóm & Lift:** Đo năng lực phân tầng rủi ro thực tế trong môi trường biến cố hiếm.

### 2. Thiết kế Benchmark xử lý mất cân bằng (Leak-Free — chỉ chạy trên Train 2015)
Tất cả 10 cấu hình được đối chiếu công bằng trên cùng Test 2015 và OOT Cohort 2016:
- **M0 (Baseline):** Cox tuyến tính 7 biến gốc ($w_i \equiv 1$).
- **M1 (`w+ = 5` & `balanced w+ ≈ 23,41`):** Weighted Cox Efron — đánh giá cả 2 biến thể *chưa hiệu chỉnh nền (`raw`)* và *đã hiệu chỉnh lại hazard nền Breslow trên Train gốc (`recal`)*.
- **M2 (`Undersampling 1:5`):** Giữ toàn bộ 1.638 ca 90+, lấy mẫu phân tầng 8.190 ca không 90+ (tổng 9.828 khoản) — `raw` & `recal`.
- **M3 (`Survival-SMOTE 3×`):** Nội suy $k = 5$ láng giềng gần nhất tách theo `dti_missing`, sinh thêm 4.914 ca 90+ nhân tạo (tổng 44.893 khoản) — `raw` & `recal`.
- **M5 (`nonlinear_time`):** Mô hình mở rộng phi tuyến + tương tác sau tháng 36.
- **Tối ưu ngưỡng quyết định hậu kiểm (Post-hoc Thresholding):** Học 8 quy tắc ngưỡng (`0,50`, `F1`, `F2`, `Bayes 10:1 / 20:1 / 30:1`, `Top-10%`, `Top-20%`) trên Train 2015 từ xác suất hiệu chuẩn của M0.

---

## V. Hướng dẫn chạy lại toàn bộ thực nghiệm

Cài đặt các thư viện cần thiết:
```bash
pip install numpy pandas scipy scikit-learn matplotlib
```

Chạy script hợp nhất từ thư mục gốc của repository:
```bash
python model-formulation/run_unified_2015_2016_imbalance.py
```

Script tự động đọc dữ liệu từ `processing-raw-data/processed/` và hệ số đối chiếu tại `model-formulation/reference-coefficients/`, sau đó xuất toàn bộ **13 bảng CSV/JSON** vào `analysis/tables/` và **10 biểu đồ (7 PNG + 3 PDF)** vào `analysis/figures/`. Tệp `analysis/tables/verification_checks.json` xác nhận `"all_verified": true`.

---

## VI. Giải thích các tệp mã nguồn

- **[`run_unified_2015_2016_imbalance.py`](./run_unified_2015_2016_imbalance.py) *(Script chính)*:** Pipeline hợp nhất chạy đầu cuối toàn bộ M0, M5, OOT 2016, kiểm toán PSI/EPV/IR, benchmark 10 cấu hình mất cân bằng, tối ưu ngưỡng và xuất biểu đồ.
- **[`reference-coefficients/`](./reference-coefficients/README.md):** Chứa 7 tệp CSV hệ số đối chiếu từ `lifelines` để kiểm chứng tự động bộ giải Newton–Raphson Efron và kết quả M5.
- **[`stage-scripts/`](./stage-scripts/):** Lưu giữ các script nghiên cứu chuyên sâu theo từng giai đoạn phát triển trên Sample 2015:
  - `run_cox_evaluation.py`: Đánh giá mô hình Cox cơ sở ban đầu.
  - `refine_cox_fico.py`: So sánh 5-fold CV dạng hàm FICO (tuyến tính, bậc hai, RCS 3 nút, RCS 4 nút).
  - `cox_cv_time_cif.py` & `cox_cv_null.py`: So sánh 3-fold CV tuyến tính / tương tác thời gian / M5 và tính Brier mốc Aalen–Johansen.
  - `cox_evaluation_final.py`: Đánh giá cố định M0 & M5 trên Test 2015 với 200 lần bootstrap.
  - `cox_remaining_diagnostics.py`, `cox_robust_cv.py`, `cox_robust_diagnostics.py`: Kiểm định Schoenfeld, LR test và 5 kịch bản phân tích độ nhạy (đảo ưu tiên trùng tháng, chỉ giữ tuổi vào mẫu $A_i = 0$, kiểm tra khả thi chia cắt theo thời gian).
