# ==============================================================
# ไฟล์: ocr_service.py
# หน้าที่: รับรูปตารางคำตอบ -> ส่งให้ Typhoon OCR อ่าน
#         -> แปลงตาราง HTML ให้เป็นข้อมูล JSON พร้อมใช้งาน
# ==============================================================

import difflib                  # ใช้หาคำที่สะกดใกล้เคียง (เช่น OCR อ่าน 62T -> แนะนำ G2T)
import json                     # ใช้พิมพ์ผลลัพธ์เป็นรูปแบบ JSON สวย ๆ
import re                       # ใช้จัดการช่องว่างและดึงตัวเลขข้อ
import time                     # ใช้จับเวลาว่าทำงานกี่วินาที
from html.parser import HTMLParser  # ตัวแกะตาราง <table> ที่ติดมากับ Python
from pathlib import Path        # ใช้จัดการที่อยู่ไฟล์แบบไม่พังบน Windows

from dotenv import load_dotenv
from typhoon_ocr import ocr_document

# 1) โหลด API Key จากไฟล์ .env ที่อยู่โฟลเดอร์เดียวกับไฟล์ ocr_service.py
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_PATH)


# --------------------------------------------------------------
# ก้อนที่ 1: ตัวแกะตาราง HTML (แปลง <table><tr><td> -> list)
# --------------------------------------------------------------
class SimpleTableParser(HTMLParser):
    """
    Typhoon OCR ส่งผลลัพธ์กลับมาเป็นตาราง HTML เช่น:
    <table><tr><td>1</td><td>E21</td><td>Teak</td></tr></table>

    คลาสนี้จะไล่อ่านทีละแถว แล้วเก็บออกมาเป็น List แบบเข้าใจง่าย เช่น:
    [
      ["ข้อที่", "รหัสพรรณไม้", "ชื่อไม้ภาษาอังกฤษ"],
      ["1", "E21", "Teak"]
    ]
    """

    def __init__(self):
        super().__init__()
        self.in_row = False       # ตอนนี้อยู่ข้างใน <tr> หรือไม่
        self.in_cell = False      # ตอนนี้อยู่ข้างใน <td> หรือ <th> หรือไม่
        self.current_row = []     # เก็บข้อมูลแต่ละช่องของแถวปัจจุบัน
        self.current_text = []    # เก็บตัวอักษรในช่องปัจจุบัน
        self.all_rows = []        # เก็บทุกแถวในตาราง

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self.in_row = True
            self.current_row = []
        elif tag in ("td", "th") and self.in_row:
            self.in_cell = True
            self.current_text = []
        elif tag == "br" and self.in_cell:
            self.current_text.append(" ")  # ถ้ามีขึ้นบรรทัดใหม่ในช่อง ให้เปลี่ยนเป็นเว้นวรรค

    def handle_data(self, data):
        if self.in_cell:
            self.current_text.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self.in_cell:
            # รวมตัวอักษรในช่อง แล้วตัดช่องว่างเกินออก
            text = "".join(self.current_text)
            text = re.sub(r"\s+", " ", text).strip()
            self.current_row.append(text)
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            if self.current_row:
                self.all_rows.append(self.current_row)
            self.in_row = False


# --------------------------------------------------------------
# ก้อนที่ 2: แปลง List จากตาราง ให้แยกเป็นเลขข้อ / รหัสไม้ / ชื่อไม้
# --------------------------------------------------------------
def parse_table_rows(raw_html: str, total_questions: int) -> tuple[bool, dict]:
    parser = SimpleTableParser()
    parser.feed(raw_html)

    # ถ้าไม่มีตารางเลย (เช่น โมเดลตอบเป็นข้อความธรรมดา) ให้แจ้งกลับไปเช็ก
    if not parser.all_rows:
        return False, {}

    found = {}
    for cols in parser.all_rows:
        # ต้องมีอย่างน้อย 2 ช่อง (เลขข้อ + คำตอบ)
        if len(cols) < 2:
            continue

        # เช็กว่าช่องแรกขึ้นต้นด้วยตัวเลขข้อไหม (จะได้ข้ามแถวหัวตาราง "ข้อที่")
        match = re.match(r"^\d+", cols[0].strip())
        if not match:
            continue

        question_no = int(match.group(0))
        if 1 <= question_no <= total_questions:
            code_text = cols[1].strip()
            # ถ้ารูปมี 3 คอลัมน์ จะดึงคอลัมน์ที่ 3 เป็นชื่อไม้ภาษาอังกฤษ
            # ถ้ารูปมี 2 คอลัมน์ (เช่น mock_table.jpeg) ชื่อไม้จะเว้นว่างไว้
            name_text = cols[2].strip() if len(cols) >= 3 else ""
            found[question_no] = (code_text, name_text)

    return True, found


# --------------------------------------------------------------
# ก้อนที่ 3: ตรวจสอบรหัสไม้ (กัน OCR อ่านสลับ เช่น O/0 หรือ I/1)
# --------------------------------------------------------------
def check_tree_code(raw_code: str, valid_codes: list[str] | None = None) -> dict:
    # ตัดช่องว่าง และทำเป็นตัวพิมพ์ใหญ่ทั้งหมด เช่น " e21 " -> "E21"
    code = raw_code.strip().upper().replace(" ", "")

    # กรณีช่องว่าง
    if code == "":
        return {
            "code": "",
            "status": "empty",        # ไม่มีคำตอบ
            "needs_review": True,     # ให้คนเช็กด้วยว่าเว้นจริงไหม
            "suggestions": [],
        }

    # กรณีที่เรามีรายชื่อรหัสไม้ทั้งหมด (Master List) ให้เทียบ
    if valid_codes:
        valid_upper = [c.strip().upper() for c in valid_codes]

        if code in valid_upper:
            return {
                "code": code,
                "status": "matched",  # ตรงกับรายชื่อที่มีอยู่จริง
                "needs_review": False,
                "suggestions": [],
            }

        # ถ้าไม่ตรง ลองหารหัสที่หน้าตาคล้ายที่สุดมาแนะนำให้คนกดเลือกได้ง่าย
        suggestions = difflib.get_close_matches(code, valid_upper, n=3, cutoff=0.5)
        return {
            "code": code,
            "status": "not_in_list",  # ไม่อยู่ในรายชื่อ ให้หน้าเว็บไฮไลต์ให้คนตรวจ!
            "needs_review": True,
            "suggestions": suggestions,
        }

    # กรณียังไม่มี Master List -> แค่เตือนถ้าเจอตัวอักษรที่ชอบอ่านสลับกับตัวเลข
    risky_chars = ("O", "I", "S", "Z", "G")
    has_risky = any(ch in code for ch in risky_chars)
    return {
        "code": code,
        "status": "check_char" if has_risky else "ok",
        "needs_review": has_risky,
        "suggestions": [],
    }


# --------------------------------------------------------------
# ก้อนที่ 4: ฟังก์ชันหลัก (ต่อไป FastAPI จะเรียกฟังก์ชันนี้ตัวเดียว)
# --------------------------------------------------------------
def read_answer_table(
    image_path: str,
    total_questions: int,
    valid_codes: list[str] | None = None,
) -> dict:
    path = Path(image_path)
    if not path.exists():
        return {
            "ok": False,
            "error": "FILE_NOT_FOUND",
            "message": f"ไม่พบไฟล์รูป: {path.resolve()}",
        }

    # ส่งรูปให้ Typhoon OCR และจับเวลา
    start = time.perf_counter()
    raw_output = ocr_document(pdf_or_image_path=str(path))
    seconds = round(time.perf_counter() - start, 2)

    # แกะตาราง HTML
    has_table, found_rows = parse_table_rows(raw_output, total_questions)
    if not has_table:
        return {
            "ok": False,
            "error": "TABLE_NOT_FOUND",
            "message": "ไม่พบตารางในผลลัพธ์จาก OCR",
            "seconds": seconds,
            "raw_output": raw_output,
        }

    # เรียงคำตอบทีละข้อตั้งแต่ข้อ 1 ถึงข้อสุดท้าย
    items = []
    for no in range(1, total_questions + 1):
        code_raw, name_raw = found_rows.get(no, ("", ""))
        check = check_tree_code(code_raw, valid_codes)
        items.append({
            "no": no,
            "code": check["code"],
            "tree_name": name_raw,
            "status": check["status"],
            "needs_review": check["needs_review"],
            "suggestions": check["suggestions"],
        })

    return {
        "ok": True,
        "seconds": seconds,
        "items": items,
    }


# --------------------------------------------------------------
# ส่วนทดลองรัน: จะทำงานเมื่อสั่ง `python ocr_service.py` เท่านั้น
# --------------------------------------------------------------
if __name__ == "__main__":
    # ตอนนี้ลองใช้รูปเก่า (2 คอลัมน์ 5 ข้อ) ก่อน
    TEST_IMAGE = "samples/mock_table.jpeg"
    TOTAL_QUESTIONS = 5
    SAMPLE_MASTER_CODES = ["E21", "G2T", "O01", "I12", "S53"]

    result = read_answer_table(
        image_path=TEST_IMAGE,
        total_questions=TOTAL_QUESTIONS,
        valid_codes=SAMPLE_MASTER_CODES,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))