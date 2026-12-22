"""حساب توزيع العناصر المتتالية مع الالتفاف إلى أسطر (منطق FlowLayout بلا Qt فيُختبر وحده).
العناصر توضع من بداية السطر (اليمين في الواجهة العربية RTL) وتلتف لسطر جديد حين لا يتسع العرض؛ ارتفاع كل سطر = أعلى عناصره."""
from __future__ import annotations


def flow_positions(sizes: list[tuple[int, int]], width: int, hspace: int = 0, vspace: int = 0,
                   rtl: bool = False) -> tuple[list[tuple[int, int, int, int]], int]:
    """sizes: [(عرض، ارتفاع)] بترتيب العناصر. يعيد ([(x, y, w, h)] بنفس الترتيب، الارتفاع الكلي).
    عنصر أعرض من المتاح يُوضع وحده في سطره بعرضه الأصلي (فلا يُقص هنا؛ القص/التمرير شأن الحاوية)."""
    rects: list[tuple[int, int, int, int]] = []
    row: list[tuple[int, int, int, int]] = []          # (x, y, w, h) داخل السطر الحالي من اليسار قبل العكس
    x = y = row_h = 0

    def flush() -> None:
        for rx, ry, rw, rh in row:
            rects.append((width - rx - rw if rtl else rx, ry, rw, rh))
        row.clear()

    for w, h in sizes:
        if row and x + hspace + w > width:             # لا يتسع: سطر جديد
            flush()
            y += row_h + vspace
            x = row_h = 0
        if row:
            x += hspace
        row.append((x, y, w, h))
        x += w
        row_h = max(row_h, h)
    flush()
    return rects, (y + row_h) if sizes else 0
