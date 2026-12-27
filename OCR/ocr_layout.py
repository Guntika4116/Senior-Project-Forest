def table_cells(block):
    """คืน {(แถวที่, ชื่อคอลัมน์): (x1, y1, x2, y2)} เป็นพิกเซล"""
    ox, oy = block["origin"]
    w, h = block["size"]
    cols = block["columns"]
    n = block["expectedItems"]
    header_h = block.get("headerHeight", 60)
    widths = block.get("columnWidths") or [w / len(cols)] * len(cols)
    row_h = (h - header_h) / n

    cells = {}
    for r in range(n):
        y1 = oy + header_h + r * row_h
        x = ox
        for name, cw in zip(cols, widths):
            cells[(r + 1, name)] = (round(x), round(y1), round(x + cw), round(y1 + row_h))
            x += cw
    return cells