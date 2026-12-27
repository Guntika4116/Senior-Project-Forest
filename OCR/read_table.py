"""Read every OCR table declared in a form template."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from ocr_layout import table_cells
from ocr_service import get_ocr_service

ROOT = Path(__file__).resolve().parent
DEFAULT_TEMPLATE = ROOT / "gen_sheet" / "OCR_template.json"


class AlignmentError(RuntimeError):
    pass


def cell_has_ink(cell: Image.Image, min_ratio: float = 0.004) -> bool:
    """Detect writing after removing a small border that may contain table lines."""
    gray = np.asarray(cell.convert("L"))
    if gray.shape[0] < 8 or gray.shape[1] < 8:
        return False
    border = max(2, min(gray.shape) // 20)
    core = gray[border:-border, border:-border]
    # Otsu adapts to bright and dim photographs better than a fixed 140 threshold.
    _, binary = cv2.threshold(core, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return float(np.count_nonzero(binary)) / binary.size > min_ratio


def _marker_centers(image: Image.Image, expected_side: float) -> list[tuple[float, float]]:
    gray = np.asarray(image.convert("L"))
    _, binary = cv2.threshold(gray, 80, 255, cv2.THRESH_BINARY_INV)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[tuple[float, float, float]] = []
    low, high = expected_side * 0.45, expected_side * 2.5
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        aspect = w / h
        if low <= w <= high and low <= h <= high and 0.75 <= aspect <= 1.33:
            candidates.append((x + w / 2, y + h / 2, w * h))
    if len(candidates) < 4:
        raise AlignmentError("Could not find all four square markers")
    # One marker is expected in each corner. Choose the biggest candidate in each.
    width, height = image.size
    corners: list[tuple[float, float]] = []
    for cx, cy in ((0, 0), (width, 0), (0, height), (width, height)):
        candidates.sort(key=lambda item: ((item[0] - cx) ** 2 + (item[1] - cy) ** 2, -item[2]))
        corners.append(candidates[0][:2])
    return corners


def align_page(page: Image.Image, template: dict[str, Any]) -> Image.Image:
    """Perspective-warp a photographed sheet using its four black square markers."""
    options = next((item.get("options", {}) for item in template.get("preProcessors", [])
                    if item.get("name") == "CropOnMarkers"), None)
    if options is None:
        return page.convert("RGB").resize(tuple(template["pageDimensions"]), Image.LANCZOS)
    target_w, target_h = template["pageDimensions"]
    marker_side = target_w / float(options["sheetToMarkerWidthRatio"])
    margin = float(options.get("markerMargin", 25))
    try:
        source = np.float32(_marker_centers(page, marker_side * page.width / target_w))
    except AlignmentError:
        # A generated image has no perspective error; retain its safe resize path.
        if page.size == (target_w, target_h):
            return page.convert("RGB")
        raise
    destination = np.float32([
        (margin + marker_side / 2, margin + marker_side / 2),
        (target_w - margin - marker_side / 2, margin + marker_side / 2),
        (margin + marker_side / 2, target_h - margin - marker_side / 2),
        (target_w - margin - marker_side / 2, target_h - margin - marker_side / 2),
    ])
    matrix = cv2.getPerspectiveTransform(source, destination)
    warped = cv2.warpPerspective(np.asarray(page.convert("RGB")), matrix, (target_w, target_h), borderValue=(255, 255, 255))
    return Image.fromarray(warped)


def _crop_cell(page: Image.Image, bounds: tuple[int, int, int, int], inset: int) -> Image.Image:
    x1, y1, x2, y2 = bounds
    if x2 - x1 <= inset * 2 or y2 - y1 <= inset * 2:
        raise ValueError("Cell is smaller than its inset")
    return page.crop((x1 + inset, y1 + inset, x2 - inset, y2 - inset)).convert("RGB")


def read_block(page: Image.Image, block: dict[str, Any], *, inset: int = 6) -> list[dict[str, str]]:
    """Return one record per expected row for any TABLE block."""
    if block.get("blockType") != "TABLE":
        raise ValueError("Only TABLE OCR blocks are supported")
    row_count = int(block["expectedItems"])
    columns = [column for column in block["columns"] if column != "no"]
    cells = table_cells(block)
    records: list[dict[str, str]] = []
    for row in range(1, row_count + 1):
        record: dict[str, str] = {"row": str(row)}
        for column in columns:
            cell = _crop_cell(page, cells[(row, column)], inset)
            record[column] = get_ocr_service().read_cell(cell) if cell_has_ink(cell) else ""
        records.append(record)
    return records


def read_template(page: Image.Image, template_path: str | Path = DEFAULT_TEMPLATE, *, block_name: str | None = None) -> dict[str, list[dict[str, str]]]:
    """Align an input page then read one selected block or every declared OCR table."""
    path = Path(template_path)
    with path.open(encoding="utf-8") as handle:
        template = json.load(handle)
    normalized = align_page(page, template)
    blocks = template.get("ocrBlocks", {})
    if block_name is not None:
        if block_name not in blocks:
            raise KeyError(f"OCR block not found: {block_name}")
        blocks = {block_name: blocks[block_name]}
    return {name: read_block(normalized, block) for name, block in blocks.items()}


def read_sheet(page: Image.Image, template_path: str | Path = DEFAULT_TEMPLATE) -> dict[int, dict[str, str]]:
    """Compatibility API for the original SubjectiveTable_1 caller."""
    rows = read_template(page, template_path, block_name="SubjectiveTable_1")["SubjectiveTable_1"]
    return {int(row.pop("row")): row for row in rows}


if __name__ == "__main__":
    with Image.open(ROOT / "samples" / "filled_sheet.jpeg") as image:
        print(json.dumps(read_template(image), ensure_ascii=False, indent=2))
