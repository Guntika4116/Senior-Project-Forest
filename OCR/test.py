from pathlib import Path
from dotenv import load_dotenv
from typhoon_ocr import ocr_document

load_dotenv(Path(__file__).resolve().parent / ".env")

# ตัวอย่างการใช้กับรูปภาพ
markdown = ocr_document(
    pdf_or_image_path="samples/mock_table.jpeg"
)
print(markdown)