import json
from PIL import Image, ImageDraw, ImageFont
from ocr_layout import table_cells

TEMPLATE_PATH = "OCR_template.json"
MARKER_SIZE = 50
MARKER_MARGIN = 25

with open(TEMPLATE_PATH, encoding="utf-8") as f:
    T = json.load(f)

PAGE_W, PAGE_H = T["pageDimensions"]
BUBBLE_D = T["bubbleDimensions"][0]

try:
    font_title = ImageFont.truetype("font/THSarabunNew Bold.ttf", 36)
    font = ImageFont.truetype("font/THSarabunNew.ttf", 28)
    font_head = ImageFont.truetype("font/THSarabunNew Bold.ttf", 26)
except OSError:
    font_title = font = font_head = ImageFont.load_default()

img = Image.new("RGB", (PAGE_W, PAGE_H), "white")
d = ImageDraw.Draw(img)

# --- marker 4 มุม ---
for x, y in [
    (MARKER_MARGIN, MARKER_MARGIN),
    (PAGE_W - MARKER_MARGIN - MARKER_SIZE, MARKER_MARGIN),
    (MARKER_MARGIN, PAGE_H - MARKER_MARGIN - MARKER_SIZE),
    (PAGE_W - MARKER_MARGIN - MARKER_SIZE, PAGE_H - MARKER_MARGIN - MARKER_SIZE),
]:
    d.rectangle([x, y, x + MARKER_SIZE, y + MARKER_SIZE], fill="black")

# --- หัวกระดาษ ---
d.text((PAGE_W // 2, 95), "WoodCertify", fill="black", font=font_title, anchor="mm")
d.text((PAGE_W // 2, 145), "กระดาษคำตอบการทดสอบ (เขียนชื่อไม้)", fill="black", font=font, anchor="mm")
d.text((150, 180), "ชื่อ", font=font, fill="black")
d.line((200, 200, 550, 200), fill="black", width=1)
d.text((580, 180), "นามสกุล", font=font, fill="black")
d.line((660, 200, 1010, 200), fill="black", width=1)

# --- กรอบรหัสผู้เข้าสอบ + กรอบคำแนะนำ ---
d.rounded_rectangle([140, 240, 425, 755], radius=20, outline="black", width=1)
d.text((160, 250), "รหัสผู้เข้าสอบ", fill="black", font=font)
for i in range(6):
    d.rectangle([160 + i * 40, 290, 160 + (i + 1) * 40, 335], outline="black", width=1)

d.rounded_rectangle([450, 240, 1100, 755], radius=20, outline="black", width=1)
d.text((775, 250), "คำแนะนำ", fill="black", font=font, anchor="ma")

# --- bubble รหัสผู้เข้าสอบ (วาดตามพิกัดใน fieldBlocks) ---
for block in T["fieldBlocks"].values():
    ox, oy = block["origin"]
    gap = block["bubblesGap"]
    for val in range(10):
        cy = oy + val * gap
        d.ellipse([ox, cy, ox + BUBBLE_D, cy + BUBBLE_D], outline="black", width=2)
        d.text((ox + BUBBLE_D / 2, cy + BUBBLE_D / 2), str(val),
               fill="black", font=font, anchor="mm")

d.line((120, 780, 1120, 780), fill="black", width=1)

# --- ตารางเขียนด้วยมือ (วาดตามพิกัดใน ocrBlocks) ---
for block in T["ocrBlocks"].values():
    if block["blockType"] != "TABLE":
        continue
    ox, oy = block["origin"]
    w, h = block["size"]
    header_h = block.get("headerHeight", 60)
    widths = block.get("columnWidths") or [w / len(block["columns"])] * len(block["columns"])
    cells = table_cells(block)

    # พื้นหัวตาราง + กรอบนอก
    d.rectangle([ox, oy, ox + w, oy + header_h], fill=(235, 235, 235))
    d.rectangle([ox, oy, ox + w, oy + h], outline="black", width=2)

    # เส้นแนวตั้งระหว่างคอลัมน์ + ข้อความหัวตาราง
    x = ox
    for cw, text in zip(widths, block["descriptions"]):
        d.text((x + cw / 2, oy + header_h / 2), text, fill="black", font=font_head, anchor="mm")
        x += cw
        if x < ox + w - 1:
            d.line((x, oy, x, oy + h), fill="black", width=1)

    # เส้นแนวนอนทุกแถว + เลขข้อ
    d.line((ox, oy + header_h, ox + w, oy + header_h), fill="black", width=2)
    for (row, col), (x1, y1, x2, y2) in cells.items():
        d.line((x1, y2, x2, y2), fill="black", width=1)
        if col == "no":
            d.text(((x1 + x2) / 2, (y1 + y2) / 2), str(row),
                   fill="black", font=font, anchor="mm")

img.save("ocr_answer_sheet.png")
print("สร้างไฟล์เสร็จแล้ว: ocr_answer_sheet.png")