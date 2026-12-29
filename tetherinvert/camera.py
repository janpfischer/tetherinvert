"""Tethered camera through libgphoto2 (python-gphoto2). macOS and Linux; no vendor SDK.

One PTP session serves settings, live view and stills, so every call takes the same lock.
The guards below exist because of how libgphoto2 behaves, not out of caution:

* A choice widget with no choices (aperture on a manual lens) crashes the process when its
  value is read, so it is never read.
* Property writes are asynchronous: a write counts only once the body reports it back.
* The events a still leaves behind must be consumed, or the next capture fails. They are
  drained only after a still: draining an idle Canon body crashes it.
* The downloaded file is deleted from the body, or some bodies fill up and stop shooting.
* The body is asked not to keep stills on its card. Some take that only from their own menu.
* A buffer handed out by the binding is only valid while the object it came from is alive.
* Choice labels are translated by gettext, so the message locale is pinned to English.
* With Pixel Shift on in the camera's menu one release brings a set: the first shot as the
  capture's file, the others as files added while the sensor moves. Every shot is taken off the
  camera, wanted or not, so its memory never fills.
* Some bodies let a setting be changed only after their first shot of a connection (a Nikon Z f
  offers just the shutter speed it is on, read-only, until then). Which ones, and which image
  quality really brings the RAW alone, a camera test finds out (profiles.py); the profile it saves
  is applied when the camera opens (`apply_profile`), and `unlock` takes that first shot when a
  calibration or session needs it.
* Magnifying the live view is a different setting per vendor (MAGNIFIERS). Every shot leaves it
  first: a body may refuse to shoot magnified, and a frame is never meant to be a close-up.
* A tethered body may keep its screen for "controlled by computer" and lock its dials. One whose
  test found a way (CAMERA_SCREENS) shows its live view on its own screen when asked, its dials its
  own again, and the computer's live view stops: a body shows it in one place at a time. Whatever
  the computer asks of the camera next (a live-view picture, a shot, a setting) takes it back first.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from .raw import iso_in, sniff

# Vendors name the aperture differently; ISO and shutter are the same everywhere.
PROPERTIES = {"iso": ("iso",), "shutter": ("shutterspeed",), "aperture": ("f-number", "aperture")}
RAW_SUFFIXES = {
    ".arw", ".cr2", ".cr3", ".crw", ".dng", ".erf", ".iiq", ".nef", ".nrw", ".orf",
    ".pef", ".raf", ".raw", ".rw2", ".rwl", ".sr2", ".srw", ".x3f", ".3fr",
}  # fmt: skip
# Where vendors keep the choice of file: Nikon and Sony call it image quality, Canon image format.
FILE_FORMATS = ("imagequality", "imageformat")
RAW_NAMES = re.compile(r"raw|nef|arw|\bcr[23]\b|raf|orf|rw2|dng|pef|srw|3fr|iiq|x3f", re.IGNORECASE)
NOT_RAW = re.compile(r"jpe?g|heif|hif|tiff|fine|normal|basic|\+", re.IGNORECASE)  # a RAW with a picture beside it
# Auto ISO as a switch beside the ISO (Nikon), by the names libgphoto2 gives it; which of them
# really keeps the ISO a camera is set to, its test finds out. Other bodies offer Auto as one of
# the ISO values, which a calibration replaces by the lowest fixed ISO (session.Scanner._stated).
AUTO_ISO = ("autoiso", "isoauto")
UNLOCK_WAIT_S = 3.0  # after a first shot, the longest a body takes to list its settings
TEST_SHOT_TRIES = 6  # a second apart: a body just connected may refuse to shoot for a few seconds
# The exposure mode, by the names libgphoto2 gives it: Nikon and Sony "expprogram" (M), Canon
# "autoexposuremode" or its dial's (Manual). Read only: TetherInvert never turns a camera's mode.
EXPOSURE_MODES = ("expprogram", "autoexposuremode", "autoexposuremodedial")
MANUAL = ("m", "manual")
LIVE_VIEW_SIZE = "liveviewsize"
BATTERY = "batterylevel"  # PTP's own battery level, as libgphoto2 names it for every vendor: "60%"
LIVE_VIEW_WIDTHS = {"QVGA": 320, "VGA": 640, "SVGA": 800, "XGA": 1024, "HD": 1280, "FHD": 1920}
# How each vendor magnifies the live view: the setting, and how a step and its point are written.
# Nikon: the zoom area's width in sensor pixels ("0" off), placed by the AF point in sensor pixels
# (written only; it reads back 0x0). Sony: the magnifier's factor and its point on a 640 x 480 grid,
# reported a step late. Canon: the zoom factor, centred (not tried on a body).
NIKON_ZOOM, NIKON_POINT, NIKON_SIZE = "liveviewzoomarea", "changeafarea", "imagesize"
SONY_MAGNIFIER, SONY_GRID = "focusmagnifier", (640, 480)
CANON_ZOOM = "eoszoom"
# How a body shows its live view on its own screen, and how it takes it back: the setting, its value
# for the camera and its value for the computer. Nikon's control mode (a Z f: "1" shows "controlled
# by computer" and locks its dials; its live view to the computer is ended first, as tried on it),
# Canon's camera output (not tried on a body).
CAMERA_SCREENS = {"controlmode": ("0", "1"), "output": ("TFT", "PC")}
NIKON_LIVE_VIEW = "viewfinder"
WRITE_SETTLE_S = 3.0
CLAIMED = -53  # GP_ERROR_IO_USB_CLAIM: another program holds the camera
SET_WAIT_S = 20.0  # the longest the next shot of a pixel-shift set is waited for: the camera's delay and interval, the shutter
EXTRA_SHOTS = (
    "The camera sent more than one shot for one release: its Pixel Shift is on. Turn it off in the camera's menu, "
    "or choose Pixel shift for the roll (Roll offers it once it is switched on for this camera under Cameras)."
)


def wrong_set(got: int, shots: int) -> str:
    """What to do when a pixel-shift release brought `got` shots, not `shots`."""
    sent = f"The camera sent {got} shot{'s' if got != 1 else ''} for one release, not {shots}"
    if got <= 1:
        return f"{sent}: its Pixel Shift is off. Turn it on in the camera's menu, at {shots} shots with no delay, or switch Pixel shift off for the roll."
    return f"{sent}. Set Pixel Shift in the camera's menu to {shots} shots."


FIXED_ADVICE = (
    "Put the camera in M; on a body with a shutter dial (Nikon Z f), turn it to 1/3 STEP. A camera that lets it be "
    "set only after a first shot: test it once (Cameras › Test connected camera…)."
)


@dataclass(frozen=True)
class TestShot:
    """A file a test shot brought: the camera's name for it, what it is (raw.sniff), and the ISO it
    says it was taken at (RAW files only)."""

    name: str
    sniffed: str
    iso: Optional[int]

    @property
    def raw(self) -> bool:
        return self.sniffed == "TIFF"  # ARW, NEF, CR2, DNG: TIFF containers


@dataclass(frozen=True)
class Magnification:
    """One step of a body's live-view magnification: what is written for it, and how it is named:
    in % of the sensor's pixels where that is known (100 % is one sensor pixel per live-view pixel),
    else by the body's own factor."""

    value: str
    percent: Optional[float]
    factor: Optional[float] = None
    span: Optional[float] = None  # how much of the frame's width it shows; None: not known

    def around(self, centre: tuple[float, float], point: tuple[float, float]) -> tuple[float, float]:
        """A point of the magnified picture (fractions of it) as a point of the whole frame, the
        picture being magnified around `centre`."""
        span = self.span or 0.0
        return centre[0] + (point[0] - 0.5) * span, centre[1] + (point[1] - 0.5) * span

    @property
    def label(self) -> str:
        return f"{self.percent:.0f} %" if self.percent else f"×{self.factor:g}"


def nearest_to_full_size(steps: list[Magnification]) -> Optional[Magnification]:
    """The step that shows the grain: the one nearest 100 %; where % is not known, the first."""
    known = [step for step in steps if step.percent]
    if known:
        return min(known, key=lambda step: abs(math.log2(step.percent / 100)))
    return steps[0] if steps else None


def jpeg_width(data: bytes) -> int:
    """A JPEG's width from its frame header; 0 when there is none."""
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:
            return 0
        marker, length = data[at + 1], int.from_bytes(data[at + 2 : at + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[at + 7 : at + 9], "big")
        at += 2 + length
    return 0


def live_view_width(choice: str) -> int:
    """The width a live-view size stands for: 'XGA' 1024, '1024x768' 1024; 0 when it does not say."""
    found = re.search(r"(\d+)\s*x\s*\d+", choice)
    return int(found.group(1)) if found else LIVE_VIEW_WIDTHS.get(choice.strip().upper(), 0)


def _number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def _is_raw(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in RAW_SUFFIXES


CARD_COPY = (
    "The camera also keeps every exposure on its memory card: it did not take the request to send them "
    "to the computer only. Set that on the camera. Sony: MENU → Network → Cnct./PC Remote → "
    "Remote Shoot Setting → Still Img. Save Dest. → Destination Only."
)


class CameraError(RuntimeError):
    pass


def load_gphoto() -> Any:
    os.environ["LANGUAGE"] = "C"
    try:
        import gphoto2
    except ImportError as exc:
        raise CameraError("python-gphoto2 is not installed: pip install gphoto2 (macOS and Linux only)") from exc
    return gphoto2


class GphotoCamera:
    def __init__(self, gp: Any = None) -> None:
        self._gp = gp or load_gphoto()
        self._camera: Any = None
        self._lock = threading.RLock()
        self._names: dict[str, Optional[str]] = {}
        self._can_preview = True
        self.model = ""
        self.firmware = ""
        self.last_name = ""  # the camera's own name for the last still
        self.first_shot: tuple[str, ...] = ()  # settings this body changes only after its first shot (its profile)
        self.auto_iso_switch: Optional[str] = None  # the Auto ISO switch its test found working; None: the first there is
        self.notes: list[str] = []  # what opening the camera changed or found, for the log
        self.refused: set[str] = set()  # settings the body would not change although it offered the value
        self.magnified: Optional[Magnification] = None  # the live view's magnification now; None: the whole frame
        self._live_width = 0  # of the last live-view picture, which a Nikon's zoom area is measured against
        self.camera_screen: Optional[str] = None  # the setting its test found to show the live view on its own screen (CAMERA_SCREENS)
        self.on_camera: Optional[str] = None  # the setting the live view was handed to the camera's screen by; None: it is here

    @property
    def has_live_view(self) -> bool:
        return self._can_preview

    # ----- session -----

    def open(self) -> None:
        with self._lock:
            if self._camera is not None:
                return
            camera = self._gp.Camera()
            try:
                camera.init()
            except self._gp.GPhoto2Error as exc:
                if getattr(exc, "code", None) == CLAIMED:
                    raise CameraError(
                        "Another program holds the camera. On macOS that is usually the system camera "
                        "daemon; unplug and replug the cable, and quit Photos, Image Capture or sync clients. "
                        "On Linux it is usually the file manager: unmount the camera there."
                    ) from exc
                raise CameraError(f"could not open the camera (is it in PC Remote mode?): {exc}") from exc
            self._camera = camera
            self._names = {}
            self.notes, self.refused, self.magnified, self.on_camera = [], set(), None, None
            self.model, self.firmware = self._read_summary()
            self._can_preview = self._read_preview_ability()
            self._prefer_memory_capture()
            self._prefer_raw_only()
            self._prefer_large_live_view()

    def close(self) -> None:
        with self._lock:
            if self._camera is not None:
                try:
                    self._camera.exit()
                except Exception:
                    pass
                self._camera = None

    def _require(self) -> Any:
        if self._camera is None:
            self.open()
        return self._camera

    def _read_summary(self) -> tuple[str, str]:
        """The body's model and firmware version, as its summary gives them."""
        model, firmware = "camera", ""
        try:
            for line in str(self._camera.get_summary()).splitlines():
                name, _, value = line.partition(":")
                if name.strip().lower() == "model":
                    model = value.strip()
                elif name.strip().lower() in ("version", "device version"):  # a Nikon Z f: "  Version: V3.00"
                    firmware = value.strip()
        except Exception:
            pass
        return model, firmware

    def reconnect(self) -> None:
        """Close and open again: the body as it is at the start of a connection (before any shot)."""
        with self._lock:
            self.close()
            self.open()

    def _read_preview_ability(self) -> bool:
        """False only when the driver entry says there is no live view. Asking such a body
        for a preview anyway can wedge its session until it is power-cycled."""
        try:
            operations = int(self._camera.get_abilities().operations)
            return bool(operations & self._gp.GP_OPERATION_CAPTURE_PREVIEW)
        except Exception:
            return True

    def _prefer_memory_capture(self) -> None:
        """Ask the body to hand stills to the computer and not to keep them on its card.

        Some bodies take that only from their own menu. Then a setting that already reaches the
        computer is left as it is (never swapped for another one), and `keeps_card_copy()`
        says that the card is written too."""
        try:
            offered = self._choices_of(self._camera.get_single_config("capturetarget"))
        except self._gp.GPhoto2Error:
            return
        to_computer = [choice for choice in offered if re.search(r"\bram\b|sdram", choice, re.IGNORECASE)]
        only = [choice for choice in to_computer if "card" not in choice.lower()]
        if any(self._write("capturetarget", choice) for choice in only):
            return
        try:
            current = self._value_of(self._camera.get_single_config("capturetarget"))
        except self._gp.GPhoto2Error:
            return
        if current in to_computer:
            return
        for choice in to_computer:  # computer and card: better than card alone
            if choice not in only and self._write("capturetarget", choice):
                return

    def _prefer_raw_only(self) -> None:
        """Say which image quality the body is on. Nothing is changed: the names libgphoto2 gives
        the choices are not what every body sends (a Nikon Z f sends a JPEG for "NEF (Raw)" and
        its NEF alone for "NEF+Fine"), so only what a shot brings shows which one is RAW only."""
        for name in FILE_FORMATS:
            try:
                current = self._value_of(self._camera.get_single_config(name))
            except self._gp.GPhoto2Error:
                continue
            self.notes.append(f"Image quality: {current or 'not reported'}.")
            return

    def _prefer_large_live_view(self) -> None:
        """The largest live view the body offers: a sharper picture to frame and focus by."""
        try:
            widget = self._camera.get_single_config(LIVE_VIEW_SIZE)
        except self._gp.GPhoto2Error:
            return
        widths = {choice: live_view_width(choice) for choice in self._choices_of(widget)}
        widths = {choice: width for choice, width in widths.items() if width}
        if not widths:
            return
        largest = max(widths, key=widths.get)
        if self._value_of(widget) != largest and self._write(LIVE_VIEW_SIZE, largest):
            self.notes.append(f"Live view set to {largest}, {widths[largest]} pixels wide.")

    def apply_profile(self, profile) -> None:
        """What a camera test found (profiles.CameraProfile), as the body opens: the image quality
        that brings the RAW alone, which settings wait for a first shot, the Auto ISO switch, how
        it shows its live view on its own screen."""
        with self._lock:
            self.first_shot, self.auto_iso_switch, self.camera_screen = tuple(profile.first_shot), profile.auto_iso, profile.camera_screen
            if profile.raw_only:
                self.notes = [note for note in self.notes if not note.startswith("Image quality: ")]  # said again, as tested
                name, value = profile.raw_only
                try:
                    current = self._value_of(self._require().get_single_config(name))
                except self._gp.GPhoto2Error:
                    current = None
                if current == value:
                    self.notes.append(f"Image quality: {value}, RAW only as tested.")
                elif self._write(name, value):
                    self.notes.append(f"Image quality set to {value}, RAW only as tested (it was {current or 'not reported'}).")
                else:
                    self.notes.append(f"Image quality could not be set to {value}, RAW only as tested: set it on the camera.")

    def needs_first_shot(self) -> list[str]:
        """Of the settings its profile says wait for a first shot, those that still do."""
        with self._lock:
            return [key for key in self.first_shot if self._fixed(key)]

    def unlock(self) -> bool:
        """The first shot of a connection, thrown away, so the settings that wait for it can be set.
        Returns whether one was taken."""
        with self._lock:
            if not self.needs_first_shot():
                return False
            with tempfile.TemporaryDirectory(prefix="tetherinvert-") as scratch:
                self.capture(Path(scratch) / "unlock", check=False)
            deadline = time.monotonic() + UNLOCK_WAIT_S  # the body lists its settings a moment later
            while self.needs_first_shot() and time.monotonic() < deadline:
                time.sleep(0.2)
            return True

    # ----- what a camera test needs (profiles.py) -----

    def file_format(self) -> Optional[tuple[str, str, list[str]]]:
        """The setting that chooses the file a shot brings: (its name, its value, its choices)."""
        with self._lock:
            for name in FILE_FORMATS:
                try:
                    widget = self._require().get_single_config(name)
                except self._gp.GPhoto2Error:
                    continue
                return name, self._value_of(widget) or "", self._choices_of(widget)
        return None

    def put(self, name: str, value: str) -> bool:
        """Write any setting by its libgphoto2 name, waiting for the body to report it."""
        with self._lock:
            return self._write(name, value)

    def read(self, name: str) -> Optional[str]:
        with self._lock:
            try:
                return self._value_of(self._require().get_single_config(name))
            except self._gp.GPhoto2Error:
                return None

    def auto_iso_switches(self) -> list[str]:
        """The Auto ISO switches this body has (AUTO_ISO)."""
        with self._lock:
            return [name for name in AUTO_ISO if self._has(name)]

    def test_shot(self) -> list[TestShot]:
        """One release at the settings as they are: every file it brings, what each is, the ISO a
        RAW says. Nothing is kept, on the body or here. A release the body refuses is tried again
        for a few seconds: an A6700 just connected refused its first once."""
        gp = self._gp
        with self._lock:
            camera = self._require()
            self._to_computer()
            self._whole_frame()
            try:
                for attempt in range(TEST_SHOT_TRIES):
                    try:
                        taken = camera.capture(gp.GP_CAPTURE_IMAGE)
                        break
                    except gp.GPhoto2Error:
                        if attempt == TEST_SHOT_TRIES - 1:
                            raise
                        time.sleep(1.0)
                files = [(taken.folder, taken.name), *self._drain_events()]
                found = []
                for folder, name in files:
                    data = self._take(camera, folder, name)
                    sniffed = sniff(data[:16])
                    found.append(TestShot(name, sniffed, iso_in(data[: 1 << 20]) if sniffed == "TIFF" else None))
                return found
            except gp.GPhoto2Error as exc:
                raise CameraError(f"test shot failed: {exc}") from exc

    def keeps_card_copy(self) -> Optional[bool]:
        """True when the body also writes every still to its memory card; None when it does not say."""
        with self._lock:
            try:
                value = self._value_of(self._require().get_single_config("capturetarget"))
            except self._gp.GPhoto2Error:
                return None
        return "card" in value.lower() if value else None

    # ----- settings -----

    def _name(self, key: str) -> Optional[str]:
        if key not in self._names:
            self._names[key] = None
            for name in PROPERTIES[key]:
                try:
                    self._require().get_single_config(name)
                except self._gp.GPhoto2Error:
                    continue
                self._names[key] = name
                break
        return self._names[key]

    def _choices_of(self, widget: Any) -> list[str]:
        if widget.get_type() not in (self._gp.GP_WIDGET_RADIO, self._gp.GP_WIDGET_MENU):
            return []
        return [widget.get_choice(i) for i in range(widget.count_choices())]

    def _value_of(self, widget: Any) -> Optional[str]:
        if widget.get_type() in (self._gp.GP_WIDGET_RADIO, self._gp.GP_WIDGET_MENU) and widget.count_choices() == 0:
            return None  # reading it would crash the process
        return widget.get_value()

    def _fixed(self, key: str) -> bool:
        """The body reports `key` but cannot be set to anything else: read-only (a Sony A6700's
        shutter outside M), or one choice (a Nikon Z f's shutter before its first shot)."""
        name = self._name(key)
        if name is None:
            return False
        widget = self._require().get_single_config(name)
        return bool(getattr(widget, "get_readonly", lambda: 0)()) or len(self._choices_of(widget)) <= 1

    def fixed(self, key: str) -> bool:
        """Whether 'iso', 'shutter' or 'aperture' is reported but cannot be changed from here:
        read-only, one choice, or a change it offered and then would not make."""
        with self._lock:
            try:
                return key in self.refused or self._fixed(key)
            except self._gp.GPhoto2Error:
                return False

    def _switches(self) -> tuple[str, ...]:
        """The Auto ISO switch to use: the one the camera's test found working, else any there is."""
        return (self.auto_iso_switch,) if self.auto_iso_switch else AUTO_ISO

    def auto_iso(self) -> Optional[bool]:
        """Whether the body's Auto ISO switch is on; None when it has none."""
        with self._lock:
            for name in self._switches():
                try:
                    value = self._value_of(self._require().get_single_config(name))
                except self._gp.GPhoto2Error:
                    continue
                return None if value is None else value.strip().lower() in ("on", "1", "true")
        return None

    def set_auto_iso(self, on: bool) -> bool:
        """Switch Auto ISO on or off. False when the body has no such switch or would not take it."""
        with self._lock:
            for name in self._switches():
                try:
                    offered = self._choices_of(self._require().get_single_config(name))
                except self._gp.GPhoto2Error:
                    continue
                wanted = [choice for choice in offered if choice.strip().lower() in (("on", "1") if on else ("off", "0"))]
                return bool(wanted) and self._write(name, wanted[0])
        return False

    def mode(self) -> Optional[str]:
        """The exposure mode as the body names it (M, A, Manual, …); None when it does not say."""
        with self._lock:
            for name in EXPOSURE_MODES:
                try:
                    value = self._value_of(self._require().get_single_config(name))
                except self._gp.GPhoto2Error:
                    continue
                return value or None
        return None

    def battery(self) -> Optional[int]:
        """The battery's charge in %, as the body reports it; None when it does not."""
        with self._lock:
            try:
                value = self._value_of(self._require().get_single_config(BATTERY))
            except self._gp.GPhoto2Error:
                return None
        found = re.search(r"\d+", value or "")
        return min(int(found.group()), 100) if found else None

    def choices(self, key: str) -> list[str]:
        """What the body offers for 'iso', 'shutter' or 'aperture'; empty when it offers nothing."""
        with self._lock:
            name = self._name(key)
            if name is None:
                return []
            found = self._choices_of(self._require().get_single_config(name))
            if key == "iso":
                found = [c for c in found if c.isdigit()] or found  # drop Auto and multi-frame modes
            return found

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            name = self._name(key)
            if name is None:
                return None
            return self._value_of(self._require().get_single_config(name))

    def set(self, key: str, value: str) -> bool:
        """Write a setting and wait until the body reports it. False when it does not take; a value
        it offered and then would not take makes the setting `fixed` (an ISO held by its dial)."""
        with self._lock:
            name = self._name(key)
            if name is None:
                return False
            if self._write(name, value):
                self.refused.discard(key)
                return True
            if value in self._choices_of(self._require().get_single_config(name)):
                self.refused.add(key)
            return False

    def _write(self, name: str, value: str, settle_s: Optional[float] = None) -> bool:
        camera = self._require()
        self._to_computer()
        settle_s = WRITE_SETTLE_S if settle_s is None else settle_s
        try:
            widget = camera.get_single_config(name)
            if self._value_of(widget) == value:
                return True
            offered = self._choices_of(widget)
            if offered and value not in offered:
                return False
            widget.set_value(value)
            camera.set_single_config(name, widget)
            deadline = time.monotonic() + settle_s
            while time.monotonic() < deadline:
                if self._value_of(camera.get_single_config(name)) == value:
                    return True
                time.sleep(0.1)
        except self._gp.GPhoto2Error:
            pass
        return False

    def report(self) -> list[tuple[str, str]]:
        """Every choice setting the camera exposes, as (name, value), for diagnosis."""
        found: list[tuple[str, str]] = []

        def walk(widget: Any) -> None:
            for index in range(widget.count_children()):
                child = widget.get_child(index)
                if child.count_children():
                    walk(child)
                elif child.get_type() in (self._gp.GP_WIDGET_RADIO, self._gp.GP_WIDGET_MENU) and child.count_choices():
                    found.append((child.get_name(), str(child.get_value())))

        with self._lock:
            try:
                walk(self._require().get_config())
            except Exception as exc:  # diagnosis must never be the thing that fails
                found.append(("(settings could not be listed)", str(exc)))
        return found

    # ----- magnification -----

    def magnifications(self) -> list[Magnification]:
        """The body's live-view magnification steps, least first; empty when it has none."""
        with self._lock:
            try:
                camera = self._require()
                if self._has(NIKON_ZOOM):
                    areas = [int(c) for c in self._choices_of(camera.get_single_config(NIKON_ZOOM)) if c.isdigit() and int(c)]
                    width, sensor = self._live_width or 1024, self._sensor_size()[0]
                    return [Magnification(str(area), 100.0 * width / area, None, area / sensor if sensor else None) for area in sorted(areas, reverse=True)]
                if self._has(SONY_MAGNIFIER):
                    factors = [float(c) for c in self._choices_of(camera.get_single_config(SONY_MAGNIFIER)) if _number(c) and float(c) > 1]
                    return [Magnification(f"{factor:g}", None, factor, 1 / factor) for factor in sorted(factors)]
                if self._has(CANON_ZOOM):
                    return [Magnification("5", None, 5.0, 0.2), Magnification("10", None, 10.0, 0.1)]
            except self._gp.GPhoto2Error:
                pass
        return []

    def magnify(self, step: Optional[Magnification], point: tuple[float, float] = (0.5, 0.5)) -> bool:
        """Magnify the live view at `step` around `point` (x, y as fractions of the camera's frame),
        or show the whole frame again (None). False when the body would not."""
        with self._lock:
            try:
                self._to_computer()
                done = self._magnify(step, point)
            except self._gp.GPhoto2Error:
                done = False
            if done:
                self.magnified = step
            return done

    def _magnify(self, step: Optional[Magnification], point: tuple[float, float]) -> bool:
        x, y = min(max(point[0], 0.0), 1.0), min(max(point[1], 0.0), 1.0)
        if self._has(NIKON_ZOOM):
            if step is not None:
                width, height = self._sensor_size()
                if width:
                    self._put(NIKON_POINT, f"{round(x * width)}x{round(y * height)}")
                self._put(NIKON_ZOOM, "0")  # so the point is taken up again at the same step
            return self._put(NIKON_ZOOM, step.value if step else "0")
        if self._has(SONY_MAGNIFIER):
            across, down = SONY_GRID
            return self._put(SONY_MAGNIFIER, f"{step.value},{round(x * across)},{round(y * down)}" if step else "Off")
        if self._has(CANON_ZOOM):
            return self._put(CANON_ZOOM, step.value if step else "1")
        return False

    def _has(self, name: str) -> bool:
        try:
            self._require().get_single_config(name)
            return True
        except self._gp.GPhoto2Error:
            return False

    def _put(self, name: str, value: str) -> bool:
        """Write without waiting for the read-back: a magnifier reports late, or not at all."""
        widget = self._require().get_single_config(name)
        widget.set_value(value)
        self._require().set_single_config(name, widget)
        return True

    def _sensor_size(self) -> tuple[int, int]:
        """The largest image size the body offers, as (width, height): its sensor; (0, 0) unknown."""
        try:
            sizes = [re.match(r"(\d+)x(\d+)", c) for c in self._choices_of(self._require().get_single_config(NIKON_SIZE))]
        except self._gp.GPhoto2Error:
            return 0, 0
        sizes = [(int(m.group(1)), int(m.group(2))) for m in sizes if m]
        return max(sizes) if sizes else (0, 0)

    def _whole_frame(self) -> None:
        """Before a shot: the live view back to the whole frame."""
        if self.magnified is not None:
            try:
                self._magnify(None, (0.5, 0.5))
            except self._gp.GPhoto2Error:
                pass
            self.magnified = None

    # ----- the camera's own screen -----

    def camera_screens(self) -> list[str]:
        """The settings this body has that may show its live view on its own screen (CAMERA_SCREENS)."""
        with self._lock:
            return [name for name in CAMERA_SCREENS if self._has(name)]

    def show_on_camera(self, on: bool, via: Optional[str] = None) -> bool:
        """The live view on the camera's own screen, its dials its own again (True), or back to the
        computer (False): by `via`, else by the setting its test found. False when there is none or
        the body would not."""
        with self._lock:
            name = via or self.on_camera or self.camera_screen
            if name not in CAMERA_SCREENS:
                return False
            try:
                if on:
                    self._whole_frame()
                    if name == "controlmode" and self._has(NIKON_LIVE_VIEW) and self._value_of(self._require().get_single_config(NIKON_LIVE_VIEW)):
                        self._put(NIKON_LIVE_VIEW, 0)
                done = self._put(name, CAMERA_SCREENS[name][0 if on else 1])
            except self._gp.GPhoto2Error:
                done = False
            if done:
                self.on_camera = name if on else None
            return done

    def _to_computer(self) -> None:
        """Before anything the computer asks of the camera: the live view back from its screen."""
        if self.on_camera is not None:
            self.show_on_camera(False)

    # ----- stills and live view -----

    def capture(self, stem: Path, check: bool = True) -> Path:
        """Take one RAW and write it to `stem` plus the camera's own suffix. Returns the path.

        `check=False` saves whatever the camera hands over, for diagnosis.
        """
        gp = self._gp
        with self._lock:
            camera = self._require()
            self._to_computer()
            self._whole_frame()
            try:
                added: list[tuple[str, str]] = []
                try:
                    taken = camera.capture(gp.GP_CAPTURE_IMAGE)
                    suffix = os.path.splitext(taken.name)[1]
                    if check and suffix.lower() not in RAW_SUFFIXES:
                        raise CameraError(f"the camera returned {suffix or 'no suffix'}, not a RAW; set image quality to RAW only")
                    data = self._take(camera, taken.folder, taken.name)
                finally:
                    added = self._drain_events()
                more = [(folder, name) for folder, name in added if _is_raw(name)]  # a pixel-shift set's other shots
                for folder, name in more:
                    self._delete(camera, folder, name)
            except gp.GPhoto2Error as exc:
                raise CameraError(f"capture failed: {exc}") from exc
        if check and more:
            raise CameraError(EXTRA_SHOTS)  # a single exposure from one of its shots would pass for an ordinary one
        return self._save(stem, taken.name, data, check)

    def capture_set(self, stem: Path, shots: int, progress: Callable[[int, int], None] = lambda done, total: None) -> list[Path]:
        """One release with the camera's Pixel Shift on: its `shots` RAWs in the order they were
        shot, written to `stem` plus _1, _2, … and the camera's suffix. `progress(done, shots)`
        after each. Pixel Shift is set in the camera's menu; a release that brings another number
        of shots is refused (wrong_set) and nothing is kept."""
        gp = self._gp
        received: list[tuple[str, bytes]] = []
        with self._lock:
            camera = self._require()
            self._to_computer()
            self._whole_frame()
            try:
                added: list[tuple[str, str]] = []
                try:
                    taken = camera.capture(gp.GP_CAPTURE_IMAGE)
                    waiting, deadline = [(taken.folder, taken.name)], time.monotonic() + SET_WAIT_S
                    while True:
                        for folder, name in waiting:
                            if _is_raw(name):  # not a JPEG beside the RAW
                                received.append((name, self._take(camera, folder, name)))
                                progress(len(received), shots)
                        waiting = []
                        if len(received) >= shots or time.monotonic() > deadline:
                            break
                        kind, data = camera.wait_for_event(250)
                        if kind == gp.GP_EVENT_FILE_ADDED:
                            waiting, deadline = [(data.folder, data.name)], time.monotonic() + SET_WAIT_S
                finally:
                    added = self._drain_events()
                more = [(folder, name) for folder, name in added if _is_raw(name)]  # shots beyond the set's size
                for folder, name in more:
                    self._delete(camera, folder, name)
            except gp.GPhoto2Error as exc:
                raise CameraError(f"capture failed: {exc}") from exc
        if len(received) + len(more) != shots:
            raise CameraError(wrong_set(len(received) + len(more), shots))
        return [self._save(Path(f"{stem}_{index}"), name, data, True) for index, (name, data) in enumerate(received, start=1)]

    def _take(self, camera: Any, folder: str, name: str) -> bytes:
        """A file off the camera: downloaded, then deleted there."""
        # The buffer belongs to this file object and dies with it, so the object needs a name
        # that outlives the copy. Chained into one expression it is freed first, and the first 32
        # bytes of the copy are garbage.
        downloaded = camera.file_get(folder, name, self._gp.GP_FILE_TYPE_NORMAL)
        data = bytes(memoryview(downloaded.get_data_and_size()))
        del downloaded
        self.last_name = name
        self._delete(camera, folder, name)
        return data

    def _delete(self, camera: Any, folder: str, name: str) -> None:
        try:
            camera.file_delete(folder, name)
        except self._gp.GPhoto2Error:
            pass

    def _save(self, stem: Path, name: str, data: bytes, check: bool) -> Path:
        """A downloaded still written to `stem` plus the camera's suffix, once checked."""
        if check and sniff(data[:16]) in ("JPEG", "HEIF"):
            raise CameraError(
                f"the camera sent a {sniff(data[:16])} picture named {name}; set image quality to RAW only, "
                "and in its PC Remote settings let RAW be the file that is sent to the computer"
            )
        if check and len(data) < 100_000:
            raise CameraError(f"the camera sent only {len(data)} bytes for {name}; check the cable and try again")
        path = Path(str(stem) + os.path.splitext(name)[1])  # not with_suffix: a roll name may contain dots
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(data)
        os.replace(partial, path)
        return path

    def _drain_events(self) -> list[tuple[str, str]]:
        """Consume what a still leaves behind. Returns the files it says were added: a set's
        other shots with Pixel Shift on, a JPEG beside the RAW."""
        quiet_ms, budget_s = (300, 2.0) if "fuji" in self.model.lower() else (50, 1.0)
        deadline, added = time.monotonic() + budget_s, []
        try:
            while time.monotonic() < deadline:
                kind, data = self._camera.wait_for_event(quiet_ms)
                if kind == self._gp.GP_EVENT_TIMEOUT:
                    break
                if kind == self._gp.GP_EVENT_FILE_ADDED:
                    added.append((data.folder, data.name))
        except self._gp.GPhoto2Error:
            pass
        return added

    def preview(self) -> Optional[bytes]:
        """One live-view JPEG, or None when the body has no live view or dropped the frame."""
        if not self._can_preview:
            return None
        with self._lock:
            try:
                self._to_computer()
                frame = self._require().capture_preview()
                data = bytes(memoryview(frame.get_data_and_size())) or None
            except self._gp.GPhoto2Error:
                return None
            if data and self.magnified is None:
                self._live_width = jpeg_width(data) or self._live_width
            return data
