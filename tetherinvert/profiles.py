"""What a camera model does over the cable, found by testing it once (Cameras › Test connected camera…) and
kept per model in ~/.tetherinvert/cameras.json.

libgphoto2 names each setting and its choices, but what a body does with them is its own: a Nikon
Z f sends a JPEG for the choice called "NEF (Raw)" and its NEF alone for "NEF+Fine"; it lets its
shutter be set only after the first shot of a connection; and with its Auto ISO on it shoots at
an ISO of its own while reporting the one it was set to. Only shots tell, so the test takes them:

1. Reconnected, the camera as it is at the start of a connection: which of shutter, ISO and
   aperture it lets be set, then after one shot. Those that came free wait for a first shot.
2. Which image quality brings the RAW alone: the one it is on, if that shot did; else each choice
   in turn, the ones named like a RAW first.
3. Whether a shot is taken at the ISO set: two ISOs, read back from the RAW; when not, each Auto ISO
   switch off in turn, until one makes it so.
4. Whether it shows its live view on its own screen when asked, and gives it back: by each of its
   settings for it (camera.CAMERA_SCREENS) in turn, a live-view picture here before and after.
   What its screen then shows only the operator sees; a camera that passes gets the button for it
   under the live view.

The camera has to be in M (what a body lets be set depends on its mode: a Sony A6700's shutter is
read-only in A); the test refuses otherwise, and never turns the mode itself. Every file is
deleted; ISO, aperture and shutter are put back, the image quality is left on the one found.
A firmware update can change all this, so the profile notes the firmware it was found on.

Whether a camera has Pixel Shift no test can tell: a Nikon Z f shows neither the function nor its state
over the cable. The operator says so on the Cameras page (PixelShiftCameras), kept apart from the test.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from .camera import MANUAL, NOT_RAW, RAW_NAMES, CameraError
from .paths import home

FILE = "cameras.json"
PIXEL_SHIFT_FILE = "pixel-shift.json"
KEYS = ("shutter", "iso", "aperture")
NAMES = {"shutter": "shutter", "iso": "ISO", "aperture": "aperture"}
LIVE_WAIT_S = 3.0  # a body starts its live view to the computer again within this
HANDED_S = 1.0  # how long the live view stays on the camera's screen while it is tested


@dataclass(frozen=True)
class CameraProfile:
    model: str
    firmware: str
    tested: str  # when, "YYYY-MM-DD HH:MM"
    raw_only: Optional[tuple[str, str]]  # (setting, choice) that brings the RAW alone; None: no choice does
    first_shot: tuple[str, ...]  # settings the body lets be set only after the first shot of a connection
    settable: tuple[str, ...]  # of shutter, ISO and aperture, those that can be set from here at all
    iso_kept: Optional[bool]  # a shot is taken at the ISO set (with `auto_iso` off); None: not known
    auto_iso: Optional[str]  # the Auto ISO switch that has to be off for that; None: none has to be
    camera_screen: Optional[str]  # the setting that shows the live view on its own screen (camera.CAMERA_SCREENS); None: none does

    def lines(self) -> list[tuple[str, str]]:
        """The profile as (what, found), for the window and the doctor."""
        raw = f"{self.raw_only[1]} (setting {self.raw_only[0]})" if self.raw_only else "no choice brings the RAW alone: set it on the camera"
        first = ", ".join(NAMES[key] for key in self.first_shot) or "nothing"
        settable = ", ".join(NAMES[key] for key in self.settable) or "nothing"
        iso = {None: "not known (no RAW said its ISO)", True: "yes", False: "no: switch Auto ISO off in the camera's menu"}[self.iso_kept]
        if self.iso_kept and self.auto_iso:
            iso = f"yes, with Auto ISO ({self.auto_iso}) off, as TetherInvert keeps it while it shoots"
        return [
            ("Camera", self.model),
            ("Firmware", self.firmware or "not reported"),
            ("Tested", self.tested),
            ("RAW only", raw),
            ("Set from here", settable),
            ("Waits for a first shot", first),
            ("Shoots at the ISO set", iso),
            ("Live view on the camera", f"yes (setting {self.camera_screen}), from the button under the live view" if self.camera_screen else "no: none of its settings hands it over"),
        ]


def profile_from(entry: dict) -> CameraProfile:
    entry = dict(entry)
    entry["raw_only"] = tuple(entry["raw_only"]) if entry.get("raw_only") else None
    for key in ("first_shot", "settable"):
        entry[key] = tuple(entry.get(key) or ())
    return CameraProfile(**entry)


class ProfileStore:
    """cameras.json: a profile per camera model."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or home() / FILE

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def get(self, model: str) -> Optional[CameraProfile]:
        entry = self._read().get(model)
        try:
            return profile_from(entry) if entry else None
        except TypeError:  # written by another version: tested again, it is replaced
            return None

    def models(self) -> list[str]:
        """The camera models tested, by name."""
        return sorted(self._read(), key=str.lower)

    def save(self, profile: CameraProfile) -> None:
        data = self._read()
        data[profile.model] = asdict(profile)
        self._write(data)

    def delete(self, model: str) -> None:
        data = self._read()
        if data.pop(model, None) is not None:
            self._write(data)

    def _write(self, data: dict) -> None:
        _write_json(self.path, data)


class PixelShiftCameras:
    """pixel-shift.json: the camera models the operator said have Pixel Shift. The window offers it for these
    only. Kept through a new test, and for a camera never tested."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or home() / PIXEL_SHIFT_FILE

    def models(self) -> list[str]:
        try:
            return sorted(json.loads(self.path.read_text()), key=str.lower)
        except (OSError, ValueError):
            return []

    def set(self, model: str, on: bool) -> None:
        others = [other for other in self.models() if other != model]
        _write_json(self.path, [*others, model] if on else others)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(data, indent=2))
    os.replace(partial, path)


def live(camera) -> bool:
    """A live-view picture arrives within LIVE_WAIT_S."""
    deadline = time.monotonic() + LIVE_WAIT_S
    while time.monotonic() < deadline:
        if camera.preview():
            return True
        time.sleep(0.2)
    return False


def hands_live_view_over(camera, name: str) -> bool:
    """Whether the camera takes its live view onto its own screen by setting `name`, and gives it back."""
    if not live(camera) or not camera.show_on_camera(True, name):
        return False
    time.sleep(HANDED_S)
    return camera.show_on_camera(False, name) and live(camera)


def raw_alone(shots) -> bool:
    """A release that brought one file, and that a RAW."""
    return len(shots) == 1 and shots[0].raw


def test_camera(camera, log: Callable[[str], None] = print) -> CameraProfile:
    """Test the open camera (camera.GphotoCamera) as the module says, and return its profile."""
    shots = 0

    def shoot() -> list:
        nonlocal shots
        shots += 1
        return camera.test_shot()

    mode = camera.mode()
    if mode is not None and mode.strip().lower() not in MANUAL:  # what a body lets be set depends on its mode
        raise CameraError(f"The camera is in {mode}: put it in M, then test it again.")
    before = {key: camera.get(key) for key in KEYS}
    camera.reconnect()
    reported = [key for key in KEYS if camera.get(key)]
    fixed_at_start = [key for key in reported if camera.fixed(key)]
    log(f"Testing {camera.model}: settable from the start: {', '.join(NAMES[k] for k in reported if k not in fixed_at_start) or 'nothing'}.")
    first = shoot()
    deadline = time.monotonic() + 3.0  # a body lists its settings a moment after its first shot
    while any(camera.fixed(key) for key in fixed_at_start) and time.monotonic() < deadline:
        time.sleep(0.2)
    first_shot = tuple(key for key in fixed_at_start if not camera.fixed(key))
    settable = tuple(key for key in reported if not camera.fixed(key))
    if first_shot:
        log(f"Set only after a first shot: {', '.join(NAMES[key] for key in first_shot)}.")

    raw_only = None
    found = camera.file_format()
    if raw_alone(first):
        raw_only = (found[0], found[1]) if found else None
        log(f"The image quality it is on brings the RAW alone{f': {found[1]}' if found else ''}.")
    elif found:
        name, current, choices = found
        log(f"Its image quality {current} brought {', '.join(shot.name for shot in first)}: trying the others.")
        named = [choice for choice in choices if RAW_NAMES.search(choice) and not NOT_RAW.search(choice)]
        rawish = [choice for choice in choices if RAW_NAMES.search(choice) and choice not in named]
        for choice in [*named, *rawish, *(c for c in choices if c not in named and c not in rawish)]:
            if choice == current or not camera.put(name, choice):
                continue
            if raw_alone(shoot()):
                raw_only = (name, choice)
                log(f"{choice} brings the RAW alone.")
                break
        else:
            camera.put(name, current)
            log("No image quality brings the RAW alone.")

    iso_kept, auto_iso = None, None
    if "iso" in settable:
        isos = sorted((choice for choice in camera.choices("iso") if choice.isdigit()), key=int)
        pair = [isos[0], next((iso for iso in isos if int(iso) >= 4 * int(isos[0])), isos[-1])] if isos else []

        def kept() -> Optional[bool]:
            said = []
            for iso in pair:
                camera.set("iso", iso)
                got = [shot.iso for shot in shoot() if shot.iso]
                if not got:
                    return None
                said.append(got[0] == int(iso))
            return all(said)

        iso_kept = kept()
        if iso_kept is False:
            for switch in camera.auto_iso_switches():
                was = camera.read(switch)
                off = "Off" if was in ("On", "Off") else "0"
                if not camera.put(switch, off):
                    continue
                if kept():
                    iso_kept, auto_iso = True, switch
                    log(f"It shoots at the ISO set once Auto ISO ({switch}) is off.")
                    camera.put(switch, was)
                    break
                camera.put(switch, was)
            else:
                log("It shoots at an ISO of its own, whatever TetherInvert switches: switch Auto ISO off in its menu.")
        elif iso_kept:
            log("It shoots at the ISO set.")

    camera_screen = next((name for name in camera.camera_screens() if hands_live_view_over(camera, name)), None)
    if camera_screen:
        log(f"It shows its live view on its own screen when asked ({camera_screen}), and gives it back.")
    else:
        log("It does not show its live view on its own screen when asked.")

    for key, value in before.items():
        if value and key in settable:
            camera.set(key, value)
    log(f"Camera test done: {shots} shot{'s' if shots != 1 else ''}, every one deleted.")
    return CameraProfile(camera.model, camera.firmware, time.strftime("%Y-%m-%d %H:%M"), raw_only, first_shot, settable, iso_kept, auto_iso, camera_screen)

