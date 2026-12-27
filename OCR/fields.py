from pathlib import Path

from PIL import Image
from ocr_service import get_ocr_service

# พิกัดช่องเป็นสัดส่วนของหน้ากระดาษ (0 ถึง 1)
# รูปแบบ: (ซ้าย, บน, ขวา, ล่าง)
# ตัวเลขด้านล่างเป็นตัวอย่าง ต้องปรับให้ตรงกับกระดาษจริง
FIELDS = {
    "student_id": (0.60, 0.05, 0.95, 0.09),
    "wood_name":  (0.10, 0.30, 0.90, 0.35),
}

def crop_field(page, box, pad=0.01):
    w, h = page.size
    x1, y1, x2, y2 = box
    return page.crop((
        max(0, int((x1 - pad) * w)),
        max(0, int((y1 - pad) * h)),
        min(w, int((x2 + pad) * w)),
        min(h, int((y2 + pad) * h)),
    ))

def read_fields(page, fields=None, *, save_debug_dir=None):
    """Read named relative fields; debug crops are opt-in for privacy."""
    fields = fields or FIELDS
    result = {}
    debug_path = Path(save_debug_dir) if save_debug_dir else None
    if debug_path:
        debug_path.mkdir(parents=True, exist_ok=True)
    for name, box in fields.items():
        crop = crop_field(page, box)
        if debug_path:
            crop.save(debug_path / f"{name}.png")
        result[name] = get_ocr_service().read_image(crop)
    return result

if __name__ == "__main__":
    page = Image.open("samples/filled_sheet.jpeg")
    print(read_fields(page))
