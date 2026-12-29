"""From a linear scan of a negative to a flat positive.

Film density is logarithmic, so the work happens on log10 of the linear signal:

1. Find two points per channel: the film base (most light, scene black) and the densest part
   of the frame (least light, scene white).
2. Stretch each channel between its two points. This removes the orange mask and the
   different contrast of the three dye layers.
3. Invert and place the result with headroom at both ends:  out = LIFT + GAIN * (1 - value).
   Scene black lands at 0.10, scene white at 0.75. No contrast curve is applied; the image is
   meant to look flat.

The converted positive goes one step further, the step otherwise done by hand with a tone
curve per channel: its dark end is not the film base but the first tone the picture itself
holds (a third point, `thin`: where the negative is thinnest inside the picture area). That
tone becomes 0 in every channel. The light end stays at 0.75 or is taken up to WHITE_FULL.
Still no contrast curve.

The flat positive is the roll's master: every channel is a straight line of log density with
headroom at both ends, so the log density comes back from it exactly (`from_flat`). A print is
developed from it (`base_values`, then `develop`; development.py): a base (the flat or the converted positive, with or without its
white point; more can be added to BASES), the black and white handles, then the corrections of a
Fujifilm Frontier SP-3000's keys: density and colour steps, saturation, contrast (the SP-3000's
gradation) and tone, and last the grey handle. A density step is an exact shift of each channel's
values. With no corrections the print is the base.

The handles lie on a scale of density: 0 is the film base, 1 the frame's densest tone. Each base
puts black and white somewhere on it (`preset_handles`), and that is all that tells two bases apart
but for their colour balance, which Flat takes from the film base and Converted from the picture's
first tone, channel by channel. Moving a handle moves all channels alike, so it never changes the
balance. Black and white only stretch the picture evenly; grey, the midtones, bends it between
them (`bend`): the one curve there is, and only when it is moved.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

FULL = 65535
LIFT, GAIN = 0.10, 0.65
WHITE_FLAT = LIFT + GAIN  # where the flat positive puts scene white
WHITE_FULL = 0.98  # where the converted positive puts it when the white point is set too
GRID = 256  # the frame is metered on a block-median grid this many cells along its long edge
CLIP_PERCENT = 0.05  # ignored at each end of the metered values
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)

# Corrections. One colour key step in log density; the D step keeps the SP-3000's ratio of key
# step widths for negatives (C, M, Y 8; D 15). Fine steps on purpose: one D step is about 1/16 stop.
STEP_COLOUR = 0.01
STEP_DENSITY = STEP_COLOUR * 15 / 8
# Ranges. More reach than the SP-3000's (contrast there: Soft 3 .. Hard 2, saturation -9 .. +9):
# it corrects a print that already has a curve, these a flat or converted positive that has none.
# "grad" is contrast; the key keeps the SP-3000's name, which is also how roll.json stores it.
KEYS = {"d": (-80, 80), "c": (-80, 80), "m": (-80, 80), "y": (-80, 80), "grad": (-18, 18), "sat": (-24, 24)}
GRADATION_STEP = 1.1**0.5  # slope factor per contrast step: 0.42 .. 2.36 over the range
SATURATION_STEP = 0.04  # share of colour added or taken per saturation step: 0.04 .. 1.96 over the range
# SP-3000 Tone Adjustment: slope factor below and above the middle of the file's range (shadows, highlights).
TONES = {
    "standard": (1.0, 1.0),
    "all hard": (1.15, 1.15),
    "all soft": (0.87, 0.87),
    "highlight hard": (1.0, 1.2),
    "highlight soft": (1.0, 0.83),
    "shadow hard": (1.2, 1.0),
    "shadow soft": (0.83, 1.0),
}
# What a print is developed from, per frame, before its corrections; the first is the default.
# "converted" puts the picture's own first tone at black in every channel (the step otherwise done
# by hand per channel in Lightroom) and leaves white at 75 %; "converted white" takes the densest
# tone up to WHITE_FULL as well.
BASES = ("flat", "converted", "converted white")
_WHITES = {"converted": WHITE_FLAT, "converted white": WHITE_FULL}  # where each puts the densest tone
# The handles, kept with the corrections as how far each is from where the frame's base has it, in
# thousandths: black and white on the density scale, grey as a share of the way between them (from
# the middle). So corrections given to another frame go from that frame's own tones. + is to the right
# and denser (darker), as with D. They reach as far as the flat scan holds tones: its own black and white.
HANDLES = {"black": (-1540, 1540), "grey": (-450, 450), "white": (-1540, 1540)}
HANDLE_UNIT = 0.001
SCALE = (-LIFT / GAIN, (1 - LIFT) / GAIN)  # -0.154 .. 1.385
HANDLES_APART = 0.08  # white stays at least this far above black
NEUTRAL = {"d": 0, "c": 0, "m": 0, "y": 0, "grad": 0, "sat": 0, "tone": "standard", "black": 0, "grey": 0, "white": 0}


@dataclass(frozen=True)
class Bounds:
    """log10 signal per channel: of the film base, of the densest scene tone, and of the
    thinnest tone inside the picture (the picture's own black)."""

    base: tuple[float, float, float]
    dense: tuple[float, float, float]
    thin: tuple[float, float, float]

    def to_json(self) -> dict:
        return {"base": list(self.base), "dense": list(self.dense), "thin": list(self.thin)}

    @staticmethod
    def from_json(data: dict) -> "Bounds":
        return Bounds(tuple(data["base"]), tuple(data["dense"]), tuple(data["thin"]))


def to_log(image: np.ndarray) -> np.ndarray:
    """uint16 linear -> float32 log10 of the 0..1 signal."""
    return np.log10(np.clip(image.astype(np.float32) / FULL, 1e-6, None))


def luminance(image: np.ndarray) -> np.ndarray:
    """Collapse a linear RGB scan of black-and-white film to one channel."""
    return (image.astype(np.float32) @ LUMA).round().astype(np.uint16)


def _grid(log_image: np.ndarray, rect: Optional[Sequence[float]]) -> np.ndarray:
    """The metered area as a small block-median grid. Medians drop dust and scratches, and a
    fixed grid makes the measurement independent of resolution."""
    height, width = log_image.shape[:2]
    if rect is not None:
        x, y, w, h = rect
        x0, y0 = int(round(x * width)), int(round(y * height))
        x1, y1 = int(round((x + w) * width)), int(round((y + h) * height))
        log_image = log_image[max(y0, 0) : max(y1, y0 + 1), max(x0, 0) : max(x1, x0 + 1)]
        height, width = log_image.shape[:2]
    block = int(np.ceil(max(height, width) / GRID))
    if block <= 1 or height < block or width < block:
        return log_image.reshape(height, width, -1)
    rows, cols = height // block, width // block
    cells = log_image[: rows * block, : cols * block].reshape(rows, block, cols, block, -1)
    return np.median(cells, axis=(1, 3))


def measure(
    log_image: np.ndarray,
    rect: Optional[Sequence[float]] = None,
    base: Optional[Sequence[float]] = None,
    per_channel: bool = True,
) -> Bounds:
    """Find the points for one frame.

    rect         x, y, w, h in fractions: the picture area. Anything outside (holder, sprocket
                 holes) would skew the measurement.
    base         linear base signal per channel (0..65535) from the calibration. When given it
                 is the film base; otherwise the frame's own brightest tones are taken.
    per_channel  False keeps one density range for all channels: only the base is balanced and
                 the colour of the highlights is left as the film recorded it.
    """
    values = _grid(log_image, rect).reshape(-1, log_image.shape[-1] if log_image.ndim == 3 else 1)
    channels = values.shape[1]
    low, top = np.percentile(values, [CLIP_PERCENT, 100 - CLIP_PERCENT], axis=0)
    high = top
    if base is not None:
        high = np.log10(np.clip(np.asarray(base, np.float32)[:channels] / FULL, 1e-6, None))
    # The picture's own black. Without a picture area the brightest thing in the frame is the
    # holder's window or a sprocket hole, so the film base has to stand in.
    thin = top if rect is not None else high
    if not per_channel and channels == 3:
        low = high - float(np.mean(high - low))
        thin = high - float(np.mean(high - thin))
    low = np.minimum(low, high - 0.05)  # a blank frame must not divide by nothing
    thin = np.maximum(thin, low + 0.05)

    def three(values) -> tuple[float, float, float]:
        padded = [float(v) for v in values] + [float(values[0])] * (3 - channels)
        return padded[0], padded[1], padded[2]

    return Bounds(three(high), three(low), three(thin))


def pool(bounds: Sequence[Bounds]) -> Bounds:
    """One set of points for a whole roll: the median over its frames, so that all frames get
    the same stretch and match each other."""
    base = np.median([b.base for b in bounds], axis=0)
    dense = np.median([b.dense for b in bounds], axis=0)
    thin = np.median([b.thin for b in bounds], axis=0)
    return Bounds(tuple(float(v) for v in base), tuple(float(v) for v in dense), tuple(float(v) for v in thin))


def _ends(image: np.ndarray, *points: Sequence[float]) -> list:
    """Points per channel as the image needs them: an array for three channels, a number for one."""
    if image.ndim == 2:
        return [np.float32(point[0]) for point in points]
    return [np.asarray(point[: image.shape[-1]], np.float32) for point in points]


def _file(values: np.ndarray) -> np.ndarray:
    """0..1 floats as uint16, cut at both ends."""
    return (np.clip(values, 0.0, 1.0) * FULL + 0.5).astype(np.uint16)


def flat_values(log_image: np.ndarray, bounds: Bounds) -> np.ndarray:
    """Stretch, invert and place: 0..1 floats, tones past either end kept (below 0, above 1)."""
    base, dense = _ends(log_image, bounds.base, bounds.dense)
    value = (log_image - dense) / (base - dense)  # 0 = densest (scene white), 1 = base (scene black)
    return LIFT + GAIN * (1.0 - value)


def converted_values(log_image: np.ndarray, bounds: Bounds, white: float = WHITE_FLAT) -> np.ndarray:
    """Stretch each channel between the picture's own black and the densest tone, and invert:
    the first tone the picture holds becomes 0, scene white becomes `white`. Linear in between,
    like the flat positive. Floats, tones past either end kept."""
    thin, dense = _ends(log_image, bounds.thin, bounds.dense)
    return white * ((thin - log_image) / (thin - dense))  # 0 = thinnest in the picture (scene black), 1 = densest (scene white)


def flat_positive(log_image: np.ndarray, bounds: Bounds) -> np.ndarray:
    """The flat positive as its file has it. Returns uint16, same shape as the input."""
    return _file(flat_values(log_image, bounds))


def base_values(base: str, log_image: np.ndarray, bounds: Bounds) -> np.ndarray:
    """A base (BASES) as floats, uncut: `develop` cuts it, at its own black and white or where the
    handles have been moved to. One place decides, so the screen and the print cannot come to
    disagree about which is which."""
    if base == "flat":
        return flat_values(log_image, bounds)
    if base in _WHITES:
        return converted_values(log_image, bounds, _WHITES[base])
    raise ValueError(f"no base called {base!r}; one of {BASES}")


def from_flat(flat: np.ndarray, bounds: Bounds) -> np.ndarray:
    """A flat positive (uint16) written with `bounds`, back to log10 of the linear signal: exact
    within its headroom (15 % past the film base, 38 % past the densest tone)."""
    base, dense = _ends(flat, bounds.base, bounds.dense)
    value = np.float32(1.0) - (flat.astype(np.float32) * np.float32(1 / FULL) - np.float32(LIFT)) * np.float32(1 / GAIN)
    return dense + value * (base - dense)


def as_in_flat(log_image: np.ndarray, bounds: Bounds) -> np.ndarray:
    """Log density cut where the flat positive written with `bounds` is cut. The preview holds more;
    without this a handle moved far out would show tones the print, made from the flat file, has not."""
    base, dense = _ends(log_image, bounds.base, bounds.dense)
    return np.clip(log_image, base - np.float32(SCALE[1]) * (base - dense), base - np.float32(SCALE[0]) * (base - dense))


def clipped_share(image: np.ndarray, rect: Optional[Sequence[float]] = None) -> float:
    """Share of the metered area at the sensor ceiling. Clipped base cannot be recovered."""
    height, width = image.shape[:2]
    if rect is not None:
        x, y, w, h = rect
        image = image[int(y * height) : int((y + h) * height), int(x * width) : int((x + w) * width)]
    return float(np.mean(image >= 0.995 * FULL)) if image.size else 0.0


def adjustment(adjust: Optional[dict]) -> dict:
    """A frame's corrections, complete and within range. Missing means none."""
    full = {**NEUTRAL, **(adjust or {})}
    for key, (low, high) in {**KEYS, **HANDLES}.items():
        full[key] = int(min(max(int(full[key]), low), high))
    if full["tone"] not in TONES:
        full["tone"] = "standard"
    return {key: full[key] for key in NEUTRAL}


def corrected(adjust: Optional[dict]) -> bool:
    return adjustment(adjust) != NEUTRAL


@dataclass(frozen=True)
class Handles:
    """Where the handles are: black and white on the density scale, grey as a share of the way from
    black to white: that tone comes out in the middle."""

    black: float
    grey: float
    white: float

    def place(self, name: str) -> float:
        """A handle's place on the density scale."""
        return self.black + self.grey * (self.white - self.black) if name == "grey" else getattr(self, name)


def first_tone(bounds: Bounds) -> float:
    """Where the picture's first tone lies on the density scale, the channels' mean."""
    return sum((b - t) / (b - d) for b, d, t in zip(bounds.base, bounds.dense, bounds.thin or bounds.base, strict=True)) / 3


def preset_handles(base: str, bounds: Bounds) -> Handles:
    """Where a base has black and white; grey in the middle: a straight line."""
    if base == "flat":
        return Handles(SCALE[0], 0.5, SCALE[1])
    first = first_tone(bounds)
    return Handles(first, 0.5, first + (1 - first) / _WHITES[base])


def handles(base: str, bounds: Bounds, adjust: Optional[dict]) -> Handles:
    """Where a frame's handles are, with its corrections: on the scale and in order, also with
    corrections made on a frame whose tones lie elsewhere."""
    a, preset = adjustment(adjust), preset_handles(base, bounds)
    if not (a["black"] or a["white"]):
        return Handles(preset.black, 0.5 + a["grey"] * HANDLE_UNIT, preset.white)
    low, high = min(SCALE[0], preset.black), max(SCALE[1], preset.white)
    black = min(max(preset.black + a["black"] * HANDLE_UNIT, low), high - HANDLES_APART)
    white = min(max(preset.white + a["white"] * HANDLE_UNIT, black + HANDLES_APART), high)
    return Handles(black, 0.5 + a["grey"] * HANDLE_UNIT, white)


def place_handle(base: str, bounds: Bounds, adjust: Optional[dict], name: str, position: float) -> dict:
    """The corrections with one handle put at a place on the density scale, as near as it can go.
    The other two stay where they are; grey keeps its share of the way when black or white moves."""
    now, preset = handles(base, bounds, adjust), preset_handles(base, bounds)
    if name == "grey":
        offset = (position - now.black) / (now.white - now.black) - 0.5
    elif name == "black":
        offset = min(max(position, min(SCALE[0], preset.black)), now.white - HANDLES_APART) - preset.black
    else:
        offset = max(min(position, max(SCALE[1], preset.white)), now.black + HANDLES_APART) - preset.white
    return adjustment({**adjustment(adjust), name: round(offset / HANDLE_UNIT)})


def handles_moved(adjust: Optional[dict]) -> bool:
    return any(adjustment(adjust)[name] for name in HANDLES)


def on_scale(values: np.ndarray, base: str, bounds: Bounds) -> np.ndarray:
    """A base's values (`base_values`) on the density scale."""
    preset = preset_handles(base, bounds)
    return np.float32(preset.black) + values * np.float32(preset.white - preset.black)


def bend(values: np.ndarray, grey: float) -> np.ndarray:
    """The midtones: the value `grey` becomes 0.5; 0 and 1 stay exactly where they are. A smooth
    curve whose slope is finite at both ends (a power would tear the deepest shadows apart)."""
    c = np.float32(grey / (1 - grey))
    return values / (values + c * (1 - values))


def develop(values: np.ndarray, base: str, bounds: Bounds, adjust: Optional[dict]) -> np.ndarray:
    """A base (`base_values`) with a frame's corrections: cut at black and white, its own or where
    the handles are, then the keys (`edit`), then grey. Returns a new array, 0..1.

    A key's step of density stays one when the handles stretch the picture: `k` goes with it."""
    at, preset = handles(base, bounds, adjust), preset_handles(base, bounds)
    k, pivot = edit_factors(bounds, base, values.shape[-1] if values.ndim == 3 else 1)
    if (at.black, at.white) != (preset.black, preset.white):
        reach = preset.white - preset.black
        steeper = np.float32(reach / (at.white - at.black))
        values = (values - np.float32((at.black - preset.black) / reach)) * steeper
        k = k * steeper
    values = edit(np.clip(values, 0.0, 1.0), k, pivot, adjust)
    return bend(values, at.grey) if at.grey != 0.5 else values


def edit_factors(bounds: Bounds, base: str, channels: int) -> tuple[np.ndarray, float]:
    """For a base developed with `bounds`: how far one step of log density moves each channel's
    values, and the middle of the base's range (where contrast pivots)."""
    if base == "flat":
        k = GAIN / (np.asarray(bounds.base, np.float32) - np.asarray(bounds.dense, np.float32))
        pivot = (LIFT + WHITE_FLAT) / 2
    else:
        white = _WHITES[base]
        k = white / (np.asarray(bounds.thin or bounds.base, np.float32) - np.asarray(bounds.dense, np.float32))
        pivot = white / 2
    return k[:channels].astype(np.float32), pivot


def edit(values: np.ndarray, k: np.ndarray, pivot: float, adjust: Optional[dict]) -> np.ndarray:
    """Apply the keys' corrections to a flat or converted positive given as 0..1 floats; the
    handles are `develop`'s.

    + D makes the picture denser (darker); + C, + M, + Y give more of that colour, which is
    less red, green or blue. Returns float32 0..1; unchanged values without corrections.
    """
    a = adjustment(adjust)
    if all(a[key] == NEUTRAL[key] for key in (*KEYS, "tone")):
        return values
    if values.ndim == 3:
        keys = np.array([a["c"], a["m"], a["y"]], np.float32)
        values = values - k * (STEP_DENSITY * a["d"] + STEP_COLOUR * keys)
        if a["sat"]:
            mean = ((values[..., 0] + values[..., 1] + values[..., 2]) * np.float32(1 / 3))[..., None]  # faster than mean(axis=-1)
            values = mean + np.float32(1.0 + SATURATION_STEP * a["sat"]) * (values - mean)
    else:
        values = values - k[0] * np.float32(STEP_DENSITY * a["d"])
    shadows, highlights = TONES[a["tone"]]
    if a["grad"] or a["tone"] != "standard":
        away = values - np.float32(pivot)
        steep = np.float32(GRADATION_STEP ** a["grad"])
        values = np.float32(pivot) + away * steep * np.where(away < 0, np.float32(shadows), np.float32(highlights))
    return np.clip(values, 0.0, 1.0)
