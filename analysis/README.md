# Phân tích kết quả, Kể chuyện qua dữ liệu (Insights) & Đề xuất chính sách

_Thư mục này chứa toàn bộ kết quả trực quan hóa (`figures/` gồm 7 biểu đồ PNG chất lượng cao và 3 bản PDF vector) cùng 13 bảng dữ liệu tổng hợp đã kiểm chứng (`tables/`, với `verification_checks.json` xác nhận `"all_verified": true`)._

Ta cùng bước vào phần phân tích và kể chuyện qua dữ liệu.

## Danh mục nội dung
- [Bối cảnh & Các từ viết tắt](#bối-cảnh--các-từ-viết-tắt)
- [Tổng quan danh mục & Đường cong sống sót Aalen–Johansen](#tổng-quan-danh-mục--đường-cong-sống-sót-aalenjohansen)
- [Các thông tin giá trị (Key Insights)](#các-thông-tin-giá-trị-key-insights)
  - [Insight 1: Tác động trái chiều giữa rủi ro Quá hạn 90+ và Tất toán sớm](#insight-1-tác-động-trái-chiều-giữa-rủi-ro-quá-hạn-90-và-tất-toán-sớm)
  - [Insight 2: Hiệu quả phân tầng rủi ro vượt trội tại mốc 60 tháng (Calibration & Lift)](#insight-2-hiệu-quả-phân-tầng-rủi-ro-vượt-trội-tại-mốc-60-tháng-calibration--lift)
  - [Insight 3: Kiểm định độc lập ngoài mẫu (OOT 2016) & Cú sốc vĩ mô COVID-19](#insight-3-kiểm-định-độc-lập-ngoài-mẫu-oot-2016--cú-sốc-vĩ-mô-covid-19)
  - [Insight 4: Cái bẫy tái lấy mẫu trong mất cân bằng dữ liệu (Imbalance Trap)](#insight-4-cái-bẫy-tái-lấy-mẫu-trong-mất-cân-bằng-dữ-liệu-imbalance-trap)
  - [Insight 5: Tối ưu ngưỡng quyết định nhạy chi phí (Cost-Sensitive Thresholding)](#insight-5-tối-ưu-ngưỡng-quyết-định-nhạy-chi-phí-cost-sensitive-thresholding)
- [Đề xuất chính sách quản trị rủi ro tín dụng](#đề-xuất-chính-sách-quản-trị-rủi-ro-tín-dụng)

---

## Bối cảnh & Các từ viết tắt

Ban quản trị rủi ro của tổ chức tín dụng cần trả lời ba câu hỏi mang tính sống còn đối với danh mục cho vay thế chấp dài hạn:
1. **Yếu tố nào thực sự đẩy nhanh tốc độ quá hạn 90+**, và yếu tố nào lại thúc đẩy khách hàng **tất toán/tái cấp vốn sớm**?
2. **Mô hình có còn đứng vững khi mang sang một thế hệ khoản vay mới (OOT Cohort 2016)** trong bối cảnh thị trường chịu biến động lãi suất và cú sốc đại dịch **COVID-19**?
3. Khi tỷ lệ quá hạn chỉ khoảng **4%**, ngân hàng nên **dùng kỹ thuật tái lấy mẫu (SMOTE/Weighted/Undersampling)** hay **giữ xác suất hiệu chuẩn và tối ưu ngưỡng cảnh báo theo chi phí**?

### Bảng từ viết tắt & Thuật ngữ

| Từ viết tắt | Tên đầy đủ / Ý nghĩa |
| :--- | :--- |
| **90+** | Trạng thái khoản vay lần đầu quá hạn từ 90 ngày trở lên (biến cố đích $J = 1$) |
| **01/09** | Khoản vay tất toán sớm, tái cấp vốn hoặc mãn hạn trước khi 90+ (biến cố cạnh tranh $J = 2$) |
| **CIF** | *Cumulative Incidence Function* — Xác suất tích lũy xảy ra biến cố đến mốc tháng $t$ |
| **HR** | *Hazard Ratio* ($e^\beta$) — Tỷ số tốc độ nguy cơ tức thời khi đặc trưng tăng thêm 1 đơn vị chuẩn hóa |
| **AJ** | *Aalen–Johansen* — Ước lượng CIF phi tham số thực tế (mốc đối chứng không điều kiện) |
| **IPCW** | *Inverse Probability of Censoring Weighting* — Trọng số hiệu chỉnh sai lệch do kiểm duyệt phải |
| **BSS** | *Brier Skill Score* — Mức giảm tương đối sai số Brier của mô hình so với mốc AJ hằng (%) |
| **Lift** | Tỷ số giữa tỷ lệ 90+ quan sát của một nhóm nguy cơ so với tỷ lệ trung bình toàn danh mục |
| **PSI** | *Population Stability Index* — Chỉ số đo mức độ dịch chuyển phân phối đặc trưng ($\ge 0,25$: cảnh báo cao) |
| **EPV** | *Events Per Variable* — Số biến cố đích trên mỗi tham số mô hình (ngưỡng an toàn $\ge 10\text{–}20$) |
| **OOT** | *Out-of-Time* — Kiểm định độc lập ngoài mẫu trên thế hệ khoản vay năm sau (Cohort 2016) |

---

## Tổng quan danh mục & Đường cong sống sót Aalen–Johansen

Trên **49.974 khoản vay của Sample 2015**, trung vị thời lượng theo dõi đạt **61 tháng** (IQR: 34–100 tháng, tối đa 134 tháng). Ở **OOT Cohort 2016** ($N = 49.977$), trung vị thời lượng là **55 tháng** (IQR: 40–113 tháng, tối đa 125 tháng).

<p align="center">
  <img width="88%" src="./figures/followup_duration_2015.png" alt="Phân bố thời lượng theo dõi Sample 2015">
  <br><i>Hình 1: Phân bố thời lượng theo dõi quan sát kể từ tháng đầu báo cáo (Sample 2015, N = 49.974).</i>
</p>

Bức tranh tổng thể theo ước lượng phi tham số **Aalen–Johansen** cho thấy một thực tế cực kỳ quan trọng của danh mục cho vay thế chấp: **biến cố cạnh tranh (tất toán/tái cấp vốn) áp đảo hoàn toàn về quy mô so với quá hạn 90+**.

<p align="center">
  <img width="88%" src="./figures/aalen_johansen_2015.png" alt="Đường cong Aalen-Johansen 3 trạng thái Sample 2015">
  <br><i>Hình 2: Xác suất tích lũy Aalen–Johansen cho ba trạng thái trên Sample 2015 (bảo toàn S + F1 + F2 = 1).</i>
</p>

| Mốc kỳ hạn | Sample 2015: $F_1$ (90+) | Sample 2015: $F_2$ (01/09) | Sample 2015: $S_{\text{all}}$ | OOT 2016: $F_1$ (90+) | OOT 2016: $F_2$ (01/09) | OOT 2016: $S_{\text{all}}$ |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **12 tháng** | 0,136% | 6,755% | 93,108% | 0,160% | 5,255% | 94,585% |
| **24 tháng** | 0,555% | 17,256% | 82,189% | 0,683% | 12,581% | 86,736% |
| **36 tháng** | 0,959% | 25,650% | 73,391% | 1,007% | 20,872% | 78,120% |
| **60 tháng** | **2,713%** | **45,711%** | 51,576% | **4,269%** | **54,000%** | 41,731% |
| **120 tháng** | **4,065%** | **73,678%** | 22,257% | **4,755%** | **70,266%** | 24,978% |

Sau 10 năm (120 tháng), khoảng **73,7%** khoản vay năm 2015 đã tất toán hoặc tái cấp vốn, trong khi chỉ **4,07%** ghi nhận quá hạn 90+ và **22,26%** vẫn đang trả nợ đều đặn. Đây chính là lý do bắt buộc phải dùng mô hình **biến cố cạnh tranh** thay vì Cox đơn biến cố truyền thống.

---

## Các thông tin giá trị (Key Insights)

### Insight 1: Tác động trái chiều giữa rủi ro Quá hạn 90+ và Tất toán sớm

Kết quả ước lượng hai nhánh **Cause-Specific Cox PH (M0)** trên tập Train 2015 (39.979 khoản, 1.638 ca 90+ và 29.792 ca kết thúc 01/09) chỉ ra rõ từng đòn bẩy tài chính tác động lên hai rủi ro theo các cơ chế hoàn toàn khác nhau:

| Biến (mức tăng chuẩn hóa) | HR nhánh **Quá hạn 90+** | KTC 95% (90+) | $p$-value (90+) | HR nhánh **Tất toán 01/09** | $p$-value (01/09) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **FICO (+50 điểm)** | **0,6325** | `[0,6036; 0,6629]` | $6,80 \times 10^{-82}$ | 1,0039 *(không ý nghĩa)* | 0,5548 |
| **Lãi suất (+1 điểm %)** | **1,8270** | `[1,6219; 2,0580]` | $3,35 \times 10^{-23}$ | **1,4064** | $3,26 \times 10^{-128}$ |
| **DTI (+10 điểm %)** | **1,4195** | `[1,3290; 1,5163]` | $2,16 \times 10^{-25}$ | **0,9798** | 0,0018 |
| **UPB (+100.000 USD)** | **1,1268** | `[1,0813; 1,1742]` | $1,36 \times 10^{-8}$ | **1,1638** | $1,28 \times 10^{-221}$ |
| **CLTV (+10 điểm %)** | **1,1050** | `[1,0752; 1,1356]` | $7,80 \times 10^{-13}$ | **1,0167** | $2,00 \times 10^{-6}$ |
| **Tuổi vào mẫu (+12 tháng)** | **1,1328** | `[1,0152; 1,2640]` | 0,0257 | **1,1302** | $1,07 \times 10^{-34}$ |
| **Thiếu DTI / có DTI** | 1,0488 *(không ý nghĩa)* | `[0,9004; 1,2217]` | 0,5406 | **0,7417** | $1,89 \times 10^{-36}$ |

- **Điểm tín dụng FICO là "lá chắn" mạnh nhất:** Cứ mỗi **+50 điểm FICO**, tốc độ nguy cơ quá hạn 90+ giảm tới **36,75%** ($\text{HR} = 0,6325$), trong khi hầu như không tác động đến quyết định tất toán sớm ($p = 0,555$).
- **Lãi suất hợp đồng là "con dao hai lưỡi":** Tăng **+1 điểm % lãi suất** vừa đẩy mạnh nguy cơ quá hạn thêm **+82,7%** ($\text{HR} = 1,8270$, do áp lực trả nợ cao), vừa thúc đẩy tốc độ tất toán/tái cấp vốn tăng thêm **+40,6%** ($\text{HR} = 1,4064$, do động cơ chuyển sang khoản vay lãi suất thấp hơn). Nếu không mô hình hóa đồng thời hai nhánh, ước lượng xác suất 90+ sẽ sai lệch nghiêm trọng.
- **DTI tạo hiệu ứng kéo ngược chiều:** Tăng **+10 điểm % tỷ lệ nợ trên thu nhập (DTI)** làm tăng **+42,0%** nguy cơ quá hạn ($\text{HR} = 1,4195$) đồng thời làm **chậm lại** khả năng tất toán sớm ($\text{HR} = 0,9798$) — những khách hàng gánh nợ nặng thường khó đủ điều kiện tái cấp vốn để thoát khỏi khoản vay cũ.
- **Dư nợ lớn (UPB) và đòn bẩy tài sản cao (CLTV):** Đều đồng biến với nguy cơ quá hạn (+12,7% trên mỗi 100k USD dư nợ và +10,5% trên mỗi +10 điểm % CLTV).

---

### Insight 2: Hiệu quả phân tầng rủi ro vượt trội tại mốc 60 tháng (Calibration & Lift)

Trên tập **Test 2015 ($N = 9.995$, 2.331.530 cặp so sánh)**, mô hình M0 đạt **C-index động = 0,7414** (`[0,7158; 0,7647]`), vượt mốc Aalen–Johansen hằng ở cả 5 kỳ hạn (BSS tăng dần từ **+0,15%** tại 12 tháng lên **+2,29%** tại 60 tháng và **+3,15%** tại 120 tháng; IPCW PR-AUC tại 60 tháng đạt **0,0762**, gấp **2,89 lần** tỷ lệ nền 2,63%).

<p align="center">
  <img width="85%" src="./figures/calibration_60_test2015_linear.png" alt="Hiệu chuẩn 60 tháng Test 2015">
  <br><i>Hình 3: Biểu đồ hiệu chuẩn 60 tháng theo 5 nhóm rủi ro của M0 trên Test 2015 (mỗi nhóm 1.999 khoản).</i>
</p>

| Nhóm nguy cơ (CIF 60m) | Số khoản vay | Ca 90+ ($\le 60\text{m}$) | Tỷ trọng ca 90+ | Dự báo TB | Quan sát AJ `[KTC 95%]` | **Lift** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Nhóm 1 (Rủi ro thấp nhất)** | 1.999 | 8 | 3,04% | 0,82% | 0,40% `[0,15; 0,70]` | 0,15× |
| **Nhóm 2** | 1.999 | 24 | 9,13% | 1,47% | 1,20% `[0,66; 1,64]` | 0,46× |
| **Nhóm 3** | 1.999 | 30 | 11,41% | 2,16% | 1,50% `[1,04; 2,04]` | 0,57× |
| **Nhóm 4** | 1.999 | 73 | 27,76% | 3,18% | 3,65% `[2,77; 4,77]` | 1,39× |
| **Nhóm 5 (Rủi ro cao nhất)** | 1.999 | **128** | **48,67%** | **6,09%** | **6,41%** `[5,51; 7,43]` | **2,43×** |
| **Toàn tập Test 2015** | **9.995** | **263** | **100%** | **2,74%** | **2,63%** | **1,00×** |

- **20% khoản vay rủi ro nhất (Nhóm 5)** chứa gần **một nửa tổng số ca quá hạn 90+ (48,7%, Lift = 2,43×)**, trong khi 20% an toàn nhất chỉ chiếm **3,0%**.
- Xác suất quá hạn thực tế của Nhóm 5 (**6,41%**) cao gấp **16 lần** so với Nhóm 1 (**0,40%**), và hai nhóm cao nhất (Top 40%) gom trọn **76,4%** toàn bộ biến cố rủi ro.

---

### Insight 3: Kiểm định độc lập ngoài mẫu (OOT 2016) & Cú sốc vĩ mô COVID-19

Khi giữ **bất biến toàn bộ tham số** từ Train 2015 để chấm điểm trên **49.977 khoản vay độc lập của Cohort 2016** (76,78 triệu cặp so sánh), dữ liệu kể một câu chuyện cực kỳ sâu sắc về **sự bền vững của thứ hạng rủi ro** và **độ nhạy với cú sốc vĩ mô**:

<p align="center">
  <img width="88%" src="./figures/cif_90plus_2015_vs_2016.png" alt="So sánh CIF 90+ giữa 2015 và OOT 2016 kèm vùng COVID-19">
  <br><i>Hình 4: So sánh CIF quá hạn 90+ giữa Sample 2015 và OOT Cohort 2016 — cú sốc COVID-19 rơi đúng tháng theo dõi 40–55.</i>
</p>

<p align="center">
  <img width="85%" src="./figures/calibration_60_oot2016_linear.png" alt="Hiệu chuẩn 60 tháng OOT Cohort 2016">
  <br><i>Hình 5: Hiệu chuẩn 60 tháng của M0 trên OOT Cohort 2016 — thứ hạng tăng đơn điệu hoàn hảo nhưng toàn bộ đường cong dịch lên trên do cú sốc vĩ mô.</i>
</p>

- **Thứ hạng rủi ro duy trì bền vững đáng kinh ngạc:** C-index của M0 chỉ giảm nhẹ 0,0112 (từ **0,7414** xuống **0,7302** `[0,7189; 0,7387]`). Đáng chú ý, mô hình mở rộng **M5 (phi tuyến FICO + tương tác sau tháng 36)** phát huy ưu thế rõ rệt trên mẫu lớn khi nâng C-index OOT lên **0,7386 (+0,0085)** và BSS 60m lên **2,10%**.
- **Phân tầng giữ nguyên sức mạnh:** CIF quan sát 60 tháng tăng đơn điệu tuyệt đối qua cả 5 phân vị (`1,05% → 1,78% → 3,40% → 5,33% → 9,80%`), nhóm 5 gấp **9,3 lần** nhóm 1 và vẫn gom **45,85%** tổng số ca 90+ (**Lift = 2,30×**; Top 40% gom **70,8%**).
- **Cảnh báo dịch chuyển mức nền (Calibration Drift):** Cho tới tháng thứ 36, CIF 90+ của hai thế hệ gần như trùng khít (`0,959%` vs `1,007%`). Nhưng ngay khi **đại dịch COVID-19 (2020–2021)** ập vào đúng tháng thứ 40–55 của Cohort 2016, tỷ lệ quá hạn 90+ vọt lên **4,27%** (trong khi mô hình dự báo trung bình **2,53%** do mặt bằng lãi suất 2016 thấp hơn, $\text{PSI} = 0,2504$, và mô hình không biết trước cú sốc dịch bệnh).
  - 👉 **Bài học cốt lõi:** Mô hình Cox với đặc trưng tĩnh lúc khởi tạo rất xuất sắc để **xếp hạng & phân tầng danh mục**, nhưng khi dùng cho dự báo xác suất tuyệt đối (ví dụ tính dự phòng ECL), **bắt buộc phải có cơ chế tái hiệu chuẩn hazard nền định kỳ theo chu kỳ vĩ mô**.

---

### Insight 4: Cái bẫy tái lấy mẫu trong mất cân bằng dữ liệu (Imbalance Trap)

Dù tỷ lệ biến cố 90+ chỉ là **4,10%** ($\text{IR} = 23,41$), quy mô dữ liệu lớn giúp chỉ số **EPV đạt 234,0** (vượt xa ngưỡng 10–20 biến cố/biến). Thí nghiệm benchmark kiểm soát chặt chẽ 10 cấu hình (chỉ biến đổi trong Train 2015) phơi bày một kết quả ngược lại với trực giác thông thường của nhiều người làm ML:

<p align="center">
  <img width="95%" src="./figures/imbalance_calibration_comparison.png" alt="So sánh hiệu chuẩn và PR-AUC các phương pháp xử lý mất cân bằng">
  <br><i>Hình 6: Trái — Hiệu chuẩn 60m trước và sau hiệu chỉnh nền Breslow (Test 2015). Phải — So sánh IPCW PR-AUC 60m trên Test 2015 và OOT 2016.</i>
</p>

| Cấu hình mô hình (Test 2015) | C-index | Dự báo 60m TB *(thực tế 2,63%)* | ECE5 (%) | Brier 60m | **BSS 60m** | PR-AUC 60m | Lift Nhóm 5 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **M0 gốc (Baseline)** | 0,7414 | **2,74%** | 0,43 | 0,025050 | **+2,29%** | 0,0762 | 2,43 |
| Weighted ($w_+ = 5$) — Chưa HC nền | 0,7414 | 10,20% | 7,57 | 0,032299 | **−25,98%** | 0,0761 | 2,45 |
| Weighted ($w_+ = 5$) — Đã HC nền | 0,7414 | 2,75% | 0,49 | 0,025061 | +2,25% | 0,0760 | 2,45 |
| Weighted (cân bằng $w_+ \approx 23,4$) — Chưa HC | 0,7397 | **23,47%** | 20,83 | 0,073699 | **−187,47%** | 0,0740 | 2,51 |
| Weighted (cân bằng) — Đã HC nền | 0,7397 | 2,76% | 0,77 | 0,025141 | +1,94% | 0,0741 | 2,53 |
| Undersample 1:5 — Chưa HC nền | 0,7420 | 9,72% | 7,09 | 0,031389 | **−22,43%** | 0,0763 | 2,43 |
| Undersample 1:5 — Đã HC nền | 0,7420 | 2,75% | 0,49 | 0,025061 | +2,25% | 0,0763 | 2,43 |
| Survival-SMOTE (3×) — Chưa HC nền | 0,7411 | 8,98% | 6,35 | 0,030289 | **−18,14%** | 0,0754 | 2,49 |
| Survival-SMOTE (3×) — Đã HC nền | 0,7411 | 2,75% | 0,44 | 0,025061 | +2,25% | 0,0754 | 2,49 |
| **M5 mở rộng (Phi tuyến + $T > 36$)** | **0,7476** | **2,73%** | **0,21** | **0,024987** | **+2,54%** | **0,0775** | **2,49** |

1. **Tái lấy mẫu / gán trọng số thô phá hủy hoàn toàn xác suất:** Khi không hiệu chỉnh lại hazard nền, xác suất dự báo 60 tháng bị thổi phồng gấp **3,4–8,9 lần** (tới **23,47%** so với thực tế **2,63%**), khiến **BSS tụt thê thảm xuống −18,1% đến −187,5%**.
2. **Làm méo hệ số diễn giải tài chính:** Trọng số càng lớn càng kéo các Hazard Ratio tiến về 1 (FICO bị làm mờ từ `0,6325` lên `0,7283`; lãi suất từ `1,8270` xuống `1,5773`), khiến cả C-index lẫn PR-AUC đều đi xuống.
3. **Hiệu chỉnh nền Breslow khôi phục được xác suất nhưng không đánh bại M0:** Sau khi ước lượng lại hazard nền trên Train 2015 gốc, các kỹ thuật này chỉ quay về ngang ngửa M0 — khẳng định rằng **tái lấy mẫu là không cần thiết và có hại khi EPV đã đủ lớn**.

---

### Insight 5: Tối ưu ngưỡng quyết định nhạy chi phí (Cost-Sensitive Thresholding)

Thay vì làm biến dạng dữ liệu huấn luyện, giải pháp chuẩn mực nhất là **giữ nguyên xác suất hiệu chuẩn của M0** và thiết kế **ngưỡng cảnh báo $\tau$ theo hàm chi phí bỏ sót ($c_{\text{FN}} : c_{\text{FP}}$) hoặc ngân sách giám sát của ngân hàng**:

<p align="center">
  <img width="88%" src="./figures/pr_curve_and_threshold_60m.png" alt="Đường cong IPCW Precision-Recall và các ngưỡng quyết định tại 60 tháng">
  <br><i>Hình 7: Đường cong IPCW Precision–Recall tại 60 tháng của M0 và vị trí các quy tắc ngưỡng quyết định chính.</i>
</p>

| Quy tắc ngưỡng (học trên Train 2015) | Ngưỡng $\tau$ | Test 2015: Alert | Test 2015: **Recall** | Test 2015: **Precision** | Test 2015: **Cost 20:1** | OOT 2016: Alert | OOT 2016: **Recall** | OOT 2016: **Precision** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Mặc định 0,50 | 50,00% | 0,0% | **0,0%** | 0,0% | 0,5265 | 0,0% | **0,0%** | 0,0% |
| Bayes 10:1 ($1/11$) | 9,09% | 1,7% | 8,4% | 12,6% | 0,4977 | 1,3% | 4,6% | 15,1% |
| Tối ưu F1 (Train) | 6,00% | 7,3% | 27,8% | 10,1% | 0,4457 | 5,8% | 17,1% | 12,6% |
| Top-10% (Train) | 5,39% | 9,7% | 34,2% | 9,2% | 0,4347 | 7,9% | 22,8% | 12,3% |
| **Bayes 20:1 ($1/21$)** | **4,76%** | **13,1%** | **40,7%** | **8,2%** | **0,4327** *(Tối ưu)* | **11,2%** | **30,9%** | **11,7%** |
| **Top-20% (Train)** | **3,93%** | **20,0%** | **48,7%** | **6,4%** | 0,4576 | **17,2%** | **41,2%** | **10,2%** |
| **Tối ưu F2 (Train)** | **3,85%** | **21,0%** | **50,2%** | **6,3%** | 0,4585 | **18,0%** | **42,6%** | **10,1%** |
| Bayes 30:1 ($1/31$) | 3,23% | 28,5% | 65,0% | 6,0% | 0,4523 | 25,3% | 53,1% | 9,0% |

- Ngưỡng phân loại mặc định $\tau = 0,50$ hoàn toàn **tê liệt** (Recall = 0%, bỏ lọt 100% khoản vay rủi ro).
- **Ngưỡng Bayes 20:1 ($\tau = 4,76\%$)** đạt tổng chi phí chuẩn hóa thấp nhất trên Test 2015 (**0,4327**), giúp phát hiện **40,7%** tổng số ca 90+ trong khi chỉ cần nguồn lực theo dõi **13,1%** danh mục (độ chính xác cảnh báo 8,2%, gấp **3,1 lần** tỷ lệ nền).
- Nếu bộ phận quản trị rủi ro có năng lực giám sát khoảng **1/5 danh mục**, chọn **Top-20% hoặc tối ưu F2 ($\tau \approx 3,85\%\text{–}3,93\%$)** sẽ phủ được **48,7%–50,2%** ca quá hạn trên Test 2015 và **41,2%–42,6%** trên OOT 2016 (Precision 10,1%–10,2%).

---

## Đề xuất chính sách quản trị rủi ro tín dụng

Dựa trực tiếp trên các kết quả định lượng ở trên, dự án đề xuất 3 nhóm giải pháp hành động cụ thể cho tổ chức tín dụng:

### 1. Thiết lập hệ thống cảnh báo sớm phân tầng (Tiered Early Warning System)
- **Tầng Đỏ (Top 10% – 13% danh mục, $\hat{F}_1(60) \ge 4,76\%$ theo ngưỡng Bayes 20:1):** Áp dụng giám sát chủ động hàng tháng, ưu tiên gọi nhắc thanh toán sớm khi phát sinh dấu hiệu trễ hạn ngắn (30 ngày) và rà soát phương án cơ cấu nợ kịp thời. Nhóm này chỉ chiếm ~13% danh mục nhưng xử lý được hơn **40% rủi ro 90+**.
- **Tầng Vàng (Top 13% – 20%, $\hat{F}_1(60) \in [3,93\%, 4,76\%)$):** Đưa vào danh sách theo dõi định kỳ hàng quý, kết hợp ưu đãi thanh toán tự động (auto-debit) để phủ gần **50% tổng số ca quá hạn**.
- **Tầng Xanh (Nhóm 1 & 2 — 40% an toàn nhất, tỷ lệ 90+ chỉ 0,40%–1,20%):** Giảm tối đa chi phí giám sát thủ công, chuyển sang chăm sóc giữ chân khách hàng (retention) nhằm hạn chế rủi ro **tất toán sớm / chuyển sang ngân hàng khác** ở nhóm dư nợ lớn (UPB cao) và lãi suất cao.

### 2. Tối ưu chính sách thẩm định & định giá tín dụng
- **Siết chặt cụm rủi ro kép "FICO thấp + DTI cao + Lãi suất cao":** Vì mỗi +1% lãi suất tăng 82,7% hazard 90+ và mỗi +10 điểm % DTI tăng 42,0% hazard 90+ đồng thời khóa khả năng tái cấp vốn của khách hàng, ngân hàng không nên bù đắp rủi ro của nhóm FICO thấp bằng cách đơn thuần tăng mạnh lãi suất cho vay (dễ tạo vòng xoáy vỡ nợ), mà cần kiểm soát chặt trần DTI/CLTV hoặc yêu cầu bảo hiểm thế chấp (`mi_pct`).
- **Quản trị song song rủi ro tất toán sớm (Prepayment Risk):** Với những khoản vay có lãi suất ban đầu cao và UPB lớn ($\text{HR}_{01/09} = 1,4064$ và $1,1638$), bộ phận ALCO/Sản phẩm cần chủ động thiết kế gói điều chỉnh lãi suất giữ chân (repricing) khi mặt bằng lãi suất thị trường hạ nhiệt để tránh thất thoát tài sản sinh lời tốt.

### 3. Quy chuẩn vận hành & Nâng cấp mô hình định kỳ
- **Không dùng tái lấy mẫu thô trong sản xuất:** Giữ nguyên dữ liệu phân phối thật để bảo toàn xác suất hiệu chuẩn, tuyệt đối không triển khai Weighted Cox hay SMOTE chưa hiệu chỉnh nền vào hệ thống chấm điểm xác suất (PD/CIF).
- **Giám sát PSI hàng quý & Tái hiệu chuẩn hazard nền động:** Khi phát hiện đặc trưng dịch chuyển mạnh (như lãi suất có $\text{PSI} = 0,2504$) hoặc có cú sốc kinh tế vĩ mô, kích hoạt quy trình **cập nhật lại hazard nền Breslow** theo cửa sổ trượt gần nhất và dùng ngưỡng theo **phân vị xếp hạng nội kỳ (Top-20%)** thay vì ngưỡng xác suất cứng từ năm cũ.
- **Lộ trình nâng cấp mô hình:** Triển khai phiên bản **M5 (phi tuyến FICO + tương tác sau tháng 36)** đã chứng minh tăng C-index OOT thêm +0,0085, đồng thời tích hợp thêm biến phụ thuộc thời gian (chênh lệch lãi suất thị trường hiện hành, trạng thái quá hạn 30–59 ngày kỳ trước, tỷ lệ thất nghiệp) và kết nối với LGD/EAD để tiến tới hệ thống ước lượng tổn thất tín dụng kỳ vọng (ECL) hoàn chỉnh.
