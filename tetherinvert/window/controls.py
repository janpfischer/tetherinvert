"""The camera's settings under the live view: ISO, aperture and shutter, set from here.

A tethered body may lock its own controls (a Nikon Z f does), so what the live view needs is set
from the window: ISO and aperture as the next calibration will use and record them, the shutter
only to light the live view (calibration finds its own). Each box offers what the camera offers;
one the camera reports but will not change, or does not report at all, is shown and left alone.

A value picked shows at once, marked "setting…", until the camera confirms it; one the camera
refuses goes back to what it is on, and the log says so. While a session runs or a job is busy
the row only shows: the preset's ISO and aperture, which every frame of the roll is shot at.

On a camera whose test found it can (profiles.py), the live view handed to the camera's own screen
and its dials, which a tethered body may keep for "controlled by computer"; meanwhile the boxes only
show what is set there, and the next scan takes the live view back by itself.

Last in the row, on a camera that can magnify its live view, how much it does (camera.Magnification):
the whole frame, or one of its steps around the point double-clicked last; the camera's exposure
mode, in the warning colour when it is not M; and its battery, in the warning colour from LOW_BATTERY
down.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QToolButton, QWidget

from ..calibrate import shutter_name, shutter_seconds
from ..camera import FIXED_ADVICE, MANUAL
from . import style

KEYS = ("iso", "aperture", "shutter")
NAMES = {"iso": "ISO", "aperture": "Aperture", "shutter": "Shutter"}
TIPS = {
    "iso": "What calibration uses and the preset records",
    "aperture": "What calibration uses and the preset records",
    "shutter": "Only how bright the live view is: calibration finds the shutter itself",
}
LOCKED_TIP = "Set by the preset while a session runs"
ON_CAMERA_TIP = "The camera shows the live view: set it there"
SCREEN_TIPS = {
    False: "Show the live view on the camera's own screen, with its dials working; here it stops until you take it back. A scan takes it back by itself",
    True: "The camera shows the live view and its dials work: click to show it here again",
}
LOW_BATTERY = 20  # %: from here a roll or a calibration may not be finished on this charge
NOT_REPORTED = {"iso": "The camera does not report its ISO: set it on the camera", "aperture": "The lens does not report its aperture: set it on the lens"}


def is_speed(label: str) -> bool:
    """A shutter label that is a speed: not Bulb, Time or Sony's 0/0, which the live view has no use for."""
    try:
        return shutter_seconds(label) > 0
    except ValueError:
        return False


def shown(key: str, value: str) -> str:
    """A setting as the box shows it: a shutter by its common name and in seconds."""
    return f"{shutter_name(value)} s" if key == "shutter" else value


class CameraRow(QWidget):
    """ISO, aperture and shutter as dropdowns of what the camera offers (`show_camera`).
    `asked(key, value)` when one is picked; `confirmed(key, ok)` when the camera has answered."""

    asked = Signal(str, str)
    zoom_asked = Signal(object)  # a Magnification, or None for the whole frame
    screen_asked = Signal(bool)  # the live view on the camera's own screen (True), or back here

    def __init__(self) -> None:
        super().__init__()
        self.boxes = {key: QComboBox() for key in KEYS}
        self.pending: dict[str, str] = {}  # picked, not yet confirmed by the camera
        self.locked = False
        self._camera: dict = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for key in KEYS:
            box = self.boxes[key]
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            box.activated.connect(lambda index, key=key: self._picked(key, index))
            row.addWidget(style.label(NAMES[key], "muted", wrap=False))
            row.addWidget(box)
            row.addSpacing(8)
        self.setting = style.label("", "muted", wrap=False)
        row.addWidget(self.setting)
        row.addStretch(1)
        self.screen_button = QToolButton()
        self.screen_button.setText("On camera")  # pressed while the camera shows the live view; short, so the window is no wider for it
        self.screen_button.setCheckable(True)
        self.screen_button.clicked.connect(self._screen_clicked)
        row.addWidget(self.screen_button)
        row.addSpacing(8)
        self.zoom_label = style.label("Magnify", "muted", wrap=False)
        self.zoom = QComboBox()
        self.zoom.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.zoom.setToolTip("Double-click the live view to magnify there; + and − change it, Esc shows the whole frame")
        self.zoom.activated.connect(self._zoom_picked)
        row.addWidget(self.zoom_label)
        row.addWidget(self.zoom)
        self.screen_button.setFixedHeight(self.zoom.sizeHint().height())  # the row no taller for it: it fits a 600 px screen
        row.addSpacing(8)
        self.mode = style.label("", wrap=False)
        row.addWidget(self.mode)
        row.addSpacing(8)
        self.battery = style.label("", wrap=False)
        self.battery.setToolTip("The camera's battery, as it reports it")
        row.addWidget(self.battery)
        self.busy = False
        self.show_camera({})

    def _picked(self, key: str, index: int) -> None:
        value = self.boxes[key].itemData(index)
        if value is None or (value == self._camera.get(key) and key not in self.pending):
            return
        self.pending[key] = value
        self._show_pending()
        self._fill(key)
        self.asked.emit(key, value)

    def confirmed(self, key: str, value: str, ok: bool) -> None:
        """The camera has answered: the box shows what it is on now (`show_camera` follows)."""
        if self.pending.get(key) == value:
            del self.pending[key]
        if ok:
            self._camera[key] = value
        self._show_pending()
        self._fill(key)

    def set_locked(self, locked: bool) -> None:
        if locked != self.locked:
            self.locked = locked
            for key in KEYS:
                self._fill(key)

    def steps(self) -> list:
        """The live view's magnification steps, least first; empty when the camera has none."""
        return list(self._camera.get("magnifications") or [])

    def _zoom_picked(self, index: int) -> None:
        value = self.zoom.itemData(index)
        self.zoom_asked.emit(next((step for step in self.steps() if step.value == value), None))

    def _screen_clicked(self, checked: bool) -> None:
        self.screen_asked.emit(checked)

    def set_busy(self, busy: bool) -> None:
        """A job holds the camera: no magnifying meanwhile (every shot leaves it anyway)."""
        if busy != self.busy:
            self.busy = busy
            self._fill_zoom()
            self._fill_screen()

    def show_camera(self, camera: dict) -> None:
        """What the hardware thread reported: each setting's value, its `choices`, which are `fixed`,
        the live view's `magnifications` and the one it is `magnified` at, whether it has a
        `camera_screen` and is `on_camera`."""
        self._camera = camera
        for key in KEYS:
            self._fill(key)
        self._fill_zoom()
        self._fill_screen()
        mode = camera.get("mode")
        manual = mode is None or mode.strip().lower() in MANUAL
        self.mode.setText(f"Mode {mode}" if mode else "")
        self.mode.setVisible(bool(mode))
        self.mode.setToolTip("TetherInvert shoots in M" if manual else f"The camera is in {mode}: put it in M to calibrate or scan")
        style.set_tone(self.mode, "" if manual else "warning")
        charge = camera.get("battery")
        self.battery.setText("" if charge is None else f"Battery {charge} %")
        self.battery.setVisible(charge is not None)
        style.set_tone(self.battery, "warning" if charge is not None and charge <= LOW_BATTERY else "")

    def _fill_zoom(self) -> None:
        steps = self.steps()
        self.zoom_label.setVisible(bool(steps))
        self.zoom.setVisible(bool(steps))
        self.zoom.blockSignals(True)
        if [self.zoom.itemData(index) for index in range(self.zoom.count())] != ["", *(step.value for step in steps)]:
            self.zoom.clear()
            self.zoom.addItem("Whole frame", "")
            for step in steps:
                self.zoom.addItem(step.label, step.value)
        magnified = self._camera.get("magnified")
        self.zoom.setCurrentIndex(max(0, self.zoom.findData(magnified.value if magnified else "")))
        self.zoom.blockSignals(False)
        self.zoom.setEnabled(bool(steps) and not self.busy and not self.on_camera())

    def on_camera(self) -> bool:
        """The live view is on the camera's own screen."""
        return bool(self._camera.get("on_camera"))

    def _fill_screen(self) -> None:
        on = self.on_camera()
        self.screen_button.setVisible(bool(self._camera.get("camera_screen")))
        self.screen_button.setChecked(on)
        self.screen_button.setToolTip(SCREEN_TIPS[on])
        self.screen_button.setEnabled(not self.busy)

    def _show_pending(self) -> None:
        self.setting.setText("setting…" if self.pending else "")

    def _fill(self, key: str) -> None:
        box, camera = self.boxes[key], self._camera
        value: Optional[str] = self.pending.get(key) or camera.get(key)
        choices = list((camera.get("choices") or {}).get(key) or [])
        if key == "shutter":
            choices = [choice for choice in choices if is_speed(choice)]
        fixed = bool((camera.get("fixed") or {}).get(key))
        if value and value not in choices:
            choices.append(value)  # Auto, or a value the body reports but does not list
        box.blockSignals(True)
        if [box.itemData(index) for index in range(box.count())] != choices:
            box.clear()
            for choice in choices:
                box.addItem(shown(key, choice), choice)
        if not choices:
            box.clear()
            box.addItem("—" if not camera else "by hand", None)
        box.setCurrentIndex(max(0, box.findData(value)) if value else 0)
        box.blockSignals(False)
        settable = bool(camera) and len(choices) > 1 and not fixed
        box.setEnabled(settable and not self.locked and not self.on_camera())
        if not camera:
            tip = "The camera is not connected"
        elif not value and key in NOT_REPORTED:
            tip = NOT_REPORTED[key]
        elif not settable:
            tip = f"Fixed on the camera. {FIXED_ADVICE}" if key == "shutter" else "Fixed on the camera: set it there"
        else:
            tip = LOCKED_TIP if self.locked else ON_CAMERA_TIP if self.on_camera() else TIPS[key]
        box.setToolTip(tip)

    def text(self) -> str:
        """The row as one line, as the boxes show it."""
        return " · ".join(f"{NAMES[key]} {self.boxes[key].currentText()}" for key in KEYS)

