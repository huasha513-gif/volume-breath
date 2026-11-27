"""图占多少 token 按尺寸算: 从 base64 开头读宽高(PNG/JPEG/GIF/WebP, 不用 PIL), 宽高各取整到 PATCH 像素的格子, 一格一个 token, 另加头尾 2 个.
读不出尺寸给 None, 调用方退回固定数. 格子大小跟模型有关(PATCH 可改)."""
import base64
import struct

PATCH = 32
FALLBACK = 1500


def _dims(b: bytes):
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    if b[:6] in (b"GIF87a", b"GIF89a") and len(b) >= 10:
        return struct.unpack("<HH", b[6:10])
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP" and len(b) >= 30:
        k = b[12:16]
        if k == b"VP8 ":
            w, h = struct.unpack("<HH", b[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if k == b"VP8L":
            n = int.from_bytes(b[21:25], "little")
            return (n & 0x3FFF) + 1, ((n >> 14) & 0x3FFF) + 1
        if k == b"VP8X":
            return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
        return None
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m == 0xFF:
                i += 1
                continue
            if 0xD0 <= m <= 0xD9 or m == 0x01:
                i += 2
                continue
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    return None


def dims_b64(data):
    """base64 字串 → (宽, 高) 或 None。先解开头一小段, JPEG 的尺寸在后面(前面有大段 EXIF)再整张解。"""
    if not isinstance(data, str) or not data:
        return None
    if data.startswith("data:"):
        data = data.partition(",")[2]
    for n in (4096, 262144, None):
        try:
            chunk = data if n is None else data[:n]
            b = base64.b64decode(chunk[:len(chunk) - len(chunk) % 4], validate=False)
        except (ValueError, TypeError):
            return None
        try:
            d = _dims(b)
        except struct.error:
            d = None
        if d and d[0] > 0 and d[1] > 0:
            return d
        if n is None or len(data) <= n:
            return None
    return None


def tokens_of_dims(w: int, h: int) -> int:
    return max(1, round(w / PATCH)) * max(1, round(h / PATCH)) + 2


def block_tokens(b: dict, fallback: int = FALLBACK) -> int:
    """一个 image / image_url 块占多少 token; 读不出尺寸给 fallback。"""
    src = b.get("source") if isinstance(b.get("source"), dict) else None
    data = src.get("data") if src else None
    if data is None:
        u = b.get("image_url")
        data = u.get("url") if isinstance(u, dict) else u
    d = dims_b64(data)
    return tokens_of_dims(*d) if d else fallback
