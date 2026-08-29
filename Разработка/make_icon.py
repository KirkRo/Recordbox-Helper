"""Иконка приложения из присланной картинки.

Запуск:  .venv\\Scripts\\python.exe "Разработка\\make_icon.py"

Исходник — `icon-source.png` рядом с этим файлом: логотип rbmate, у которого
сверху сама иконка, а снизу надпись. Отсюда берётся только квадрат с иконкой.

Что делает скрипт.

**Вырезает квадрат.** Границы найдены по картинке и записаны в CROP. Надпись и
фон остаются за кадром.

**Скругляет углы и делает их прозрачными.** Без этого на светлом фоне Проводника
у иконки были бы тёмные уголки от фона логотипа. Маска рисуется крупнее и
усредняется — так край получается гладким, а не лесенкой.

**Рисует каждый размер отдельно** усреднением по площади, а не растягиванием.
На 16 пикселях, где иконку видят чаще всего, разница заметна сразу.

Pillow здесь намеренно нет: он тянется в сборку и весит больше всего остального.
Чтение и запись PNG — в соседнем `pngtool.py`.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pngtool

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(__file__).resolve().parent / "icon-source.png"
TARGET = ROOT / "rbmate" / "assets" / "rbmate.ico"

SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]

# Квадрат с иконкой внутри логотипа: слева, сверху, справа, снизу.
CROP = (273, 196, 751, 680)

# Скругление углов в долях стороны. Подобрано по самой картинке.
CORNER = 0.24

# На сколько маска заходит внутрь квадрата. У исходника мягкий край со свечением;
# без этого отступа по контуру осталась бы тёмная кайма от фона логотипа.
INSET = 0.012

# Сглаживание края: маска считается во столько раз крупнее и усредняется.
SS = 4


def box_weights(src: int, dst: int) -> np.ndarray:
    """Матрица усреднения по площади: строка на каждый пиксель результата.

    Каждый пиксель результата — среднее по своему куску исходника, включая
    неполные пиксели по краям куска. Это то же самое, что делает «уменьшить
    изображение» в редакторе, только без библиотеки.
    """
    weights = np.zeros((dst, src), dtype=np.float64)
    step = src / dst
    for i in range(dst):
        left, right = i * step, (i + 1) * step
        first, last = int(np.floor(left)), int(np.ceil(right))
        for j in range(first, min(last, src)):
            weights[i, j] = min(right, j + 1) - max(left, j)
    return weights / step


def resize(image: np.ndarray, size: int) -> np.ndarray:
    height, width = image.shape[:2]
    wy, wx = box_weights(height, size), box_weights(width, size)
    channels = [wy @ image[:, :, c].astype(np.float64) @ wx.T
                for c in range(image.shape[2])]
    return np.stack(channels, axis=2)


def corner_mask(size: int) -> np.ndarray:
    """Прозрачность: 1 внутри скруглённого квадрата, 0 снаружи, плавно по краю."""
    px = size * SS
    line = (np.arange(px) + 0.5) / px
    x, y = np.meshgrid(line, line)
    half = 0.5 - INSET
    radius = CORNER
    dx = np.maximum(np.abs(x - 0.5) - (half - radius), 0.0)
    dy = np.maximum(np.abs(y - 0.5) - (half - radius), 0.0)
    inside = np.hypot(dx, dy) <= radius
    solid = (np.abs(x - 0.5) <= half) & (np.abs(y - 0.5) <= half)
    hard = (inside & solid).astype(np.float64)
    return hard.reshape(size, SS, size, SS).mean(axis=(1, 3))


def build() -> None:
    if not SOURCE.is_file():
        raise SystemExit(f"нет исходной картинки: {SOURCE}")

    print(f"Читаю {SOURCE.name}...")
    source = pngtool.decode(SOURCE.read_bytes())
    left, top, right, bottom = CROP
    square = source[top:bottom, left:right, :3]
    print(f"Вырезал квадрат {square.shape[1]}x{square.shape[0]}")

    frames = []
    for size in SIZES:
        colour = np.clip(np.rint(resize(square, size)), 0, 255).astype(np.uint8)
        alpha = np.clip(np.rint(corner_mask(size) * 255.0), 0, 255).astype(np.uint8)
        rgba = np.concatenate([colour, alpha[:, :, None]], axis=2)
        # Крупные кадры сжимаем в PNG: несжатыми они дают файл на сотни килобайт.
        # Мелкие оставляем DIB — их так ждёт любая версия Windows.
        blob = pngtool.encode(rgba) if size >= 128 else as_bmp(rgba)
        frames.append((size, blob))
        print(f"  {size:>3}x{size:<3} {len(blob):>7} байт")

    write_ico(frames)


def as_bmp(rgba: np.ndarray) -> bytes:
    """Кадр в формате DIB: строки снизу вверх, порядок каналов BGRA.

    Высота в заголовке удвоена — этого требует формат ICO: следом за картинкой
    полагается маска прозрачности. Сама маска нулевая, прозрачность берётся из
    альфа-канала.
    """
    size = rgba.shape[0]
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                         size * size * 4, 0, 0, 0, 0)
    flipped = rgba[::-1]
    bgra = flipped[:, :, [2, 1, 0, 3]]
    mask_stride = ((size + 31) // 32) * 4
    return header + bgra.tobytes() + bytes(mask_stride * size)


def write_ico(frames: list[tuple[int, bytes]]) -> None:
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    directory = b""
    for size, blob in frames:
        # 256 записывается нулём: в заголовке под размер отведён один байт.
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0,
                                 1, 32, len(blob), offset)
        offset += len(blob)

    TARGET.write_bytes(header + directory + b"".join(blob for _, blob in frames))
    print(f"\nГотово: {TARGET}")
    print(f"Размер: {TARGET.stat().st_size / 1024:.0f} КБ")


if __name__ == "__main__":
    build()
