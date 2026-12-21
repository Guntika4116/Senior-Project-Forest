import shutil
import subprocess
import tempfile
import base64
import html
import json
from pathlib import Path
import cv2
import numpy as np

TEMPLATE_PATH = Path("OCR_template.json")
OUTPUT_HTML = Path("OCR_answer_sheet.html")
OUTPUT_PDF = Path("OCR_answer_sheet.pdf")

# ปรับข้อความหัวกระดาษ / คำชี้แจงได้ตรงนี้
SHEET_TITLE = "กระดาษคำตอบข้อสอบอัตนัย (อบรมการจำแนกพรรณไม้)"
INSTRUCTIONS = [
    "1. ฝนรหัสผู้เข้าสอบ 6 หลัก ด้วยดินสอ 2B ให้เต็มวงกลมและเขียนตัวเลขกำกับในช่องด้านบน",
    "2. เขียนรหัสพรรณไม้และชื่อไม้ภาษาอังกฤษด้วยตัวบรรจงชัดเจน ในช่องตารางตามหมายเลขข้อ",
    "3. ห้ามขีดเขียน พับ หรือทำให้มาร์กเกอร์สีดำทั้ง 4 มุมกระดาษเสียหาย",
]


def load_template(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def get_ocr_blocks(tpl: dict) -> dict:
    # รองรับทั้งกรณีที่ย้าย ocrBlocks ออกมานอก fieldBlocks แล้ว และกรณีที่ยังซ้อนอยู่ (พร้อมเตือน)
    if "ocrBlocks" in tpl:
        return tpl["ocrBlocks"]
    nested = tpl.get("fieldBlocks", {}).get("ocrBlocks")
    if nested:
        print("[คำเตือน] พบ 'ocrBlocks' ซ้อนอยู่ใน 'fieldBlocks' — แนะนำให้ย้ายออกมาระดับบนสุดใน OCR_template.json")
        return nested
    raise KeyError("ไม่พบ ocrBlocks ในไฟล์ template")


def encode_marker(marker_path: Path) -> tuple[str, int, int]:
    if not marker_path.exists():
        raise FileNotFoundError(
            f"ไม่พบไฟล์มาร์กเกอร์: {marker_path.resolve()} (ตรวจสอบ relativePath ใน OCR_template.json)"
        )
    raw = marker_path.read_bytes()
    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"เปิดไฟล์มาร์กเกอร์ไม่ได้: {marker_path}")
    h, w = img.shape[:2]
    mime = "image/png" if marker_path.suffix.lower() == ".png" else "image/jpeg"
    data_uri = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    return data_uri, w, h


def build_html(tpl: dict, marker_uri: str, mw: int, mh: int) -> str:
    page_w, page_h = map(float, tpl["pageDimensions"])
    bw, bh = map(float, tpl.get("bubbleDimensions", [25, 25]))

    def xm(px: float) -> str:
        return f"{px * 210.0 / page_w:.3f}mm"

    def ym(px: float) -> str:
        return f"{px * 297.0 / page_h:.3f}mm"

    # ขนาดมาร์กเกอร์จาก sheetToMarkerWidthRatio
    ratio = 25.0
    for proc in tpl.get("preProcessors", []):
        if proc.get("name") == "CropOnMarkers":
            ratio = float(proc.get("options", {}).get("sheetToMarkerWidthRatio", 25.0))
            break

    marker_w_px = page_w / ratio
    marker_h_px = marker_w_px * (mh / mw)
    margin_px = 30.0  # ขอบขาวรอบนอกกันเครื่องพิมพ์ตัดมาร์กเกอร์

    markers_html = []
    marker_coords = [
        (margin_px, margin_px),
        (page_w - margin_px - marker_w_px, margin_px),
        (margin_px, page_h - margin_px - marker_h_px),
        (page_w - margin_px - marker_w_px, page_h - margin_px - marker_h_px),
    ]
    for mx, my in marker_coords:
        markers_html.append(
            f'<img src="{marker_uri}" class="marker" '
            f'style="left:{xm(mx)}; top:{ym(my)}; width:{xm(marker_w_px)}; height:{ym(marker_h_px)};" />'
        )

    # ดึงบล็อก Roll (QTYPE_INT) แล้วเรียงจากซ้ายไปขวา
    roll_blocks = [
        v for k, v in tpl.get("fieldBlocks", {}).items()
        if isinstance(v, dict) and k.startswith("Roll") and v.get("fieldType") == "QTYPE_INT"
    ]
    roll_blocks.sort(key=lambda b: b["origin"][0])

    roll_elems = []
    roll_box_html = ""
    if roll_blocks:
        min_x = min(b["origin"][0] for b in roll_blocks)
        min_y = min(b["origin"][1] for b in roll_blocks)
        max_x = max(b["origin"][0] for b in roll_blocks) + bw
        max_y = max(b["origin"][1] + 9 * b["bubblesGap"] for b in roll_blocks) + bh

        box_l, box_t, box_r, box_b = min_x - 30, min_y - 85, max_x + 26, max_y + 20
        roll_box_html = (
            f'<div class="panel-box" style="left:{xm(box_l)}; top:{ym(box_t)}; '
            f'width:{xm(box_r - box_l)}; height:{ym(box_b - box_t)};">'
            f'<div class="panel-title">รหัสผู้เข้าสอบ</div></div>'
        )

        for b in roll_blocks:
            ox, oy = b["origin"]
            gap = b["bubblesGap"]
            # ช่องเขียนตัวเลขด้านบนวงกลม
            w_box, h_box = 34, 30
            bx = ox + bw / 2 - w_box / 2
            by = oy - 40
            roll_elems.append(
                f'<div class="roll-write" style="left:{xm(bx)}; top:{ym(by)}; '
                f'width:{xm(w_box)}; height:{ym(h_box)};"></div>'
            )
            # วงกลม 0 - 9
            for digit in range(10):
                cy = oy + digit * gap
                roll_elems.append(
                    f'<div class="bubble" style="left:{xm(ox)}; top:{ym(cy)}; '
                    f'width:{xm(bw)}; height:{ym(bh)};">{digit}</div>'
                )

    # สร้างตารางจาก ocrBlocks
    ocr_blocks = get_ocr_blocks(tpl)
    tables_html = []
    for name, blk in ocr_blocks.items():
        tx, ty = map(float, blk["origin"])
        tw, th = map(float, blk["size"])
        expected = int(blk.get("expectedItems", 10))
        headers = blk.get("descriptions") or blk.get("columns") or blk.get("colums") or ["ข้อที่", "คำตอบ"]
        num_cols = len(headers)

        if num_cols == 3:
            col_ratios = [100 / 1020, 270 / 1020, 650 / 1020]
        elif num_cols == 2:
            col_ratios = [120 / 1020, 900 / 1020]
        else:
            col_ratios = [1.0 / num_cols] * num_cols

        header_h = 60.0
        row_h = (th - header_h) / expected

        colgroup = "".join(f'<col style="width:{r * 100:.2f}%">' for r in col_ratios)
        thead_cells = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)

        rows_markup = []
        for idx in range(1, expected + 1):
            empty_cells = "".join("<td></td>" for _ in range(num_cols - 1))
            rows_markup.append(
                f'<tr style="height:{ym(row_h)};"><td class="qno">{idx}</td>{empty_cells}</tr>'
            )

        tables_html.append(
            f'<div class="section-label" style="left:{xm(tx)}; top:{ym(ty - 42)};">'
            f'ตอนที่ 2: ข้อสอบอัตนัย (เขียนตัวบรรจงให้ชัดเจนภายในช่อง)</div>'
            f'<table class="ocr-table" data-block="{html.escape(name)}" '
            f'style="left:{xm(tx)}; top:{ym(ty)}; width:{xm(tw)}; height:{ym(th)};">'
            f"<colgroup>{colgroup}</colgroup>"
            f'<thead><tr style="height:{ym(header_h)};">{thead_cells}</tr></thead>'
            f'<tbody>{"".join(rows_markup)}</tbody></table>'
        )

    instr_items = "".join(f"<li>{html.escape(line)}</li>" for line in INSTRUCTIONS)

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<title>{html.escape(SHEET_TITLE)}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 0;
  }}
  * {{
    box-sizing: border-box;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  html, body {{
    margin: 0;
    padding: 0;
    background: #e5e7eb;
    font-family: "Sarabun", "TH Sarabun New", "Leelawadee UI", "Tahoma", sans-serif;
    color: #111827;
  }}
  .page {{
    position: relative;
    width: 210mm;
    height: 297mm;
    margin: 0 auto;
    background: #ffffff;
    overflow: hidden;
  }}
  @media print {{
    html, body {{ background: #ffffff; }}
    .page {{ margin: 0; box-shadow: none; }}
  }}
  .marker {{
    position: absolute;
    display: block;
    object-fit: contain;
  }}
  .header-box {{
    position: absolute;
    left: {xm(110)};
    top: {ym(105)};
    width: {xm(1020)};
    height: {ym(110)};
    border-bottom: 1.5pt solid #111827;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
  }}
  .header-box h1 {{
    margin: 0;
    font-size: 16pt;
    font-weight: 700;
    line-height: 1.35;
  }}
  .header-box p {{
    margin: 2px 0 0;
    font-size: 12pt;
    color: #374151;
  }}
  .panel-box {{
    position: absolute;
    border: 0.9pt solid #6b7280;
    border-radius: 2mm;
    padding: 2mm 3mm;
  }}
  .panel-title {{
    font-size: 10.5pt;
    font-weight: 700;
    text-align: center;
    color: #1f2937;
  }}
  .roll-write {{
    position: absolute;
    border: 0.8pt solid #4b5563;
  }}
  .bubble {{
    position: absolute;
    border: 0.9pt solid #374151;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 7pt;
    color: #6b7280;
    line-height: 1;
  }}
  .info-box {{
    position: absolute;
    left: {xm(430)};
    top: {ym(235)};
    width: {xm(700)};
    height: {ym(508)};
    border: 0.9pt solid #6b7280;
    border-radius: 2mm;
    padding: 5mm 6mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .field-line {{
    font-size: 11.5pt;
    margin-bottom: 5mm;
    line-height: 1.8;
  }}
  .dotted {{
    display: inline-block;
    border-bottom: 0.8pt dotted #4b5563;
    height: 1em;
    vertical-align: baseline;
  }}
  .instructions {{
    border-top: 0.7pt solid #d1d5db;
    padding-top: 3.5mm;
  }}
  .instructions h2 {{
    margin: 0 0 2mm;
    font-size: 11pt;
    font-weight: 700;
  }}
  .instructions ul {{
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: 9.8pt;
    line-height: 1.55;
    color: #374151;
  }}
  .section-label {{
    position: absolute;
    font-size: 12pt;
    font-weight: 700;
  }}
  .ocr-table {{
    position: absolute;
    border-collapse: collapse;
    table-layout: fixed;
  }}
  .ocr-table th {{
    border: 0.9pt solid #6b7280;
    background: #f3f4f6;
    font-size: 11.5pt;
    font-weight: 700;
    padding: 0;
  }}
  .ocr-table td {{
    /* ใช้เส้นสีเทาอ่อน เพื่อกัน Typhoon OCR อ่านเส้นตารางติดเป็นตัว I, 1 หรือ L */
    border: 0.8pt solid #9ca3af;
    padding: 0;
    vertical-align: middle;
  }}
  .ocr-table td.qno {{
    text-align: center;
    font-size: 11.5pt;
    font-weight: 700;
    color: #1f2937;
  }}
  .footer-note {{
    position: absolute;
    left: {xm(110)};
    top: {ym(1635)};
    width: {xm(1020)};
    text-align: center;
    font-size: 8.5pt;
    color: #6b7280;
  }}
</style>
</head>
<body>
  <div class="page">
    {"".join(markers_html)}

    <div class="header-box">
      <h1>{html.escape(SHEET_TITLE)}</h1>
    </div>

    {roll_box_html}
    {"".join(roll_elems)}

    <div class="info-box">
      <div>
        <div class="field-line">ชื่อ - นามสกุล: <span class="dotted" style="width: 72%;"></span></div>
        <div class="field-line">หน่วยงาน / รุ่นอบรม: <span class="dotted" style="width: 63%;"></span></div>
        <div class="field-line">วันที่สอบ: <span class="dotted" style="width: 30%;"></span> &nbsp;&nbsp; ชุดข้อสอบ: <span class="dotted" style="width: 26%;"></span></div>
      </div>
      <div class="instructions">
        <h2>คำชี้แจง</h2>
        <ul>{instr_items}</ul>
      </div>
    </div>

    {"".join(tables_html)}

    <div class="footer-note">สำหรับเจ้าหน้าที่: พิมพ์ขนาด A4 (Scale 100% / ไม่ย่อขยาย) เพื่อให้มาร์กเกอร์ตรงพิกัด</div>
  </div>
</body>
</html>
"""


def find_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return str(path)
    return None


def convert_html_to_pdf(html_path: Path, pdf_path: Path) -> None:
    browser = find_browser()
    if not browser:
        raise FileNotFoundError(
            "ไม่พบ Microsoft Edge หรือ Google Chrome กรุณาใช้วิธี Playwright แทน"
        )

    pdf_path = pdf_path.resolve()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_path.exists():
        try:
            pdf_path.unlink()
        except PermissionError:
            raise SystemExit(
                f"เขียนทับไฟล์ไม่ได้ กรุณาปิดไฟล์ {pdf_path.name} ที่เปิดค้างอยู่แล้วรันใหม่ครับ"
            )

    # แยกโฟลเดอร์ profile ชั่วคราว กันชนกับหน้าต่าง Edge/Chrome ที่เปิดใช้งานอยู่
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_profile:
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--no-pdf-header-footer",
            f"--user-data-dir={tmp_profile}",
            f"--print-to-pdf={pdf_path}",
            html_path.resolve().as_uri(),
        ]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    if res.returncode != 0 or not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError(
            f"แปลงเป็น PDF ไม่สำเร็จ (code={res.returncode})\n{res.stderr}"
        )


if __name__ == "__main__":
    tpl = load_template(TEMPLATE_PATH)
    marker_rel = tpl["preProcessors"][0]["options"]["relativePath"]
    marker_path = TEMPLATE_PATH.parent / marker_rel
    marker_uri, mw, mh = encode_marker(marker_path)

    html_content = build_html(tpl, marker_uri, mw, mh)
    OUTPUT_HTML.write_text(html_content, encoding="utf-8")

    convert_html_to_pdf(OUTPUT_HTML, OUTPUT_PDF)
    OUTPUT_HTML.unlink(missing_ok=True)  # ลบไฟล์ HTML ชั่วคราว เหลือเฉพาะ PDF
    print(f"สร้างไฟล์ PDF เรียบร้อย: {OUTPUT_PDF.resolve()}")