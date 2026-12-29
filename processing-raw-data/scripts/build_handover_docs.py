from pathlib import Path
import csv, json, hashlib, shutil
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT=Path('/workspace/scratch/401eaae9fcaa/handover_cox')
S=json.loads((ROOT/'data/processing_summary.json').read_text())
fields=S['output']['fields']

desc={
'classic_fico':('Số nguyên','Điểm tín dụng FICO ban đầu','Biến đầu vào cơ sở'),
'first_payment_ym':('YYYYMM','Tháng đến hạn thanh toán đầu tiên','Tính tuổi lúc bắt đầu quan sát'),
'first_time_homebuyer':('Mã chuỗi','Cờ người mua nhà lần đầu; giữ mã gốc','Chưa mã hóa cho mô hình'),
'maturity_ym':('YYYYMM','Tháng đáo hạn hợp đồng ban đầu','Thông tin hợp đồng'),
'msa':('Mã chuỗi','Mã vùng đô thị; giữ ô trống','Không dùng trong mô hình cơ sở'),
'mi_pct':('Số hoặc mã gốc','Tỷ lệ bảo hiểm thế chấp; giữ mã gốc','Chưa chuẩn hóa mã thiếu cho mô hình'),
'num_units':('Số hoặc mã gốc','Số đơn vị tài sản nhà ở','Chưa mã hóa cho mô hình'),
'occupancy':('Mã chuỗi','Tình trạng sử dụng nhà ở','Chưa mã hóa cho mô hình'),
'cltv':('Số nguyên hoặc trống','CLTV đã làm sạch; hợp lệ từ 6 đến 200','Biến đầu vào cơ sở; điền thiếu trên train'),
'dti':('Số nguyên hoặc trống','DTI; mã 999 đã chuyển thành trống','Biến đầu vào cơ sở; điền thiếu trên train'),
'orig_upb':('Số USD','Dư nợ gốc ban đầu','Biến đầu vào cơ sở'),
'oltv':('Số nguyên hoặc trống','OLTV đã làm sạch; hợp lệ từ 6 đến 105','Giữ đối chiếu; mô hình cơ sở dùng CLTV'),
'orig_rate':('Số phần trăm','Lãi suất ban đầu; ví dụ 4 là 4 phần trăm','Biến đầu vào cơ sở'),
'channel':('Mã chuỗi','Kênh cấp khoản vay','Chưa mã hóa cho mô hình'),
'property_state':('Mã chuỗi','Tiểu bang của tài sản','Không dùng trong mô hình cơ sở'),
'property_type':('Mã chuỗi','Loại tài sản','Chưa mã hóa cho mô hình'),
'postal3':('Mã chuỗi','Mã bưu chính rút gọn được công bố trong nguồn','Giữ dạng chuỗi để bảo toàn mã'),
'loan_id':('Chuỗi','Mã khoản vay duy nhất','Khóa ghép; không dùng làm đặc trưng'),
'loan_purpose':('Mã chuỗi','Mục đích vay','Chưa mã hóa cho mô hình'),
'orig_term':('Số tháng','Thời hạn hợp đồng gốc','Không tự ý trừ trực tiếp vào cột này'),
'num_borrowers':('Số hoặc mã gốc','Số người vay','Chưa mã hóa cho mô hình'),
'seller_name':('Chuỗi','Tên đơn vị bán khoản vay theo nguồn','Không dùng trong mô hình cơ sở'),
'super_conforming':('Mã chuỗi','Cờ super conforming theo nguồn','Chưa mã hóa cho mô hình'),
'pre_harp_seq':('Chuỗi hoặc trống','Mã liên kết khoản vay trước HARP nếu có','Không dùng trong mô hình cơ sở'),
'special_eligibility':('Mã hoặc trống','Mã chương trình đặc biệt theo nguồn','Chưa mã hóa cho mô hình'),
'harp':('Mã chuỗi','Cờ HARP theo nguồn; chưa suy diễn lại theo OLTV','Không dùng trong mô hình cơ sở'),
'cltv_original':('Chuỗi số','CLTV nguyên bản gồm cả mã 999 và ngoại lệ','Chỉ đối chiếu; không dùng thay CLTV đã sạch'),
'oltv_original':('Chuỗi số','OLTV nguyên bản gồm cả mã 999 và ngoại lệ','Chỉ đối chiếu'),
'dti_missing':('0 hoặc 1','Bằng 1 khi DTI gốc là 999','Biến đầu vào cơ sở'),
'cltv_outside_range':('0 hoặc 1','Bằng 1 khi CLTV ngoài 6–200; mã 999 không tính là ngoại lệ','Cờ kiểm tra dữ liệu'),
'oltv_outside_range':('0 hoặc 1','Bằng 1 khi OLTV ngoài 6–105; mã 999 không tính là ngoại lệ','Cờ kiểm tra dữ liệu'),
'first_period':('YYYYMM','Tháng báo cáo đầu tiên của khoản vay','Mốc thời gian 0'),
'first_dq_status':('Mã chuỗi','Trạng thái quá hạn tại bản ghi đầu','Thông tin kiểm tra lúc vào mẫu'),
'entry_age_months':('Số tháng','Chênh tháng first_period và first_payment_ym cộng 1','Biến đầu vào cơ sở; không phải entry_col của Cox nhập trễ'),
'remaining_original_term_months':('Số tháng','orig_term trừ entry_age_months','Thời hạn còn lại theo hợp đồng gốc; không cập nhật sửa đổi'),
'event_period':('YYYYMM hoặc trống','Tháng đầu có trạng thái quá hạn số từ 03 đến 98','Thông tin kết quả; cấm đưa vào X'),
'terminal_period':('YYYYMM hoặc trống','Tháng báo cáo có mã kết thúc; có thể sau biến cố chính','Thông tin lịch sử kết thúc; cấm đưa vào X'),
'terminal_code':('Mã chuỗi hoặc trống','Mã kết thúc; giữ số 0 đầu mã 01 và 09','Thông tin kết quả; cấm đưa vào X'),
'terminal_effective_ym':('YYYYMM hoặc trống','Tháng hiệu lực kết thúc theo nguồn','Chỉ đối chiếu và phân tích độ nhạy; cấm đưa vào X'),
'same_month_event_terminal':('0 hoặc 1','Bằng 1 nếu biến cố đầu và kết thúc cùng tháng','Cờ kết quả và độ nhạy; cấm đưa vào X'),
'exit_period':('YYYYMM','Tháng dừng phân tích tại biến cố hoặc kết thúc hoặc cuối quan sát','Thông tin kết quả; cấm đưa vào X'),
'duration_months':('Số tháng dương','Chênh tháng exit_period và first_period; không cộng 1','Nhãn thời gian; cấm đưa vào X'),
'event':('0 hoặc 1','1 là đã ghi nhận biến cố 90+ theo quy tắc; 0 là chưa ghi nhận trước dừng','Nhãn biến cố; cấm đưa vào X'),
'exit_reason':('Chuỗi','Lý do dừng gồm delinquency_90, terminal_XX, end_of_observation','Tạo trạng thái kết cục; cấm đưa vào X'),
}
assert set(desc)==set(fields)
dictionary=['# Từ điển dữ liệu sau tiền xử lý','',
'Bảng chính `cox_analysis_2015.txt` có 49.974 dòng và 44 cột. Dấu phân cách là `|`, mã hóa UTF-8, có tiêu đề. Ô trống là giá trị chưa có hoặc không áp dụng tùy cột. Các mã phân loại ngoài DTI, CLTV và OLTV được giữ theo dữ liệu gốc; chưa được chuyển thành toàn bộ đặc trưng số cho mô hình.','',
'| STT | Cột | Kiểu đọc đề xuất | Ý nghĩa | Sử dụng |','|---:|---|---|---|---|']
for i,k in enumerate(fields,1):
 t,d,u=desc[k];dictionary.append(f'| {i} | `{k}` | {t} | {d} | {u} |')
dictionary+=['','Các trường kết thúc có thể phản ánh lịch sử sau biến cố 90+. Ví dụ một khoản gặp 90+ rồi sau này tất toán vẫn có event = 1 và exit_reason = delinquency_90. Không dùng terminal_code hoặc terminal_period để ghi đè kết cục đầu tiên.','',
'Để suy ra trạng thái competing risks của mô hình đang dùng: nếu event = 1 thì status = 1; nếu event = 0 và exit_reason là terminal_01 hoặc terminal_09 thì status = 2; còn lại status = 0. Đây là quy ước phân tích hiện tại. Cột status không được thêm vào bảng 44 cột.']
(ROOT/'docs/Tu_dien_du_lieu.md').write_text('\n'.join(dictionary),encoding='utf-8')

readme='''# Bàn giao xử lý dữ liệu Cox năm 2015

Gói này gồm tài liệu quy trình, dữ liệu cấp khoản vay đã xử lý, một script tiền xử lý độc lập và bằng chứng kiểm tra. Ngày bàn giao 13/11/2026. Dữ liệu chính có **49.974 khoản vay, 44 cột**, trong đó **2.048 khoản có biến cố 90+**.

## Đọc theo thứ tự

1. `docs/Ban_giao_xu_ly_du_lieu_Cox.docx` — quy tắc, các bước đã làm, số liệu và giới hạn.
2. `docs/Tu_dien_du_lieu.md` — định nghĩa đầy đủ 44 cột và cột không được dùng làm đặc trưng.
3. `data/cox_analysis_2015.txt` — bảng kết quả chính.
4. `code/preprocess_cox_handover.py` — toàn bộ bước tiền xử lý từ hai nguồn gốc.
5. `data/processing_summary.json`, `data/excluded_loans.txt`, `data/data_manifest.json` và `audit/reproduction_check.json` — kiểm tra và đối chiếu.

`data/origination_2015_prepared.txt` là bảng trung gian 49.974 dòng, 31 cột. Hai bảng dữ liệu đều có header, phân cách bằng ký tự `|`, mã hóa UTF-8. Đây là dữ liệu cấp khoản vay; lịch sử tháng không được xuất thành bảng dài trong gói này.

## Chạy lại từ dữ liệu gốc

Python 3.9 trở lên, chỉ dùng thư viện chuẩn, không cần cài pandas hoặc lifelines. Đã kiểm tra trên phiên bản Python ghi trong `data/processing_summary.json`.

Hai tệp gốc không nằm trong gói. Để tái chạy, đặt đúng hai tệp này vào `input/`:

- `sample_orig_2015.txt`: 50.000 dòng, 31 trường, không có header.
- `sample_perf_2015.txt`: 3.467.166 dòng, 35 trường, không có header; thứ tự thời gian tăng trong từng khoản vay.

Trên Windows, chạy `run_preprocessing.bat`. Trên macOS/Linux, chạy `sh run_preprocessing.sh` từ thư mục gói.

Hoặc chạy một lệnh từ thư mục gói:

```bash
python code/preprocess_cox_handover.py --orig input/sample_orig_2015.txt --perf input/sample_perf_2015.txt --out output
```

Trên hệ thống dùng tên `python3`, thay `python` bằng `python3`. Kết quả tái chạy được ghi vào `output/`, tách khỏi bản bàn giao ở `data/`. Nếu thư mục đầu ra đã tồn tại, các tệp cùng tên sẽ được ghi lại. Có thể chọn đường dẫn khác bằng `--out`.

Script tạo 5 tệp: `origination_2015_prepared.txt`, `cox_analysis_2015.txt`, `excluded_loans.txt`, `processing_summary.json` và `data_manifest.json`.

Các con số kiểm tra mong đợi: loại 24 khoản dư nợ bằng 0 ở bản ghi đầu và 2 khoản thiếu tháng, tổng 26; còn 49.974 khoản; 2.048 biến cố; 30 trường hợp biến cố và kết thúc cùng tháng; 6.173 khoản quan sát muộn; DTI thiếu 4.019; CLTV thiếu 8; OLTV thiếu 363. Manifest lưu SHA256 của đầu vào và đầu ra. Hai bảng tái chạy phải có SHA256 trùng bản bàn giao nếu dùng đúng hai nguồn gốc.

## Đọc dữ liệu

Không cần pandas để chạy tiền xử lý. Nếu môi trường phân tích đã có pandas:

```python
import pandas as pd
df = pd.read_csv(
    "data/cox_analysis_2015.txt", sep="|",
    dtype={"loan_id": "string", "terminal_code": "string",
           "first_dq_status": "string", "postal3": "string", "msa": "string"}
)
```

Không đọc bằng dấu phẩy. Khi dùng Excel, nhập từ Text/CSV, chọn UTF-8 và dấu phân cách `|`, đặt mã khoản vay, mã kết thúc và mã địa lý là Text để tránh mất số 0 đầu.

## Phạm vi bàn giao

- Dữ liệu đã có thời gian và nhãn biến cố. Các ô thiếu chưa được điền trung vị toàn mẫu.
- Chưa one-hot, chuẩn hóa, tạo spline hoặc thêm tương tác thời gian trong các bảng này.
- Việc chia train/test và học tham số điền thiếu thuộc giai đoạn mô hình, không thay đổi bảng bàn giao này.
- Không dùng các cột mô tả kết quả hoặc lịch sử kết thúc làm đầu vào dự báo.
- Mốc thời gian là tháng đầu quan sát; biến cố là lần đầu ghi nhận 90+ trong lịch sử có sẵn. Không khẳng định chưa từng có 90+ trước khi quan sát.
- Các vấn đề ở trường lịch sử chưa dùng, như lãi suất theo tháng, tổn thất hoặc cramdown, không được tuyên bố là đã sửa trong gói này.
'''
(ROOT/'README.md').write_text(readme,encoding='utf-8')
(ROOT/'input').mkdir(exist_ok=True)
(ROOT/'input/README.txt').write_text('Đặt sample_orig_2015.txt và sample_perf_2015.txt bản gốc tại đây để chạy lại.\nHai tệp gốc không kèm trong gói bàn giao.\n',encoding='utf-8')
(ROOT/'run_preprocessing.bat').write_text('@echo off\ncd /d "%~dp0"\npython code\\preprocess_cox_handover.py --orig input\\sample_orig_2015.txt --perf input\\sample_perf_2015.txt --out output\nif errorlevel 1 exit /b 1\necho Completed. Outputs are in the output folder.\n',encoding='ascii')
(ROOT/'run_preprocessing.sh').write_text('#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\npython3 code/preprocess_cox_handover.py --orig input/sample_orig_2015.txt --perf input/sample_perf_2015.txt --out output\n',encoding='ascii')

doc=Document()
sec=doc.sections[0]
sec.page_width=Cm(21);sec.page_height=Cm(29.7)
sec.left_margin=Cm(3.5);sec.right_margin=Cm(2);sec.top_margin=Cm(2.5);sec.bottom_margin=Cm(2.5)
for name in ['Normal','Title','Subtitle','Heading 1','Heading 2']:
 st=doc.styles[name];st.font.name='Times New Roman';st.font.color.rgb=RGBColor(0,0,0)
 st.element.rPr.rFonts.set(qn('w:eastAsia'),'Times New Roman')
normal=doc.styles['Normal'];normal.font.size=Pt(13)
normal.paragraph_format.line_spacing=1.5;normal.paragraph_format.space_after=Pt(6)
normal.paragraph_format.first_line_indent=Cm(1)
for name,size in [('Title',16),('Heading 1',14),('Heading 2',13)]:
 st=doc.styles[name];st.font.size=Pt(size);st.font.bold=True
 st.paragraph_format.first_line_indent=Cm(0);st.paragraph_format.space_before=Pt(8);st.paragraph_format.space_after=Pt(8)
 st.paragraph_format.keep_with_next=True
doc.core_properties.title='Bàn giao xử lý dữ liệu mô hình Cox'
doc.core_properties.subject='Quy trình tiền xử lý mẫu Freddie Mac 2015 và hướng dẫn tái lập'
doc.core_properties.author=''
footer=sec.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
footer.paragraph_format.first_line_indent=Cm(0)
run=footer.add_run();fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');run._r.addnext(fld)

def p(text,bold=False):
 after_table=doc._element.body[-2].tag==qn('w:tbl') if len(doc._element.body)>1 else False
 para=doc.add_paragraph();para.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
 if after_table:para.paragraph_format.space_before=Pt(6)
 para.add_run(text).bold=bold
 return para
next_page=False
def h(text):
 global next_page
 heading=doc.add_heading(text,level=1)
 if next_page:heading.paragraph_format.page_break_before=True
 next_page=False
def code(text):
 para=doc.add_paragraph();para.paragraph_format.first_line_indent=Cm(0)
 para.paragraph_format.line_spacing=1.1
 r=para.add_run(text);r.font.name='Consolas';r.font.size=Pt(10)
def table(headers,rows,widths):
 t=doc.add_table(rows=1, cols=len(headers));t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
 for c,w in zip(t.columns,widths):c.width=Cm(w)
 for i,x in enumerate(headers):t.rows[0].cells[i].text=str(x)
 for row in rows:
  cells=t.add_row().cells
  for i,x in enumerate(row):cells[i].text=str(x)
 borders=OxmlElement('w:tblBorders')
 for edge in ['top','left','bottom','right','insideH','insideV']:
  e=OxmlElement('w:'+edge);e.set(qn('w:val'),'single');e.set(qn('w:sz'),'4');e.set(qn('w:color'),'D9D9D9');borders.append(e)
 t._tbl.tblPr.append(borders)
 repeat=OxmlElement('w:tblHeader');t.rows[0]._tr.get_or_add_trPr().append(repeat)
 for ri,row in enumerate(t.rows):
  for ci,cell in enumerate(row.cells):
   cell.width=Cm(widths[ci]);cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
   if ri==0:
    sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'E7E6E6');cell._tc.get_or_add_tcPr().append(sh)
   margins=OxmlElement('w:tcMar')
   for edge in ['top','bottom','left','right']:
    e=OxmlElement('w:'+edge);e.set(qn('w:w'),'90');e.set(qn('w:type'),'dxa');margins.append(e)
   cell._tc.get_or_add_tcPr().append(margins)
   for para in cell.paragraphs:
    para.paragraph_format.first_line_indent=Cm(0);para.paragraph_format.line_spacing=1.05
    para.paragraph_format.space_after=Pt(3);para.paragraph_format.space_before=Pt(3)
    para.alignment=WD_ALIGN_PARAGRAPH.LEFT if ci==0 else WD_ALIGN_PARAGRAPH.CENTER
    for r in para.runs:r.font.name='Times New Roman';r.font.size=Pt(11.5);r.bold=ri==0
 return t
def page():
 global next_page
 next_page=True

title=doc.add_paragraph('BÀN GIAO XỬ LÝ DỮ LIỆU MÔ HÌNH COX',style='Title');title.alignment=WD_ALIGN_PARAGRAPH.CENTER
q=doc.add_paragraph('Mẫu Freddie Mac 2015\nNgày bàn giao 13 tháng 11 năm 2026');q.alignment=WD_ALIGN_PARAGRAPH.CENTER;q.paragraph_format.first_line_indent=Cm(0)
h('1 Phạm vi và kết quả bàn giao')
p('Tài liệu mô tả các bước đã xử lý để chuyển dữ liệu khởi tạo khoản vay và lịch sử theo tháng thành bảng phân tích thời gian đến biến cố. Người nhận có thể sử dụng ngay dữ liệu đã xử lý hoặc chạy lại từ hai tệp gốc bằng code Python đi kèm.')
p('Đầu ra chính có 49.974 khoản vay, mỗi khoản một dòng, gồm 44 cột. Code bàn giao đã chạy trên dữ liệu gốc và tái tạo hai bảng dữ liệu khớp hoàn toàn với bản đang sử dụng trong dự án.',True)
table(['Chỉ tiêu','Kết quả'],[
('Khoản vay đầu vào','50.000'),('Bản ghi lịch sử theo tháng','3.467.166'),('Khoản bị loại','26'),('Khoản vay sau xử lý','49.974'),('Khoản ghi nhận biến cố 90+','2.048'),('Khoảng theo dõi của bảng cuối','1 đến 134 tháng')],[10,5.5])
p('Phạm vi này kết thúc ở bảng dữ liệu phân tích. Điền thiếu theo train, mã hóa đặc trưng, chuẩn hóa, spline và huấn luyện Cox thuộc giai đoạn mô hình. Các mốc dự báo nghiệp vụ chưa được chốt.')

page();h('2 Dữ liệu đầu vào và lựa chọn khoản vay')
p('Hai nguồn đều là tệp văn bản UTF-8, phân cách bằng dấu | và không có dòng tiêu đề. sample_orig_2015.txt có 50.000 dòng × 31 trường; sample_perf_2015.txt có 3.467.166 dòng × 35 trường, từ tháng 01/2015 đến tháng 03/2026.')
p('Bước 1 — Kiểm tra cấu trúc. Kiểm tra số trường mỗi dòng, mã khoản vay trùng ở origination, khoản không khớp giữa hai nguồn, định dạng tháng, thứ tự lịch sử, bản ghi trùng tháng và bản ghi sau kết thúc. Nếu gặp lỗi cấu trúc, code dừng để xử lý thay vì tự sửa dữ liệu nguồn.')
p('Bước 2 — Loại các khoản không đáp ứng điều kiện theo dõi. Loại toàn bộ 24 khoản có dư nợ bằng 0 ngay bản ghi đầu và 2 khoản có khoảng trống tháng trong lịch sử. Hai nhóm không trùng nhau; số khoản giữ lại bằng 50.000 − 26 = 49.974.')
table(['Lý do loại','Số khoản'],[('Dư nợ bằng 0 tại bản ghi đầu','24'),('Thiếu tháng trong lịch sử','2'),('Tổng loại','26')],[12,3.5])
p('Danh sách mã khoản và lý do nằm trong data/excluded_loans.txt. Một trong hai khoản thiếu tháng có biến cố 90+, nên số khoản từng ghi nhận 90+ giảm từ 2.049 ở dữ liệu gốc xuống 2.048 ở bảng cuối.')
p('Bước 3 — Giữ các khoản quan sát muộn theo phương án đã thống nhất. Có 6.177 khoản ở dữ liệu gốc và 6.173 khoản sau loại mẫu. Tháng bắt đầu quan sát của từng khoản được lấy làm mốc thời gian 0. Lịch sử trước đó không được nội suy hoặc giả định là chưa từng quá hạn.')

page();h('3 Làm sạch thông tin cấp khoản vay')
p('Bước 4 — Xử lý DTI, CLTV và OLTV. Mã 999 ở ba trường này chuyển thành ô trống. CLTV ngoài 6–200 và OLTV ngoài 6–105 chuyển thành ô trống, đồng thời giữ giá trị gốc và tạo cờ ngoại lệ. Không loại thêm khoản vay vì các trường này thiếu.')
table(['Trường','Ngoài khoảng','Thiếu sau xử lý'],[('DTI','Không áp dụng','4.019'),('CLTV','7','8'),('OLTV','362','363')],[6.5,4.5,4.5])
p('CLTV và OLTV mỗi trường có thêm một mã thiếu gốc 999. Hai cột cltv_original và oltv_original lưu giá trị ban đầu. Các cột cltv_outside_range và oltv_outside_range chỉ đánh dấu giá trị ngoài khoảng; mã 999 không tính vào số ngoại lệ. Cờ dti_missing bằng 1 khi DTI gốc là 999.')
p('Bước 5 — Loại năm cột không có thông tin phân biệt trong mẫu. Code kiểm tra lại tính hằng trước khi loại; nếu dữ liệu đầu vào thay đổi và cột không còn hằng, code sẽ dừng.')
table(['Cột loại','Giá trị trong mẫu'],[('prepay_penalty','N'),('amort_type','FRM'),('io_flag','N'),('valuation_method','7'),('vantage4','9999')],[10.5,5])
p('Các cột khác giữ mã phân loại và ô trống của nguồn, chưa mã hóa cho mô hình. Bảng origination đã chuẩn bị có 31 cột, gồm 26 cột giữ lại và 5 cột phục vụ kiểm tra.')

page();h('4 Xây dựng thời gian và biến cố')
p('Bước 6 — Tính thời gian từ tháng báo cáo. Chuyển YYYYMM thành chỉ số tháng bằng năm × 12 + tháng − 1. Tháng đầu quan sát là first_period. Không lấy trực tiếp loan_age của bản ghi kết thúc để tính thời gian.')
p('entry_age_months bằng chênh lệch tháng giữa first_period và first_payment_ym, cộng 1. Theo quy ước này, kỳ ngay trước kỳ thanh toán đầu tiên có tuổi bằng 0. Đây là tuổi lúc bắt đầu quan sát, không phải số tháng đã theo dõi.')
p('remaining_original_term_months bằng orig_term trừ entry_age_months. Giữ nguyên orig_term và lưu thời hạn còn lại ở cột riêng. Đại lượng này dựa trên hợp đồng gốc, chưa cập nhật các sửa đổi hợp đồng về sau.')
p('Bước 7 — Xác định biến cố chính. Lấy tháng đầu tiên có trạng thái quá hạn dạng số từ 03 đến 98. Mã RA không tự chuyển thành 90+. Mã 99 không xuất hiện trong mẫu đã kiểm tra. Biến cố là lần đầu được ghi nhận trong lịch sử có sẵn, không phải khẳng định lần đầu trong toàn bộ đời khoản vay.')
p('Bước 8 — Chọn tháng dừng. Nếu biến cố 90+ xuất hiện trước hoặc cùng tháng kết thúc, event = 1 và exit_period là tháng biến cố. Nếu chưa có biến cố trước kết thúc, event = 0 và dừng ở tháng báo cáo kết thúc. Nếu chưa có cả hai, dừng ở tháng cuối quan sát.')
p('Có 30 khoản biến cố và kết thúc cùng tháng. Theo quy tắc đã thống nhất, ưu tiên 90+, đồng thời đặt same_month_event_terminal = 1. Dữ liệu tháng không cho biết thứ tự thực tế trong tháng.')
p('duration_months bằng chênh lệch tháng giữa exit_period và first_period, không cộng 1. Ví dụ tháng đầu 201501, tháng dừng 201504 thì duration_months = 3. Tháng hiệu lực kết thúc được giữ ở terminal_effective_ym để đối chiếu, không thay thế tháng báo cáo trong nhánh chính.')

page();h('5 Dữ liệu cuối cùng và cách sử dụng')
table(['Lý do dừng phân tích','Số khoản','event'],[
('Quá hạn từ 90 ngày','2.048','1'),('Kết thúc mã 01 trước biến cố','37.236','0'),('Kết thúc mã 96 trước biến cố','29','0'),('Kết thúc mã 16 trước biến cố','4','0'),('Kết thúc mã 09 trước biến cố','1','0'),('Hết quan sát và chưa có hai kết cục','10.656','0'),('Tổng cộng','49.974','')],[10,3,2.5])
p('event = 0 nghĩa là chưa ghi nhận biến cố chính trước lúc dừng phân tích. Trong đó có cả các khoản kết thúc trước 90+ và các khoản còn được theo dõi đến hết mẫu; không được diễn giải tất cả là khoản vay đã trả hết nợ.')
p('Bảng chính data/cox_analysis_2015.txt có 44 cột. Bảng trung gian data/origination_2015_prepared.txt có 31 cột. Cả hai đều có tiêu đề, phân cách bằng dấu |. Định nghĩa đầy đủ từng cột nằm trong docs/Tu_dien_du_lieu.md.')
p('Cảnh báo rò rỉ thông tin. Các cột event_period, terminal_period, terminal_code, terminal_effective_ym, same_month_event_terminal, exit_period, duration_months, event và exit_reason chứa thông tin kết quả. Không đưa các cột này vào ma trận đặc trưng dự báo.',True)
p('Mã kết thúc được giữ từ lịch sử đầy đủ và có thể xuất hiện sau biến cố 90+. Khi cần trạng thái competing risks, ưu tiên event = 1; với event = 0, terminal_01 hoặc terminal_09 là biến cố cạnh tranh, các lý do còn lại là kiểm duyệt theo quy ước mô hình hiện tại.')
p('Bảy đặc trưng của mô hình cơ sở được lấy từ FICO, lãi suất gốc, dư nợ gốc, CLTV, DTI, tuổi lúc vào mẫu và cờ thiếu DTI. Trung vị điền thiếu phải học sau khi chia train/test; bảng bàn giao chưa điền trung vị.')

page();h('6 Hướng dẫn chạy lại')
p('Giải nén gói và giữ cấu trúc thư mục. Dùng Python 3.9 trở lên; script tiền xử lý chỉ sử dụng thư viện chuẩn, không cần cài thêm pandas, NumPy hoặc lifelines.')
p('Đặt sample_orig_2015.txt và sample_perf_2015.txt bản gốc vào thư mục input. Hai nguồn gốc không nằm trong gói bàn giao. Dữ liệu đã xử lý trong data có thể dùng ngay mà không cần chạy lại.')
p('Trên Windows, chạy run_preprocessing.bat. Trên macOS hoặc Linux, mở terminal tại thư mục gói và chạy lệnh dưới đây.')
code('sh run_preprocessing.sh')
p('Có thể chạy script trực tiếp và chỉ định đường dẫn bằng các tham số --orig, --perf và --out. Lệnh đầy đủ có thể sao chép từ README.md. Kết quả mặc định của hai tệp chạy nhanh nằm trong output, không ghi đè bản bàn giao trong data.')
table(['Tệp đầu ra khi chạy','Nội dung'],[
('origination_2015_prepared.txt','Bảng trung gian'),('cox_analysis_2015.txt','Bảng phân tích cuối'),('excluded_loans.txt','Danh sách khoản bị loại'),('processing_summary.json','Số lượng và kiểm tra'),('data_manifest.json','SHA256 đầu vào và đầu ra')],[10,5.5])
p('Nếu thư mục --out đã có tệp cùng tên, lần chạy mới sẽ ghi lại các tệp đó. Khi thử cấu hình hoặc dữ liệu khác, dùng một thư mục đầu ra mới. Code áp dụng quy tắc của mẫu 2015; cần rà soát lại ý nghĩa và khoảng hợp lệ trước khi dùng cho mẫu khác.')
p('Đọc file bằng dấu phân cách |. Với Excel, chọn nhập Text/CSV và UTF-8, giữ mã khoản vay, mã kết thúc, mã địa lý ở dạng Text. Với pandas, ví dụ đọc và kiểu cột được cung cấp trong README.md.')

page();h('7 Kiểm tra nghiệm thu và giới hạn')
p('Đã chạy lại pipeline từ hai nguồn gốc. Bảng trung gian và bảng cuối khớp từng byte với các tệp đang dùng trong dự án. Bản code bàn giao bổ sung nhật ký, danh sách loại và kiểm tra đầu ra; các quy tắc xử lý và nội dung hai bảng không thay đổi.')
table(['Kiểm tra nghiệm thu','Kết quả'],[
('Đủ số dòng và số cột ở hai nguồn','Đạt'),('Khóa khoản vay khớp và đầu ra duy nhất','Đạt'),('49.974 giữ lại cộng 26 bị loại bằng 50.000','Đạt'),('Thời gian dương và công thức tháng đúng','Đạt'),('CLTV và OLTV hợp lệ hoặc để trống','Đạt'),('30 trường hợp cùng tháng đều được gán event = 1','Đạt'),('Tái tạo hai bảng trùng hoàn toàn bản hiện hành','Đạt')],[12,3.5])
p('processing_summary.json lưu 16 kiểm tra đầu ra cùng số lượng thiếu từng cột, số dòng, phân bố lý do dừng và phạm vi thời gian. data_manifest.json lưu mã băm SHA256 để kiểm tra đúng phiên bản dữ liệu. audit/reproduction_check.json ghi kết quả đối chiếu với bản trước bàn giao.')
p('Các trường lịch sử không dùng trong bảng cơ sở, như lãi suất theo tháng, tổn thất hoặc cramdown, chưa được làm sạch trong gói này. Code xử lý thông tin khởi tạo và lịch sử cần thiết để tạo thời gian cùng kết cục.')
p('Phạm vi áp dụng là mẫu Freddie Mac 2015, với thời gian tính từ lúc bắt đầu quan sát. Quy tắc ưu tiên biến cố cùng tháng không xác nhận thứ tự thực tế hoặc lịch sử bị thiếu. Mô hình Cox vẫn đang được kiểm định; các mốc dự báo nghiệp vụ chưa được chốt.')

# Remove inherited theme font overrides and paragraph borders from the template.
for element in [doc.styles.element, doc._element]:
 for border in element.iter(qn('w:pBdr')):
  border.getparent().remove(border)
 for fonts in element.iter(qn('w:rFonts')):
  desired=fonts.get(qn('w:ascii')) or fonts.get(qn('w:hAnsi')) or 'Times New Roman'
  for attr in list(fonts.attrib):
   if attr.endswith('Theme'):del fonts.attrib[attr]
  for attr in ['ascii','hAnsi','eastAsia','cs']:fonts.set(qn('w:'+attr),desired)

doc.save(ROOT/'docs/Ban_giao_xu_ly_du_lieu_Cox.docx')

repro={}
for name in ['origination_2015_prepared.txt','cox_analysis_2015.txt']:
 old=ROOT.parent/name;new=ROOT/'data'/name
 assert old.read_bytes()==new.read_bytes()
 repro[name]={'byte_identical':True,'sha256':hashlib.sha256(new.read_bytes()).hexdigest()}
(ROOT/'audit/reproduction_check.json').write_text(json.dumps(repro,indent=2),encoding='utf-8')
print('Created handover document, dictionary and execution instructions.')
