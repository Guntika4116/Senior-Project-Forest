import base64, io, json, os, re
from openai import OpenAI
from PIL import Image
from .prompts import PROMPT

client = OpenAI(base_url="https://api.opentyphoon.ai/v1",
                api_key=os.environ["TYPHOON_API_KEY"])

def upscale(img: Image.Image, min_long=1600) -> Image.Image:
    s = min_long / max(img.size)
    return img if s <= 1 else img.resize(
        (round(img.width*s), round(img.height*s)), Image.LANCZOS)

def to_data_url(img: Image.Image) -> str:
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

def parse_elements(raw: str) -> list[dict]:
    m = re.search(r"```json\n(.*?)(?:\n```|$)", raw, re.DOTALL)
    text = (m.group(1) if m else raw).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cut = text.rfind('{"bbox":')
        return json.loads(text[:cut].rstrip().rstrip(",") + "]")

def ocr_image(img: Image.Image) -> str:
    resp = client.chat.completions.create(
        model="typhoon-ocr-v2",
        messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": to_data_url(upscale(img))}},
            {"type": "text", "text": PROMPT},
        ]}],
        temperature=0.0, max_tokens=4096,
    )
    els = parse_elements(resp.choices[0].message.content)
    return "\n".join(e["text"] for e in els if e.get("text")).strip()