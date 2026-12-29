# Phân tích rủi ro quá hạn khoản vay thế chấp với mô hình Cox Proportional Hazards & Biến cố cạnh tranh

Sử dụng bộ dữ liệu thực tế cấp khoản vay thế chấp nhà ở của **Freddie Mac** (*Single-Family Loan-Level Dataset*, gồm gần **100.000 khoản vay** và **6,89 triệu bản ghi diễn biến theo tháng** across 2 thế hệ 2015–2016), repository này xây dựng quy trình phân tích sống sót (Survival Analysis) hoàn chỉnh để dự báo xác suất **lần đầu quá hạn từ 90 ngày trở lên (90+)** theo thời gian trong sự hiện diện của **biến cố cạnh tranh (tất toán/mãn hạn sớm)**.

Quá trình phân tích bao gồm 6 giai đoạn chính, người đọc có thể truy cập trực tiếp bằng cách nhấn vào từng bước bên dưới:

1. [Hiểu bài toán kinh tế – tín dụng](#bài-toán-kinh-tế--tín-dụng)
2. [Thu thập & Tiền xử lý dữ liệu](./processing-raw-data/README.md)
3. [Dữ liệu đã làm sạch & Phân chia Train/Test](./processing-raw-data/processed/README.md)
4. [Xây dựng mô hình Cox PH, Kiểm định & Benchmark mất cân bằng](./model-formulation/README.md)
5. [Phân tích kết quả, Kể chuyện qua dữ liệu (Insights) & Đề xuất chính sách](./analysis/README.md)
6. [Báo cáo học thuật & Slide thuyết trình](./report/README.md)

Trong file `README.md` gốc này sẽ trình bày tổng quan bài toán, mục tiêu phân tích, các kết quả nổi bật nhất và hướng dẫn thứ tự đọc từng thư mục trong repository.

---

## Danh mục nội dung
- [Bài toán kinh tế – tín dụng](#bài-toán-kinh-tế--tín-dụng)
- [Mục tiêu phân tích](#mục-tiêu-phân-tích)
- [Tóm tắt kết quả nổi bật](#tóm-tắt-kết-quả-nổi-bật)
- [Giải thích cấu trúc repo & Công nghệ sử dụng](#giải-thích-cấu-trúc-repo--công-nghệ-sử-dụng)
- [Lời kết](#lời-kết)

---

## Bài toán kinh tế – tín dụng

### Định nghĩa rủi ro quá hạn 90+ và biến cố cạnh tranh
Trong quản trị rủi ro tín dụng bán lẻ (đặc biệt với danh mục cho vay thế chấp nhà ở có kỳ hạn dài 15–30 năm), trạng thái **quá hạn từ 90 ngày trở lên (90+ delinquency)** là cột mốc cảnh báo rủi ro tín dụng nghiêm trọng (theo chuẩn mực báo cáo và đo lường rủi ro tín dụng như Basel / IFRS 9).

Tuy nhiên, trong vòng đời thực tế của một khoản vay thế chấp, **quá hạn 90+** không phải là kết cục duy nhất:
- **Biến cố đích ($J = 1$):** Khoản vay lần đầu ghi nhận quá hạn từ 90 ngày trở lên.
- **Biến cố cạnh tranh ($J = 2$):** Khoản vay **tất toán sớm, tái cấp vốn (refinance) hoặc mãn hạn** (mã kết thúc `01/09`) trước khi kịp xảy ra 90+. Một khi khoản vay đã tất toán, xác suất quá hạn 90+ về sau bằng 0.
- **Kiểm duyệt phải ($J = 0$):** Kết thúc cửa sổ theo dõi nhưng khoản vay vẫn đang hoạt động bình thường (chưa ghi nhận biến cố nào).

### Tại sao các mô hình phân loại truyền thống chưa đủ?
Các mô hình phân loại nhị phân truyền thống (Logistic Regression, XGBoost phân loại trên cửa sổ cố định 12 tháng hoặc 24 tháng) thường gặp 3 hạn chế lớn:
1. **Bỏ qua yếu tố thời gian:** Không phân biệt được một khoản vay rơi vào quá hạn ở tháng thứ 12 với khoản vay quá hạn ở tháng thứ 58, dù giá trị dòng tiền và tổn thất dự phòng hoàn toàn khác nhau.
2. **Lãng phí thông tin kiểm duyệt:** Buộc phải loại bỏ hoặc gắn nhãn sai lệch các khoản vay chưa đủ thời gian quan sát.
3. **Thiên lệch khi bỏ qua biến cố cạnh tranh:** Nếu gộp chung các khoản vay tất toán sớm vào nhóm kiểm duyệt thông thường (ước lượng $1 - S_{\text{KM}}(t)$), xác suất quá hạn tích lũy sẽ bị **phóng đại có hệ thống**, đặc biệt khi tỷ lệ tất toán sớm trong danh mục lên tới **70%–75%**.

---

## Mục tiêu phân tích

Dự án hướng tới 4 mục tiêu trọng tâm, đi từ mô hình toán học đến ra quyết định quản trị rủi ro thực tế:

1. **Xây dựng khung mô hình Cox theo nguyên nhân (Cause-Specific Cox PH):** Ước lượng đồng thời 2 nhánh nguy cơ (*Quá hạn 90+* và *Tất toán 01/09*) bằng hàm hợp lý bộ phận **Efron**, kết hợp hazard nền **Breslow** và đệ quy hàm mũ để tính **Hàm xác suất biến cố tích lũy (CIF)** bảo toàn tuyệt đối $S_m + F_{1m} + F_{2m} = 1$.
2. **Kiểm định nghiêm ngặt trong mẫu & ngoài mẫu độc lập theo thời gian (OOT):** Không chỉ kiểm thử trên tập **Test 2015 ($N = 9.995$)** mà còn khóa toàn bộ tham số để kiểm định trên thế hệ độc lập **OOT Cohort 2016 ($N = 49.977$)** — giai đoạn chịu trực tiếp cú sốc kinh tế **COVID-19** và dịch chuyển lãi suất (PSI = 0,2504).
3. **Kiểm toán & giải bài toán mất cân bằng dữ liệu một cách khoa học:** Với tỷ lệ 90+ chỉ chiếm **4,10%** (IR = 23,4), thực nghiệm đối chứng toàn diện giữa **Weighted Cox**, **Stratified Undersampling 1:5**, **Survival-SMOTE 3×** (trước & sau hiệu chỉnh nền Breslow) so với **tối ưu ngưỡng quyết định hậu kiểm nhạy chi phí (Bayes / Top-k%)**.
4. **Kể chuyện qua dữ liệu & Đề xuất chính sách:** Chuyển hóa các chỉ số thống kê (Hazard Ratio, Lift, Calibration, Cost-sensitive Threshold) thành khuyến nghị hành động cụ thể cho bộ phận thẩm định và giám sát cảnh báo sớm (Early Warning System).

---

## Tóm tắt kết quả nổi bật

| Hạng mục đánh giá | Test 2015 ($N = 9.995$) | OOT Cohort 2016 ($N = 49.977$) | Ý nghĩa thực tiễn |
| :--- | :---: | :---: | :--- |
| **C-index động — M0 (Tuyến tính 7 biến)** | **0,7414** `[0,7158; 0,7647]` | **0,7302** `[0,7189; 0,7387]` | Xếp hạng rủi ro ổn định trên mẫu độc lập lớn gấp 5 lần |
| **C-index động — M5 (Phi tuyến + $T > 36$)** | **0,7476** `[0,7276; 0,7680]` | **0,7386** `[0,7268; 0,7474]` | Mở rộng phi tuyến FICO & tương tác thời gian tăng **+0,0085** OOT |
| **Tập trung rủi ro Top 20% (Nhóm 5, 60m)** | **48,7%** số ca (Lift **2,43×**) | **45,8%** số ca (Lift **2,30×**) | Tập trung giám sát 20% danh mục bắt gần **1/2 tổng ca 90+** |
| **Tập trung rủi ro Top 40% (Nhóm 4–5, 60m)** | **76,4%** số ca | **70,8%** số ca | Tách biệt rõ nhóm an toàn (0,40%) và nhóm rủi ro cao (6,41%, gấp **16×**) |
| **Sai số xác suất IPCW Brier (60m / 120m)** | BSS **+2,29%** / **+3,15%** | BSS **+1,97%** / **+2,59%** | Vượt chuẩn Aalen–Johansen hằng ở mọi mốc kỳ hạn (12–120 tháng) |
| **Ngưỡng quyết định Bayes 20:1 ($\tau = 4,76\%$)** | Recall **40,7%** (Alert 13,1%) | Recall **30,9%** (Alert 11,2%) | Giảm tối đa chi phí kỳ vọng; ngưỡng mặc định 0,50 bỏ lọt **100%** ca |

> **Phát hiện quan trọng về mất cân bằng dữ liệu:** Do chỉ số **EPV = 234,0** đã rất dồi dào, việc áp dụng Weighted Cox, Undersampling 1:5 hay Survival-SMOTE **không hiệu chỉnh nền** sẽ phóng đại CIF 60 tháng lên **3,4–8,9 lần** và làm sụp đổ BSS xuống tới **−187,5%**. Giải pháp tối ưu nhất là **giữ nguyên mô hình M0 hiệu chuẩn tốt** kết hợp **hạ ngưỡng quyết định hậu kiểm theo ma trận chi phí**.

---

## Giải thích cấu trúc repo & Công nghệ sử dụng

### Thứ tự đọc repository
Mỗi thư mục đều có kèm một file **`README.md` riêng** nên được đọc trước khi xem mã nguồn hoặc dữ liệu bên trong:

1. **[`processing-raw-data/`](./processing-raw-data/README.md):** Mô tả nguồn dữ liệu Freddie Mac, bộ quy tắc làm sạch (từ 6,89 triệu dòng lịch sử tháng xuống bảng sống sót cấp khoản vay 44 cột), Data Dictionary đầy đủ, kiểm tra phân phối PSI và các script tiền xử lý trong `scripts/` cùng dữ liệu sạch trong `processed/`.
2. **[`model-formulation/`](./model-formulation/README.md):** Trình bày chi tiết khung toán học (Cause-Specific Cox PH, Efron, Breslow, CIF đệ quy, IPCW Brier, ngưỡng Bayes), script hợp nhất chạy lại toàn bộ thực nghiệm (`run_unified_2015_2016_imbalance.py`), các script từng giai đoạn (`stage-scripts/`) và bảng hệ số đối chiếu `lifelines` (`reference-coefficients/`).
3. **[`analysis/`](./analysis/README.md):** Phần **quan trọng nhất về mặt phân tích & kể chuyện dữ liệu (Data Storytelling)** — tổng hợp toàn bộ 7 biểu đồ trực quan (`figures/`), 13 bảng kết quả đã kiểm chứng (`tables/`), phân tích sâu từng Insight và đề xuất chính sách quản trị rủi ro tín dụng.
4. **[`report/`](./report/README.md):** Chứa toàn văn báo cáo học thuật 50 trang (`Bao_cao_Cox_PH_2026.pdf`) và bộ slide thuyết trình Beamer 36 trang (`Slide_Cox_PH_2026.pdf`).

### Công nghệ & Thư viện sử dụng
- **Python 3.12+:** Xây dựng pipeline tiền xử lý dữ liệu quy mô triệu dòng, tự cài đặt bộ giải Newton–Raphson Efron & Breslow (khớp với `lifelines` tới sai số $8,38 \times 10^{-12}$), chạy bootstrap 200 lần, benchmark mất cân bằng và tối ưu ngưỡng.
- **NumPy, Pandas, SciPy, Scikit-learn:** Xử lý dữ liệu bảng, tối ưu số, kiểm định thống kê (Schoenfeld, LR test, Benjamini–Hochberg), Survival-SMOTE (k-NN) và đánh giá IPCW ROC/PR-AUC.
- **Matplotlib:** Trực quan hóa toàn bộ biểu đồ đường cong CIF, hiệu chuẩn 5 nhóm, so sánh mất cân bằng và đường cong Precision–Recall.
- **lifelines:** Dùng làm chuẩn đối chứng độc lập kiểm nghiệm độ chính xác của thuật toán tự xây dựng.
- **LaTeX / Overleaf:** Biên soạn báo cáo học thuật và slide thuyết trình.

---

## Lời kết

Dự án này là kết quả nghiên cứu nghiêm túc và tâm huyết của em cùng nhóm nghiên cứu môn *Các mô hình toán ứng dụng* (lớp K68A2 Toán – Tin, Khoa Toán – Cơ – Tin học, Trường Đại học Khoa học Tự nhiên – ĐHQGHN) dưới sự hướng dẫn tận tình của **TS. Nguyễn Trọng Hiếu**.

Thông qua dự án này, em đã rèn luyện toàn diện tư duy mô hình hóa toán học gắn với bài toán kinh doanh thực tế: từ làm sạch hàng triệu bản ghi dữ liệu tài chính, xử lý biến cố cạnh tranh và mất cân bằng dữ liệu, kiểm định ngoài mẫu trước cú sốc vĩ mô COVID-19, cho tới việc chuyển hóa kết quả thống kê thành ngưỡng quyết định và khuyến nghị vận hành cụ thể.

Em xin chân thành cảm ơn các anh chị và các bạn độc giả đã dành thời gian đọc và theo dõi dự án. Mọi góp ý để dự án hoàn thiện hơn xin vui lòng gửi về thông tin liên hệ bên dưới.

**Thông tin liên hệ:**
- **Tác giả:** Nguyễn Văn Bình (cùng cộng sự nhóm nghiên cứu: Nguyễn Thu Hường, Nguyễn Thị Thanh Mai)
- **Email:** binhnguyenvan422@gmail.com
- **GitHub:** [https://github.com/EnbacMig21](https://github.com/EnbacMig21)
