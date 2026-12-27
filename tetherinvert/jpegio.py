"""8-bit JPEG output of a print, for sharing: sRGB, with its colour profile and metadata.

A print's JPEG is the print made from the same pixels: at most `edge` px on its long side (0: full
size), its colour converted from the roll's primaries to sRGB, as most programs that show a JPEG
take it to be (a ProPhoto JPEG looks flat and dull wherever it is not read by its profile), and
compressed at `quality` with full colour resolution (4:4:4), as film grain has colour.

It carries the same profile kind as the TIFFs (tiffio.py, gamma 2.2, here with sRGB primaries) and
the print's XMP packet in its own segments. Changing the metadata later replaces only the XMP
segment: the picture is not compressed again.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .tiffio import PRIMARIES, gray_profile, rgb_profile

GAMMA = 2.2  # the prints' tone curve, which the JPEG keeps
XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\0"
ICC_HEADER = b"ICC_PROFILE\0"
SEGMENT_MAX = 65533  # bytes of data in one segment, after its two length bytes


def _to_srgb(primaries: str) -> np.ndarray:
    """The matrix from linear RGB in `primaries` to linear sRGB, both by their D50 colorants. Each
    row sums to 1, so a neutral stays exactly neutral: the colorants are rounded to four places."""
    columns = lambda name: np.array(PRIMARIES[name], dtype=np.float64).T  # noqa: E731
    matrix = np.linalg.inv(columns("srgb")) @ columns(primaries)
    return matrix / matrix.sum(axis=1, keepdims=True)


def pixels(values: np.ndarray, primaries: str, edge: int = 0) -> np.ndarray:
    """A print's pixels (float 0..1 in `primaries`, gamma 2.2; (h, w, 3) or (h, w) for black and
    white) as the JPEG holds them: uint8 sRGB, at most `edge` px on the long side (0: as they are).
    Colours outside sRGB are clipped."""
    image = np.asarray(values, dtype=np.float32)
    long_side = max(image.shape[:2])
    if edge and long_side > edge:
        scale = edge / long_side
        size = (max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale)))
        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    if image.ndim == 3 and primaries != "srgb":
        linear = np.clip(image, 0, 1) ** GAMMA
        image = np.clip(linear @ _to_srgb(primaries).T.astype(np.float32), 0, 1) ** (1 / GAMMA)
    return (np.clip(image, 0, 1) * 255 + 0.5).astype(np.uint8)


def _segment(marker: int, data: bytes) -> bytes:
    if len(data) > SEGMENT_MAX:
        raise ValueError(f"{len(data)} bytes do not fit into one JPEG segment")
    return bytes([0xFF, marker]) + (len(data) + 2).to_bytes(2, "big") + data


def _segments(data: bytes) -> tuple[list[tuple[int, bytes]], bytes]:
    """A JPEG's segments before its picture, as (marker, the segment's bytes), and the rest from
    the start of scan on."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    found, at = [], 2
    while at < len(data):
        if data[at] != 0xFF:
            raise ValueError("a damaged JPEG")
        marker = data[at + 1]
        if marker == 0xDA:  # start of scan: the compressed picture follows, up to the end
            return found, data[at:]
        end = at + 2 + int.from_bytes(data[at + 2 : at + 4], "big")
        found.append((marker, data[at:end]))
        at = end
    raise ValueError("a JPEG without a picture")


def _is_xmp(marker: int, segment: bytes) -> bool:
    return marker == 0xE1 and segment[4:].startswith(XMP_HEADER)


def _assemble(found: list[tuple[int, bytes]], rest: bytes, extra: list[bytes]) -> bytes:
    """The JPEG again, with `extra` segments after JFIF's (APP0), which has to come first."""
    head = [segment for marker, segment in found if marker == 0xE0]
    tail = [segment for marker, segment in found if marker != 0xE0]
    return b"\xff\xd8" + b"".join(head + extra + tail) + rest


def _replace(path: Path, data: bytes) -> None:
    """Write `data` as `path` by a rename, so a .jpg is never half-written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(data)
    partial.replace(path)


def write_jpeg(path: Path, image: np.ndarray, quality: int, xmp: Optional[str] = None) -> None:
    """Write uint8 sRGB (H x W x 3) or grayscale (H x W) at `quality` (1-100), with its colour
    profile and `xmp` as its XMP packet."""
    if image.dtype != np.uint8:
        raise ValueError("write_jpeg expects uint8")
    gray = image.ndim == 2
    options = [cv2.IMWRITE_JPEG_QUALITY, int(quality), cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
    ok, encoded = cv2.imencode(".jpg", image if gray else np.ascontiguousarray(image[..., ::-1]), options)  # OpenCV takes BGR
    if not ok:
        raise ValueError(f"{Path(path).name} could not be compressed")
    profile = gray_profile(GAMMA) if gray else rgb_profile(GAMMA, "srgb")
    extra = [_segment(0xE2, ICC_HEADER + bytes([1, 1]) + profile)]
    if xmp:
        extra.insert(0, _segment(0xE1, XMP_HEADER + xmp.encode()))
    found, rest = _segments(encoded.tobytes())
    _replace(Path(path), _assemble(found, rest, extra))


def read_xmp(path: Path) -> Optional[str]:
    """A JPEG's XMP packet, or None."""
    found, _rest = _segments(Path(path).read_bytes())
    for marker, segment in found:
        if _is_xmp(marker, segment):
            return segment[4 + len(XMP_HEADER) :].decode("utf-8")
    return None


def set_xmp(path: Path, xmp: str) -> None:
    """Replace a JPEG's XMP packet; the compressed picture and every other segment stay as they are."""
    path = Path(path)
    found, rest = _segments(path.read_bytes())
    kept = [(marker, segment) for marker, segment in found if not _is_xmp(marker, segment)]
    _replace(path, _assemble(kept, rest, [_segment(0xE1, XMP_HEADER + xmp.encode())]))
