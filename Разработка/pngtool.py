"""Чтение и запись PNG без сторонних библиотек.

Нужно, чтобы собирать иконку из присланной картинки. Pillow в проекте нет
намеренно: он тянется в сборку и весит больше, чем всё остальное вместе.

Умеет ровно столько, сколько нужно: 8 бит на канал, цвет RGB или RGBA, без
чересстрочности и без палитры. Этого хватает для картинок из редакторов.
"""

from __future__ import annotations

import struct
import zlib

import numpy as np


def decode(blob: bytes) -> np.ndarray:
    """PNG -> массив (высота, ширина, 4) из чисел 0..255."""
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("это не PNG")

    pos = 8
    header = None
    data = bytearray()
    while pos < len(blob):
        size, tag = struct.unpack_from(">I4s", blob, pos)
        body = blob[pos + 8:pos + 8 + size]
        pos += 12 + size
        if tag == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            data += body
        elif tag == b"IEND":
            break
    if header is None:
        raise ValueError("в файле нет заголовка IHDR")

    width, height, depth, colour, compression, filt, interlace = header
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError(
            f"поддерживаются только обычные 8-битные RGB и RGBA "
            f"(здесь глубина {depth}, тип {colour}, чересстрочность {interlace})")

    channels = 3 if colour == 2 else 4
    raw = zlib.decompress(bytes(data))
    stride = width * channels
    out = np.zeros((height, stride), dtype=np.uint8)

    prev = np.zeros(stride, dtype=np.int16)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = np.frombuffer(raw, dtype=np.uint8, count=stride,
                             offset=start + 1).astype(np.int16)
        if kind == 0:
            cur = line
        elif kind == 2:
            cur = (line + prev) & 0xFF
        else:
            cur = _unfilter_serial(kind, line, prev, channels)
        out[y] = cur.astype(np.uint8)
        prev = cur.astype(np.int16)

    pixels = out.reshape(height, width, channels)
    if channels == 3:
        alpha = np.full((height, width, 1), 255, dtype=np.uint8)
        pixels = np.concatenate([pixels, alpha], axis=2)
    return pixels


def _unfilter_serial(kind: int, line: np.ndarray, prev: np.ndarray,
                     channels: int) -> np.ndarray:
    """Фильтры Sub, Average и Paeth: каждый байт зависит от предыдущего.

    Векторизовать нельзя — это цепочка. Поэтому обычный цикл; на картинке в
    тысячу пикселей он отрабатывает за пару секунд, и это делается один раз.
    """
    cur = np.zeros(line.shape[0], dtype=np.int16)
    for i in range(line.shape[0]):
        left = int(cur[i - channels]) if i >= channels else 0
        up = int(prev[i])
        upleft = int(prev[i - channels]) if i >= channels else 0
        if kind == 1:
            add = left
        elif kind == 3:
            add = (left + up) // 2
        elif kind == 4:
            guess = left + up - upleft
            dl, du, dul = abs(guess - left), abs(guess - up), abs(guess - upleft)
            add = left if (dl <= du and dl <= dul) else (up if du <= dul else upleft)
        else:
            raise ValueError(f"неизвестный фильтр строки: {kind}")
        cur[i] = (int(line[i]) + add) & 0xFF
    return cur


def encode(pixels: np.ndarray) -> bytes:
    """Массив (высота, ширина, 4) -> байты PNG."""
    height, width = pixels.shape[:2]
    body = np.zeros((height, width * 4 + 1), dtype=np.uint8)
    body[:, 1:] = pixels.reshape(height, width * 4)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        head = tag + payload
        return struct.pack(">I", len(payload)) + head + struct.pack(">I", zlib.crc32(head))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(body.tobytes(), 9))
            + chunk(b"IEND", b""))
