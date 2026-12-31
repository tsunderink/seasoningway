"""找出頁面上的大片留空：放得下幾行字或一張小照片，卻什麼都沒有的長方形。"""
import numpy as np

CELL = 4  # 一格幾 px
LEAST_W, LEAST_H, LEAST_AREA = 60, 40, 6000  # 小於這些的是正常的間隔
MARGIN = (20, 16, 20, 40)  # 左上右下的頁邊，不算


def blank_cells(image, scale: float, skip=()) -> np.ndarray:
    """740×1000 的頁面切成小格，亮而且沒有變化的是空的；淡水彩、花紋、線條都不算空。
    skip＝不看的框（地圖裡的平地和海）。"""
    w, h, s = 740 // CELL, 1000 // CELL, max(2, round(CELL * scale))
    a = np.asarray(image.convert("RGB").resize((w * s, h * s))).reshape(h, s, w, s, 3)
    low, high = a.min(axis=(1, 3)).astype(int), a.max(axis=(1, 3)).astype(int)
    blank = ((high - low).max(-1) < 14) & (low.min(-1) > 228)
    for x, y, width, height in skip:
        blank[max(0, y // CELL):(y + height) // CELL, max(0, x // CELL):(x + width) // CELL] = False
    return blank


def rectangles(blank: np.ndarray, most: int = 6) -> list[tuple[int, int, int, int]]:
    """由大到小、互不重疊的空白長方形：(x, y, 寬, 高)，單位 px。"""
    m, out = blank.copy(), []
    h, w = m.shape
    left, top, right, bottom = (v // CELL for v in MARGIN)
    m[:top] = m[h - bottom:] = False
    m[:, :left] = m[:, w - right:] = False
    while len(out) < most:
        tall, best = np.zeros(w, int), (0, 0, 0, 0, 0)
        for y in range(h):
            tall = np.where(m[y], tall + 1, 0)
            stack = []
            for x in range(w + 1):
                now, start = int(tall[x]) if x < w else 0, x
                while stack and stack[-1][1] >= now:
                    start, up = stack.pop()
                    width, height = (x - start) * CELL, up * CELL
                    if width >= LEAST_W and height >= LEAST_H and width * height > best[0]:
                        best = (width * height, start * CELL, (y - up + 1) * CELL, width, height)
                stack.append((start, now))
        if best[0] < LEAST_AREA:
            break
        _, x, y, width, height = best
        out.append((x, y, width, height))
        m[y // CELL:(y + height) // CELL, x // CELL:(x + width) // CELL] = False
    return out
