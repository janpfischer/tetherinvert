"""The Cameras page: the cameras tested (profiles.py), what each test found, and testing the one
connected.

A test takes shots, so it runs on the hardware thread like any job, and only while nothing else
does: not during a session or a calibration, which set the camera themselves. The connected camera
is listed too while it has not been tested, so the way to test it is where it is.

What no test can find out the operator says here: whether the camera has Pixel Shift. Roll offers it only then.
"""

from __future__ import annotations

from html import escape
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from ..profiles import PixelShiftCameras, ProfileStore
from . import style

CAMERAS_PAGE_WIDTH = 900  # px
LIST_WIDTH = 240  # px
TEST_QUESTION = (
    "TetherInvert takes a few test shots, up to about 20, and deletes every one. They find out which image quality brings "
    "the RAW alone, which settings this camera lets be set only after a first shot, whether it shoots at the ISO it is "
    "set to, and whether it shows its live view on its own screen when asked. ISO, aperture and shutter are put back afterwards.\n\nThe camera has to be in M. No film or light is needed. "
    "Test the camera now?"
)


class CamerasPage(QWidget):
    """The cameras on the left, the chosen one's profile on the right."""

    def __init__(self) -> None:
        super().__init__()
        self.test_button = QPushButton("Test connected camera…")
        style.set_role(self.test_button, "primary")
        self.test_button.setToolTip("Once per camera model: how it is set from here, found from a few test shots")
        scroll, column = style.full_page(
            "Each camera does its own things over the cable. Tested once, a camera model is set from here as its test found, every time it connects.",
            CAMERAS_PAGE_WIDTH,
            self.test_button,
        )
        self.camera_list = QListWidget()
        self.camera_list.setFixedWidth(LIST_WIDTH)

        detail, inside = style.panel()
        inside.setContentsMargins(22, 18, 22, 18)
        inside.setSpacing(10)
        self.name_label = style.label("", "title")
        self.state_label = style.label("", "muted")
        self.remove_button = QPushButton("Remove…")
        style.set_role(self.remove_button, "danger")
        self.remove_button.setToolTip("Forget this camera's test; it is left as it is when it connects, until it is tested again")
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(self.name_label)
        names.addWidget(self.state_label)
        top = QHBoxLayout()
        top.addLayout(names, 1)
        top.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignTop)
        inside.addLayout(top)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        inside.addLayout(self.grid)
        self.pixel_shift_box = QCheckBox("This camera has Pixel Shift")
        self.pixel_shift_box.setToolTip("Kept for this camera model, tested or not")
        self.pixel_shift_note = style.label(
            "A camera does not say so over the cable, and no test can find it out. Switched on, Roll offers Pixel shift while this camera is connected.",
            "muted",
        )
        inside.addSpacing(6)
        inside.addWidget(self.pixel_shift_box)
        inside.addWidget(self.pixel_shift_note)
        inside.addStretch(1)
        self.rows: list[tuple] = []

        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self.camera_list, 0)
        row.addWidget(detail, 1)
        column.addLayout(row, 1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def chosen(self) -> Optional[str]:
        item = self.camera_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def show_cameras(self, connected: str) -> None:
        """The tested models, those with Pixel Shift, and the connected one; the choice kept, else the connected one."""
        store = ProfileStore()
        models = sorted({*store.models(), *PixelShiftCameras().models()}, key=str.lower)
        if connected and connected not in models:
            models.append(connected)
        was = self.chosen()
        self.camera_list.blockSignals(True)
        self.camera_list.clear()
        for model in models:
            notes = [n for n, yes in (("connected", model == connected), ("not tested", store.get(model) is None)) if yes]
            item = QListWidgetItem(model + (f" · {', '.join(notes)}" if notes else ""))
            item.setData(Qt.ItemDataRole.UserRole, model)
            self.camera_list.addItem(item)
        choose = was if was in models else connected if connected else (models[0] if models else None)
        for index in range(self.camera_list.count()):
            if self.camera_list.item(index).data(Qt.ItemDataRole.UserRole) == choose:
                self.camera_list.setCurrentRow(index)
        self.camera_list.blockSignals(False)
        self.show_chosen(connected)

    def show_chosen(self, connected: str) -> None:
        for widgets in self.rows:
            for widget in widgets:
                self.grid.removeWidget(widget)
                widget.deleteLater()
        self.rows = []
        model = self.chosen()
        profile = ProfileStore().get(model) if model else None
        self.name_label.setText(model or "No camera yet")
        self.remove_button.setVisible(profile is not None)
        for widget in (self.pixel_shift_box, self.pixel_shift_note):
            widget.setVisible(model is not None)
        self.pixel_shift_box.blockSignals(True)  # shown, not chosen
        self.pixel_shift_box.setChecked(model in PixelShiftCameras().models())
        self.pixel_shift_box.blockSignals(False)
        if model is None:
            self.state_label.setText("Connect a camera, put it in M, then Test connected camera…")
            return
        if profile is None:
            self.state_label.setText("Not tested yet: Test connected camera… while it is connected.")
            return
        self.state_label.setText(("Connected · " if model == connected else "") + f"tested {profile.tested}")
        for index, (what, found) in enumerate(profile.lines()[1:]):  # the model is the title
            row = (style.label(what, "muted", wrap=False), style.label(escape(found), "data"))
            self.grid.addWidget(row[0], index, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(row[1], index, 1)
            self.rows.append(row)


class CamerasPart:
    """A part of MainWindow (mainwindow.py): it works with the window's widgets and the other parts' state."""

    def _init_cameras(self) -> None:
        self._camera_testing = False  # asked of the hardware thread, not over yet
        self._last_model = ""  # the camera connected last: what Roll offers stays while it is briefly gone

    def _connect_cameras(self) -> None:
        page = self.cameras_page
        page.test_button.clicked.connect(lambda _checked=False: self._test_camera())
        page.remove_button.clicked.connect(lambda _checked=False: self._remove_camera())
        page.pixel_shift_box.toggled.connect(self._switch_pixel_shift)
        page.camera_list.currentItemChanged.connect(lambda *_: page.show_chosen(self._connected_model()))

    def _connected_model(self) -> str:
        return self._camera.get("model", "") if self._camera_connected else ""

    def _has_pixel_shift(self) -> bool:
        """The camera connected (or last connected) is one the operator said has Pixel Shift."""
        return bool(self._last_model) and self._last_model in PixelShiftCameras().models()

    def _switch_pixel_shift(self, on: bool) -> None:
        model = self.cameras_page.chosen()
        if model:
            PixelShiftCameras().set(model, on)
            self._say(f"Pixel shift is {'offered on Roll' if on else 'not offered on Roll any more'} for {model}.")
            self._update_buttons()

    def _update_cameras_page(self, now) -> None:
        page = self.cameras_page
        connected = self._connected_model()
        page.test_button.setEnabled(bool(connected) and now.idle and not now.in_session and not now.calibrating and not self._camera_testing)
        page.test_button.setToolTip(
            "Once per camera model: how it is set from here, found from a few test shots"
            if connected
            else "Connect a camera to test it"
        )
        if self._step == "cameras":
            page.show_cameras(connected)

    def _test_camera(self) -> None:
        if not self._confirm("Test connected camera", TEST_QUESTION):
            return
        self._camera_testing = True
        self._update_buttons()
        self.ask_test_camera.emit()

    def _on_camera_tested(self, model: str, problem: str) -> None:
        self._camera_testing = False
        if model:
            self._say(f"Camera test done: {model} is set from here as tested, from now on.")
        self._update_buttons()

    def _remove_camera(self) -> None:
        model = self.cameras_page.chosen()
        if model and self._confirm("Remove camera", f"Forget the test of {model}? It is left as it is when it connects, until it is tested again."):
            ProfileStore().delete(model)
            self._update_buttons()
