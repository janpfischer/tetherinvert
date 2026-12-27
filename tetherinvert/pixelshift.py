"""Pixel shift: an exposure taken as a set of shots, the sensor moved by a pixel between them.

Four shots one pixel apart read every point of the film through a red, a blue and two green
photosites, so no colour has to be interpolated: under the red LED every pixel has its own red,
where one shot has it at a quarter of them. Sixteen are four such sets, each half a pixel from the
others: every set gives the picture in full colour, and the four together fill a grid twice as fine
in each direction. The camera's own menu switches Pixel Shift on, and a release then brings the
whole set (camera.capture_set).

A set is checked as soon as it is in (`check`): a set that moved is shot again, never aligned,
since aligning interpolates. A still one is merged at capture into one RAW (`merge`, `write`), and
its shots are deleted (docs/adr/0001): a DNG without a mosaic (LinearRaw) holding only the colours
its exposure is for, the red plane for the red exposure, all three for white light.

raw.decode_linear reads the merged RAW on exactly the scale of the camera's own, so calibration's
single shots and pixel-shift scans share one: the counts are stored with the black level taken
off and BlackLevel 0 (LibRaw takes a LinearRaw DNG's black level off twice), and WhiteLevel is the
sensor's ceiling above black, which decode_linear makes full scale.

Where each shot's photosites lie over the film (OFFSETS) is the placement cNEFX uses for the Nikon
Z bodies with Pixel Shift (https://github.com/ChrAlpha/cNEFX, MIT). `check` measures it on every
set, so a camera that steps another way is refused, not merged wrong.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import tifffile

from .raw import LINEAR_RAW, RawError, ceiling, explain

SIZES = (4, 16)  # the set sizes offered: 4 every pixel its own colours, 16 also twice the pixels each way
_STEPS = ((0, 0), (1, 0), (1, 1), (0, 1))  # a pixel apart: every pixel under a red, two green and a blue photosite
# Per set size, per shot in shooting order: where the sensor sits, (x, y) in pixels from the first
# shot's place. Photosite (y, x) of a shot sees the film where photosite (y + y0, x + x0) of the first does.
OFFSETS = {
    4: _STEPS,
    16: tuple((x + half_x / 2, y + half_y / 2) for half_x, half_y in _STEPS for x, y in _STEPS),  # four sets, half a pixel apart
}
STEP_LIMIT = 0.3  # px: a shot's picture further than this from where its offset puts it means the film or the camera moved
# The same for 16 shots: on a Zf, still 16-shot sets measured just over 0.15 px off, three times alike, in blue: the
# camera's steps are not exactly where they should be, or the measurement is that far out on film; neither is movement.
LIGHT_LIMIT = 0.02  # a shot this much brighter or darker than the first: the light changed during the set
MIN_PEAK = 0.3  # below this, no detail to measure a step on: film correlates at 0.8 and more, a frame without detail at 0.02
CHECK_SIZE = 1024  # the square measured of each shot's quarter-size plane, from the middle of the picture area
TILE = 256  # lossless JPEG in tiles: LibRaw reads a compressed LinearRaw DNG only in tiles


class PixelShiftError(RuntimeError):
    """A set that cannot be merged: no mosaic, shots of different sizes, a set size without a placement."""


@dataclass
class Shot:
    """One shot of a set, as the merge needs it."""

    counts: np.ndarray  # the photosites' counts above black, uint16, the visible area
    cfa: np.ndarray  # 2 x 2: the colour (0 R, 1 G, 2 B) of the photosites at even and odd rows and columns
    top: int  # the sensor's ceiling above black: decode_linear's full scale for the camera's own RAW


def read(path: Path | str) -> Shot:
    """One shot's mosaic, the black level taken off each photosite."""
    import rawpy

    try:
        with rawpy.imread(str(path)) as raw:
            mosaic = raw.raw_image_visible
            letters = raw.color_desc.decode("ascii", "ignore")
            if raw.raw_pattern is None or raw.raw_pattern.shape != (2, 2) or mosaic.ndim != 2 or set(letters) - set("RGB"):
                raise PixelShiftError(f"{Path(path).name} is not a red, green and blue Bayer mosaic, which pixel shift needs")
            sites = raw.raw_colors_visible[:2, :2]
            cfa = np.array([["RGB".index(letters[index]) for index in row] for row in sites])
            blacks = [int(level) for level in (raw.black_level_per_channel or [0, 0, 0, 0])]
            black = np.array([[blacks[index] for index in row] for row in sites], np.int32)
            top = ceiling(raw) - min(blacks)  # as decode_linear scales the camera's own RAW
            counts = mosaic.astype(np.int32)
    except rawpy.LibRawError as exc:
        raise RawError(explain(path, exc.args[0] if exc.args else exc)) from exc
    height, width = counts.shape
    counts -= np.tile(black, ((height + 1) // 2, (width + 1) // 2))[:height, :width]
    return Shot(np.clip(counts, 0, None).astype(np.uint16), cfa, top)


def read_set(paths: list[Path]) -> list[Shot]:
    with ThreadPoolExecutor(min(4, len(paths))) as pool:  # the decoder releases the interpreter lock
        return list(pool.map(read, paths))


def scale(size: int) -> int:
    """How many times finer than the sensor's a set of `size` shots fills the picture, each way."""
    return 2 if any(x % 1 or y % 1 for x, y in OFFSETS[size]) else 1


def offsets(shots: list[Shot]) -> tuple[tuple[float, float], ...]:
    """Where each shot's sensor sat; refuses a set that cannot be one."""
    if len(shots) not in OFFSETS:
        raise PixelShiftError(f"a set of {len(shots)} shots cannot be merged: TetherInvert merges sets of {', '.join(map(str, OFFSETS))}")
    first = shots[0]
    if any(shot.counts.shape != first.counts.shape or not np.array_equal(shot.cfa, first.cfa) for shot in shots):
        raise PixelShiftError("the shots of a set differ in size or mosaic: they are not one set")
    return OFFSETS[len(shots)]


def merge(shots: list[Shot], channels: tuple[int, ...]) -> np.ndarray:
    """The set as one exposure of `channels` (0 R, 1 G, 2 B): at every pixel each colour from the
    shot whose photosite of that colour lay over it, green the mean of its two (rounded down, as
    cNEFX and NX Studio). (H, W) for one channel, (H, W, 3) for three; a set half a pixel apart
    (16 shots) fills (2H, 2W), each of its four whole-pixel sets every other pixel, as cNEFX does.
    Nothing is interpolated; the one-pixel border the sensor moved off takes the photosite of the
    same colour two further in."""
    steps = offsets(shots)
    times = scale(len(shots))
    sets: dict[tuple[int, int], list[tuple[Shot, tuple[int, int]]]] = {}  # by its half-pixel place: its shots and their whole steps
    for shot, (x, y) in zip(shots, steps, strict=True):
        sets.setdefault((round(x % 1 * times), round(y % 1 * times)), []).append((shot, (int(x // 1), int(y // 1))))
    height, width = shots[0].counts.shape
    merged = np.zeros((height * times, width * times) + ((len(channels),) if len(channels) > 1 else ()), np.uint16)
    for (x, y), members in sets.items():
        merged[y::times, x::times] = _full_colour(members, channels)
    return merged


def _full_colour(members: list[tuple[Shot, tuple[int, int]]], channels: tuple[int, ...]) -> np.ndarray:
    """Four shots a whole pixel apart as one picture in `channels`, at the sensor's resolution."""
    if sorted(step for _shot, step in members) != sorted(_STEPS):
        raise PixelShiftError("a set's shots do not cover the four places a pixel apart")
    height, width = members[0][0].counts.shape
    planes = {channel: np.zeros((height, width), np.uint32 if channel == 1 else np.uint16) for channel in channels}
    for shot, (dx, dy) in members:
        # Two rows and columns in front, copies of the first two: of the same colours as the ones the sensor moved off.
        counts = np.concatenate([shot.counts[:, :2], shot.counts], axis=1)
        counts = np.concatenate([counts[:2], counts], axis=0)
        for row in (0, 1):
            for column in (0, 1):
                # Pixel (y, x) of the picture lay under this shot's photosite (y - dy, x - dx).
                colour = int(shot.cfa[(row - dy) % 2, (column - dx) % 2])
                if colour in planes:
                    target = planes[colour][row::2, column::2]
                    target += counts[row - dy + 2 :: 2, column - dx + 2 :: 2][: target.shape[0], : target.shape[1]]
    if 1 in planes:
        planes[1] = (planes[1] >> 1).astype(np.uint16)  # every pixel had two green photosites over it
    stacked = [planes[channel] for channel in channels]
    return stacked[0] if len(stacked) == 1 else np.stack(stacked, axis=-1)


@dataclass(frozen=True)
class Steadiness:
    """How still a set was: its shots measured against the first."""

    within: float  # px: the furthest a shot's picture lay from where its offset puts it, among its four a pixel apart (0: not measured)
    light: float  # the largest brightness difference to the first shot, as a fraction (+0.01: 1 % brighter)
    measured: bool  # False: too little detail to measure where every shot lay; the light is checked all the same
    between: float = 0.0  # px: the same for every four against the first four, of a set of 16
    fours: int = 1  # how many sets of four a pixel apart there were

    @property
    def moved(self) -> float:
        return max(self.within, self.between)

    @property
    def still(self) -> bool:
        return self.moved <= STEP_LIMIT and abs(self.light) <= LIGHT_LIMIT

    def describe(self) -> str:
        where = f" (within each four {self.within:.2f} px, the fours against each other {self.between:.2f} px)" if self.fours > 1 else ""
        if self.moved > STEP_LIMIT:
            place = f"a shot lay {self.moved:.2f} px from its place{where}"
        elif self.measured:
            place = f"the shots lay within {self.moved:.2f} px of their places{where}"
        else:
            place = "too little detail to measure where every shot lay"
        if abs(self.light) > LIGHT_LIMIT:
            return f"{place}, a shot was {abs(self.light):.1%} {'brighter' if self.light > 0 else 'darker'} than the first"
        return f"{place}, the light steady within {abs(self.light):.1%}"


def check(shots: list[Shot], colour: int, area) -> Steadiness:
    """How still the set was, measured inside `area` (anything with `pixels(width, height)`) on the
    exposure's own `colour`, which is well exposed. Within each four shots a pixel apart, every shot
    against the first of them, on the quarter-size planes of their photosites of that colour; for 16
    shots, every four together, in full colour at the sensor's resolution, against the first four:
    on a quarter-size plane a half-pixel step is lost in its aliasing. And every shot's brightness
    against the first's, over the whole frame: in a part of it, a step moves the dark holder and
    the bright rebate across the part's edge, which looks like a change of the light."""
    steps = offsets(shots)
    row, column = next((r, c) for r in (0, 1) for c in (0, 1) if shots[0].cfa[r, c] == colour)
    planes = [_middle(shot.counts[row::2, column::2], area).astype(np.float32) for shot in shots]  # the same photosites in every shot
    brightness = [float(shot.counts[row::2, column::2].mean()) for shot in shots]
    light = max((value / max(brightness[0], 1.0) - 1.0 for value in brightness[1:]), key=abs)
    within: list[tuple[float, float, float]] = []
    pictures = []
    for start in range(0, len(shots), 4):  # a quarter-size plane's pixel is two of the sensor's
        first = steps[start]
        for plane, (dx, dy) in zip(planes[start + 1 : start + 4], steps[start + 1 : start + 4], strict=True):
            sx, sy, peak = _movement(planes[start], plane, ((dx - first[0]) / 2, (dy - first[1]) / 2))
            within.append((2 * sx, 2 * sy, peak))
        if len(shots) > 4:
            members = [(shot, (int(x - first[0]), int(y - first[1]))) for shot, (x, y) in zip(shots[start : start + 4], steps[start : start + 4], strict=True)]
            pictures.append((first, _middle(_full_colour(members, (colour,)), area).astype(np.float32)))
    between = [_movement(pictures[0][1], picture, (x - pictures[0][0][0], y - pictures[0][0][1])) for (x, y), picture in pictures[1:]]
    measured = all(peak >= MIN_PEAK for _x, _y, peak in within + between)
    return Steadiness(_furthest(within), light, measured, _furthest(between), max(1, len(pictures)))


def _furthest(found: list[tuple[float, float, float]]) -> float:
    """The largest movement of those measured, in either direction; 0 for none."""
    return max((max(abs(x), abs(y)) for x, y, peak in found if peak >= MIN_PEAK), default=0.0)


def _movement(reference: np.ndarray, plane: np.ndarray, step: tuple[float, float]) -> tuple[float, float, float]:
    """How far `plane` lies from `reference` moved by `step` (x, y, in their own pixels): the movement
    alone, and the correlation peak. Measured from scratch, a fractional step comes out biased by as
    much as half a pixel itself; against the reference moved there, only the movement is left."""
    size = (reference.shape[1], reference.shape[0])
    still = cv2.warpAffine(reference, np.float32([[1, 0, -step[0]], [0, 1, -step[1]]]), size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    (sx, sy), peak = cv2.phaseCorrelate(_prepared(still), _prepared(plane), cv2.createHanningWindow(size, cv2.CV_32F))
    return sx, sy, peak


def _middle(plane: np.ndarray, area) -> np.ndarray:
    """The middle of `area` in a plane, at most CHECK_SIZE square; the whole plane when the area is a sliver."""
    x0, y0, x1, y1 = area.pixels(plane.shape[1], plane.shape[0])
    if min(x1 - x0, y1 - y0) < 64:
        x0, y0, x1, y1 = 0, 0, plane.shape[1], plane.shape[0]
    side_x, side_y = min(CHECK_SIZE, x1 - x0), min(CHECK_SIZE, y1 - y0)
    top, left = y0 + (y1 - y0 - side_y) // 2, x0 + (x1 - x0 - side_x) // 2
    return plane[top : top + side_y, left : left + side_x]


def _prepared(plane: np.ndarray) -> np.ndarray:
    """For measuring a step on: brightness evened out by the log (cubic overshoot below black clipped
    off), grain finer than the plane holds blurred away, and the light's slow falloff taken out, so a
    frame without detail correlates with nothing, rather than with itself at whatever step."""
    logged = np.log1p(np.clip(plane, 0, None))
    return cv2.GaussianBlur(logged, (0, 0), 1.0) - cv2.GaussianBlur(logged, (0, 0), 8.0)


def write(path: Path, planes: np.ndarray, top: int, camera: str, note: str) -> None:
    """The merged exposure as a DNG without a mosaic: `planes` (H, W) or (H, W, 3), counts above
    black, `top` the ceiling above black. Lossless JPEG in tiles, written whole, then put in place."""
    samples = 1 if planes.ndim == 2 else planes.shape[2]
    tags = [
        (50706, "B", 4, (1, 4, 0, 0), True),  # DNGVersion
        (50707, "B", 4, (1, 1, 0, 0), True),  # DNGBackwardVersion
        (50708, "s", 0, camera or "camera", True),  # UniqueCameraModel
        (50713, "H", 2, (1, 1), True),  # BlackLevelRepeatDim
        (50714, "H", samples, (0,) * samples, True),  # BlackLevel: taken off already
        (50717, "H", samples, (top,) * samples, True),  # WhiteLevel: the sensor's ceiling above black
    ]
    if samples == 3:  # what a DNG of three colours must carry; TetherInvert decodes in the camera's own colours, unbalanced
        tags += [
            (50721, "2i", 9, (1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1), True),  # ColorMatrix1: identity
            (50728, "2I", 3, (1, 1, 1, 1, 1, 1), True),  # AsShotNeutral
        ]
    tiled = min(planes.shape[:2]) >= TILE  # LibRaw misreads a picture smaller than one tile; no sensor's is
    packing = {"compression": "jpeg", "compressionargs": {"lossless": True}, "tile": (TILE, TILE)} if tiled else {}
    partial = path.with_name(path.name + ".part")
    tifffile.imwrite(
        partial, planes, photometric=LINEAR_RAW, planarconfig="contig" if samples == 3 else None, subfiletype=0, description=note,
        extratags=tags, metadata=None, **packing,
    )  # fmt: skip
    os.replace(partial, path)


class FirstShot:
    """The camera with its Pixel Shift on, for what takes single shots (a pixel-shift session's flat
    field): every release brings a whole set, and only its first shot is kept."""

    def __init__(self, camera, shots: int) -> None:
        self._camera, self._shots = camera, shots

    def capture(self, stem: Path, check: bool = True) -> Path:
        first, *others = self._camera.capture_set(stem, self._shots)
        for other in others:
            other.unlink(missing_ok=True)
        return first

    def __getattr__(self, name: str):
        return getattr(self._camera, name)
