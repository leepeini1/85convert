from __future__ import annotations

import array
import sys
from dataclasses import dataclass
from pathlib import Path

_NATIVE_BIG = sys.byteorder == "big"


@dataclass(frozen=True)
class PgmGeoid:
    width: int
    height_px: int
    maxval: int
    offset: float
    scale: float
    values: array.array[int]

    def _raw_pixel(self, index: int) -> int:
        return self.values[index]

    def pixel_value(self, col: int, row: int) -> int:
        col = max(0, min(self.width - 1, col))
        row = max(0, min(self.height_px - 1, row))
        return self.values[row * self.width + col]

    def geoid_value_at_grid(self, col: int, row: int) -> float:
        return self.offset + self.scale * self.pixel_value(col, row)

    def height(self, lon: float, lat: float) -> float:
        if self.width < 2 or self.height_px < 2:
            raise ValueError("PGM 格网尺寸过小")
        lon = lon % 360.0
        lat = max(-90.0, min(90.0, lat))
        x = lon / 360.0 * (self.width - 1)
        y = (90.0 - lat) / 180.0 * (self.height_px - 1)
        x0 = int(x)
        y0 = int(y)
        x1 = (x0 + 1) % self.width
        y1 = min(y0 + 1, self.height_px - 1)
        tx = x - x0
        ty = y - y0
        w = self.width
        base0 = y0 * w
        base1 = y1 * w
        offset = self.offset
        scale = self.scale
        v00 = offset + scale * self._raw_pixel(base0 + x0)
        v10 = offset + scale * self._raw_pixel(base0 + x1)
        v01 = offset + scale * self._raw_pixel(base1 + x0)
        v11 = offset + scale * self._raw_pixel(base1 + x1)
        return (
            (1 - tx) * (1 - ty) * v00
            + tx * (1 - ty) * v10
            + (1 - tx) * ty * v01
            + tx * ty * v11
        )


def _read_token(data: bytes, pos: int) -> tuple[bytes, int, list[str]]:
    comments: list[str] = []
    n = len(data)
    while pos < n:
        if data[pos:pos + 1] in b" \t\r\n":
            pos += 1
            continue
        if data[pos:pos + 1] == b"#":
            end = data.find(b"\n", pos)
            if end == -1:
                end = n
            comments.append(data[pos + 1:end].decode("utf-8", errors="ignore").strip())
            pos = end + 1
            continue
        break
    start = pos
    while pos < n and data[pos:pos + 1] not in b" \t\r\n#":
        pos += 1
    return data[start:pos], pos, comments


def read_pgm_geoid(path: str | Path) -> PgmGeoid:
    p = Path(path)
    size = p.stat().st_size
    if size < 16:
        raise ValueError("PGM 文件太小")

    with p.open("rb") as fh:
        header_bytes = fh.read(4096)

    pos = 0
    comments: list[str] = []
    magic, pos, c = _read_token(header_bytes, pos)
    comments.extend(c)
    if magic not in {b"P2", b"P5"}:
        raise ValueError("PGM 文件必须是 P2(ASCII) 或 P5(二进制) 格式")

    w_token, pos, c = _read_token(header_bytes, pos)
    comments.extend(c)
    h_token, pos, c = _read_token(header_bytes, pos)
    comments.extend(c)
    max_token, pos, c = _read_token(header_bytes, pos)
    comments.extend(c)

    width = int(w_token)
    height_px = int(h_token)
    maxval = int(max_token)
    count = width * height_px

    offset = 0.0
    scale = 1.0
    for line in comments:
        parts = line.replace(":", " ").split()
        if len(parts) >= 2 and parts[0].lower() == "offset":
            offset = float(parts[1])
        elif len(parts) >= 2 and parts[0].lower() == "scale":
            scale = float(parts[1])

    if magic == b"P2":
        data = p.read_bytes()
        # re-scan to data region
        data_pos = 0
        while data_pos < len(data) and data[data_pos:data_pos + 1] in b" \t\r\n":
            data_pos += 1
        # skip magic
        while data_pos < len(data) and data[data_pos:data_pos + 1] not in b" \t\r\n#":
            data_pos += 1
        for _ in range(3):
            while data_pos < len(data) and data[data_pos:data_pos + 1] in b" \t\r\n#":
                if data[data_pos:data_pos + 1] == b"#":
                    end = data.find(b"\n", data_pos)
                    data_pos = (end + 1) if end != -1 else len(data)
                else:
                    data_pos += 1
            while data_pos < len(data) and data[data_pos:data_pos + 1] not in b" \t\r\n#":
                data_pos += 1
        vals = array.array("H")
        while len(vals) < count:
            tok, data_pos, _ = _read_token(data, data_pos)
            if not tok:
                break
            vals.append(int(tok))
    else:
        # P5 binary: find data offset by scanning header
        data_offset = pos
        while data_offset < len(header_bytes) and header_bytes[data_offset:data_offset + 1] in b" \t\r\n":
            data_offset += 1
        # The pixel data starts right after the single whitespace after maxval.
        # But we may have hit the end of header_bytes; scan for the exact byte using the file.
        # Use the full file as bytes for simple access.
        data = p.read_bytes()
        data_offset = 0
        # fast-forward past magic, width, height, maxval tokens
        for _ in range(4):
            while data_offset < len(data) and data[data_offset:data_offset + 1] in b" \t\r\n#":
                if data[data_offset:data_offset + 1] == b"#":
                    end = data.find(b"\n", data_offset)
                    data_offset = (end + 1) if end != -1 else len(data)
                else:
                    data_offset += 1
            while data_offset < len(data) and data[data_offset:data_offset + 1] not in b" \t\r\n#":
                data_offset += 1
        # skip one whitespace character after maxval (PGM spec)
        if data_offset < len(data):
            data_offset += 1

        if maxval < 256:
            raw = data[data_offset:data_offset + count]
            vals = array.array("B", raw)
        else:
            raw = data[data_offset:data_offset + count * 2]
            if len(raw) < count * 2:
                raise ValueError("PGM 二进制数据长度不足")
            vals = array.array("H", raw)
            if not _NATIVE_BIG:
                vals.byteswap()

    if len(vals) != count:
        raise ValueError(f"PGM 像素数量不正确，应为 {count}，实际 {len(vals)}")
    return PgmGeoid(width, height_px, maxval, offset, scale, vals)
