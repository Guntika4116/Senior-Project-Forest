import base64, io, json, os, re
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image

from prompts import PROMPT

load_dotenv()                # อ่านไฟล์ .env

client = OpenAI(base_url="https://api.opentyphoon.ai/v1",
                api_key=os.environ["TYPHOON_API_KEY"])

PROMPT = """- Extract layout information from the provided PDF image.
- For each layout element, output its bbox, category, and the text content within the bbox.
- Bbox format: [x1, y1, x2, y2].
- Allowed layout categories: ['header', 'title', 'text', 'figure', 'table', 'formula', 'figure_caption', 'table_caption', 'formula_caption', 'figure_footnote', 'table_footnote', 'page_footnote', 'footer'].
- Text extraction and formatting:
  1) For 'figure', the text field must be an empty string.
  2) For 'formula', format text as LaTeX.
  3) For 'table', format text as HTML.
  4) For all other categories (e.g., text, title), format text as Markdown.
- The output text must be exactly the original text from the image, with no translation or rewriting.
- Sort all layout elements in human reading order.
- Final output must be a single JSON object."""


def upscale(img, min_long=1600):
    # ขยายรูปให้ด้านยาวอย่างน้อย 1600 พิกเซล (จำเป็นสำหรับโมเดลนี้)
    scale = min_long / max(img.size)
    if scale <= 1:
        return img
    return img.resize((round(img.width * scale), round(img.height * scale)),
                      Image.LANCZOS)


def to_data_url(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def parse_elements(raw):
    m = re.search(r"```json\n(.*?)(?:\n```|$)", raw, re.DOTALL)
    text = (m.group(1) if m else raw).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cut = text.rfind('{"bbox":')
        return json.loads(text[:cut].rstrip().rstrip(",") + "]")


def ocr_image(img):
    """รับรูป (PIL Image) คืนข้อความที่อ่านได้"""
    resp = client.chat.completions.create(
        model="typhoon-ocr",
        messages=[{"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": to_data_url(upscale(img))}},
            {"type": "text", "text": PROMPT},
        ]}],
        temperature=0.0,
        max_tokens=4096,
    )
    raw = resp.choices[0].message.content
    elements = parse_elements(raw)

    if isinstance(elements, dict):
        # เช็กคีย์ "text" ก่อน ถ้าไม่มีค่อยเช็ก "bbox" (เอาเฉพาะค่าที่เป็นข้อความ)
        if isinstance(elements.get("text"), str) and elements["text"].strip():
            return elements["text"].strip()
        if isinstance(elements.get("bbox"), str) and elements["bbox"].strip():
            return elements["bbox"].strip()
        # กันเหนียวเผื่อชื่อคีย์เปลี่ยนในรูปอื่น
        texts = [v.strip() for v in elements.values() if isinstance(v, str) and v.strip()]
        return "\n".join(texts).strip()

    if isinstance(elements, str):
        return elements.strip()

    if isinstance(elements, list):
        texts = []
        for e in elements:
            if isinstance(e, dict):
                if isinstance(e.get("text"), str) and e["text"].strip():
                    texts.append(e["text"].strip())
                elif isinstance(e.get("bbox"), str) and e["bbox"].strip():
                    texts.append(e["bbox"].strip())
            elif isinstance(e, str) and e.strip():
                texts.append(e.strip())
        return "\n".join(texts).strip()

    return str(elements).strip()