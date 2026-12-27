import json
import unittest
from pathlib import Path

from PIL import Image

from ocr_layout import table_cells
from ocr_service import OCRResponseError, _json_payload
from read_table import align_page, cell_has_ink, read_template


ROOT = Path(__file__).resolve().parent


class OCRPipelineTests(unittest.TestCase):
    def test_layout_json_accepts_code_fence_and_rejects_broken_json(self):
        self.assertEqual(_json_payload("```json\n[]\n```"), [])
        with self.assertRaises(OCRResponseError):
            _json_payload('[{"text": "unfinished"}')

    def test_template_cells_fit_inside_page(self):
        template = json.loads((ROOT / "gen_sheet" / "OCR_template.json").read_text(encoding="utf-8"))
        width, height = template["pageDimensions"]
        for block in template["ocrBlocks"].values():
            for x1, y1, x2, y2 in table_cells(block).values():
                self.assertTrue(0 <= x1 < x2 <= width)
                self.assertTrue(0 <= y1 < y2 <= height)

    def test_generated_blank_sheet_aligns_and_needs_no_ocr_call(self):
        template_path = ROOT / "gen_sheet" / "OCR_template.json"
        with Image.open(ROOT / "gen_sheet" / "ocr_answer_sheet.png") as page:
            normalized = align_page(page, json.loads(template_path.read_text(encoding="utf-8")))
            self.assertEqual(normalized.size, (1240, 1754))
            result = read_template(page, template_path)
        self.assertEqual(len(result["SubjectiveTable_1"]), 10)
        self.assertTrue(all(row["code"] == row["answer"] == "" for row in result["SubjectiveTable_1"]))

    def test_blank_and_written_cell_detection(self):
        blank = Image.new("RGB", (100, 50), "white")
        written = blank.copy()
        for x in range(30, 70):
            written.putpixel((x, 25), (0, 0, 0))
        self.assertFalse(cell_has_ink(blank))
        self.assertTrue(cell_has_ink(written))


if __name__ == "__main__":
    unittest.main()
