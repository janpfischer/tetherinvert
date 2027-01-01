"""Pixel shift: an exposure taken as a set of shots, the sensor a pixel apart, merged into one RAW."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile

from tetherinvert import invert, pixelshift, sim
from tetherinvert.calibrate import Roi
from tetherinvert.camera import CameraError
from tetherinvert.cli import main as cli
from tetherinvert.pixelshift import OFFSETS, Shot
from tetherinvert.raw import LINEAR_RAW, clipped_fraction, decode_linear
from tetherinvert.session import Roll, Scanner, ScanError, clipping, render

BASE = Roi(*sim.BASE_ROI)
WHOLE = Roi(0.0, 0.0, 1.0, 1.0)
RGGB = np.array([[0, 1], [1, 2]])


def read(path: Path) -> np.ndarray:
    return tifffile.imread(path).astype(np.float32) / invert.FULL


def patch(image: np.ndarray, box, margin: int = 8) -> np.ndarray:
    height, width = image.shape[:2]
    x, y, w, h = box
    area = image[int(y * height) + margin : int((y + h) * height) - margin, int(x * width) + margin : int((x + w) * width) - margin]
    return area.reshape(-1, image.shape[2]).mean(axis=0)


def shots_of(scene: np.ndarray, gains=(1.0, 1.0, 1.0, 1.0), size: int = 4) -> list[Shot]:
    """A set of `scene` (counts per colour, sampled as finely as the set places its shots, and a pixel
    more than the shots on each side): photosite (y, x) of the shot whose sensor sits at (dx, dy)
    sees the scene at (y + dy, x + dx)."""
    times = pixelshift.scale(size)
    height, width = (scene.shape[0] - 2 * times) // times, (scene.shape[1] - 2 * times) // times
    colours = np.tile(RGGB, (height // 2, width // 2))
    shots = []
    for (dx, dy), gain in zip(OFFSETS[size], gains if len(gains) == size else [1.0] * size, strict=True):
        seen = scene[round(dy * times) :: times, round(dx * times) :: times][:height, :width].astype(np.float64) * gain
        shots.append(Shot(np.take_along_axis(seen, colours[..., None], axis=2)[..., 0].astype(np.uint16), RGGB, 14000))
    return shots


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    """Nothing a test learns or keeps reaches the real ~/.tetherinvert."""
    monkeypatch.setenv("TETHERINVERT_HOME", str(tmp_path / "home"))


@pytest.fixture(scope="module")
def calibrated():
    """A colour preset calibrated as always, Pixel Shift off at the camera: single shots."""
    light = sim.SimLight()
    camera = sim.SimCamera(light)
    log: list[str] = []
    scanner = Scanner(light, camera, log=log.append, settle_s=0.0)
    return scanner, scanner.calibrate("Portra", BASE), log


@pytest.fixture
def shifting(calibrated):
    """The calibrated rig with Pixel Shift switched on in the camera's menu, at 4 shots."""
    scanner, preset, log = calibrated
    scanner.camera.pixel_shift, scanner.camera.unsteady = 4, 0
    log.clear()
    yield scanner, preset, log
    scanner.camera.pixel_shift, scanner.camera.unsteady = 0, 0


def shifted_roll(folder: Path) -> Roll:
    roll = Roll.open(folder)
    roll.set_settings(rect=list(sim.PICTURE_RECT), pixel_shift=4)
    return roll


# ----- the merge -----


def test_a_set_gives_every_pixel_its_own_colours():
    """Every colour of every pixel is the photosite of that colour that lay over it: nothing interpolated."""
    scene = np.random.default_rng(1).integers(0, 14000, (66, 98, 3)).astype(np.uint16)
    merged = pixelshift.merge(shots_of(scene), (0, 1, 2))
    assert merged.shape == (64, 96, 3) and merged.dtype == np.uint16
    # The one-pixel border the sensor moved off is filled from photosites further in; the rest is the scene itself.
    assert np.array_equal(merged[1:, 1:], scene[1:64, 1:96])
    red, blue = pixelshift.merge(shots_of(scene), (0,)), pixelshift.merge(shots_of(scene), (2,))
    assert red.shape == (64, 96) and np.array_equal(red[1:, 1:], scene[1:64, 1:96, 0]) and np.array_equal(blue[1:, 1:], scene[1:64, 1:96, 2])


def test_sixteen_shots_fill_a_grid_twice_as_fine():
    """Four sets half a pixel apart, each in full colour, every other pixel of the finer grid (cNEFX's placement)."""
    scene = np.random.default_rng(4).integers(0, 14000, (132, 196, 3)).astype(np.uint16)  # in half pixels
    merged = pixelshift.merge(shots_of(scene, size=16), (0, 1, 2))
    assert merged.shape == (128, 192, 3)
    assert np.array_equal(merged[2:, 2:], scene[2:128, 2:192])  # the scene itself, every half pixel, but for the border the sensor moved off
    assert np.array_equal(pixelshift.merge(shots_of(scene, size=16), (2,))[2:, 2:], scene[2:128, 2:192, 2])
    assert OFFSETS[16][:4] == OFFSETS[4] and OFFSETS[16][4] == (0.5, 0.0) and pixelshift.scale(16) == 2


def test_green_is_the_mean_of_its_two_photosites_rounded_down():
    """Every pixel has a green from the first or second shot and one from the third or fourth (cNEFX)."""
    scene = np.full((10, 10, 3), 1000, np.uint16)
    shots = shots_of(scene)
    shots[2].counts[shots[2].counts == 1000] = 1003  # the third shot's greens a little brighter
    green = pixelshift.merge(shots, (1,))
    y, x = np.mgrid[0:8, 0:8]
    assert np.array_equal(green, np.where((x + y) % 2 == 1, 1001, 1000))  # (1000 + 1003) // 2 where the third shot's green lay


def test_a_set_that_is_not_one_is_refused():
    scene = np.zeros((10, 10, 3), np.uint16)
    with pytest.raises(pixelshift.PixelShiftError, match="sets of 4"):
        pixelshift.merge(shots_of(scene)[:3], (0,))
    shots = shots_of(scene)
    shots[1] = Shot(shots[1].counts[:6], RGGB, 14000)
    with pytest.raises(pixelshift.PixelShiftError, match="differ in size"):
        pixelshift.merge(shots, (0,))


def test_a_merged_exposure_decodes_on_the_scale_of_the_cameras_own(tmp_path, calibrated):
    """Calibration meters single shots, pixel-shift scans are merged: the same counts must give the
    same values, or the film base would come out off its target as a colour cast."""
    scanner, _, _ = calibrated
    scanner.light.set(150, 120, 200, 0)
    bayer = scanner.camera.capture(tmp_path / "single")
    shot = pixelshift.read(bayer)
    single = decode_linear(bayer)
    one, three = tmp_path / "one.dng", tmp_path / "three.dng"
    pixelshift.write(one, shot.counts, shot.top, "Simulated Camera", "test")
    pixelshift.write(three, np.stack([shot.counts] * 3, axis=-1), shot.top, "Simulated Camera", "test")
    merged_one, merged_three = decode_linear(one), decode_linear(three)
    assert merged_one.shape == merged_three.shape == single.shape
    sites = {0: (slice(0, None, 2), slice(0, None, 2)), 1: (slice(0, None, 2), slice(1, None, 2)), 2: (slice(1, None, 2), slice(1, None, 2))}
    for channel, where in sites.items():  # each colour at its own photosites: as the camera's RAW decodes them
        assert np.array_equal(merged_three[..., channel][where], single[..., channel][where])
    assert np.array_equal(merged_one[..., 0][sites[0]], single[..., 0][sites[0]]) and np.array_equal(merged_one[..., 0], merged_one[..., 2])
    with tifffile.TiffFile(three) as tif:
        assert tif.pages[0].photometric == LINEAR_RAW and tif.pages[0].compression == 7  # lossless JPEG, in tiles
    assert one.stat().st_size < shot.counts.nbytes  # compressed


def test_the_clipping_check_reads_a_merged_exposure(tmp_path):
    plane = np.full((40, 60), 5000, np.uint16)
    plane[:, :30] = 14000  # the left half at the ceiling
    pixelshift.write(tmp_path / "red.dng", plane, 14000, "camera", "test")
    assert clipped_fraction(tmp_path / "red.dng", 0, WHOLE) == pytest.approx(0.5)
    three = np.stack([np.full((40, 60), 5000, np.uint16), np.full((40, 60), 5000, np.uint16), plane], axis=-1)
    pixelshift.write(tmp_path / "white.dng", three, 14000, "camera", "test")
    assert clipped_fraction(tmp_path / "white.dng", 2, WHOLE) == pytest.approx(0.5) and clipped_fraction(tmp_path / "white.dng", 0, WHOLE) == 0.0


# ----- the check -----


def test_the_check_takes_a_still_set_and_finds_one_that_moved(calibrated, tmp_path):
    scanner, _, _ = calibrated
    camera = scanner.camera
    camera.pixel_shift = 4
    try:
        scanner.light.set(150, 0, 0, 0)
        still = pixelshift.check(pixelshift.read_set(camera.capture_set(tmp_path / "still", 4)), 0, Roi(*sim.PICTURE_RECT))
        camera.unsteady = 1
        moved = pixelshift.check(pixelshift.read_set(camera.capture_set(tmp_path / "moved", 4)), 0, Roi(*sim.PICTURE_RECT))
    finally:
        camera.pixel_shift = camera.unsteady = 0
    assert still.still and still.measured and still.moved < 0.1 and abs(still.light) < 0.005
    assert not moved.still and moved.moved > pixelshift.STEP_LIMIT and "px from its place" in moved.describe()


def test_a_sixteen_shot_set_is_checked_within_its_fours_and_the_fours_against_each_other(calibrated, tmp_path):
    scanner, _, _ = calibrated
    camera = scanner.camera
    camera.pixel_shift = 16
    try:
        scanner.light.set(150, 0, 0, 0)
        still = pixelshift.check(pixelshift.read_set(camera.capture_set(tmp_path / "still", 16)), 0, Roi(*sim.PICTURE_RECT))
        camera.unsteady = 1
        moved = pixelshift.check(pixelshift.read_set(camera.capture_set(tmp_path / "moved", 16)), 0, Roi(*sim.PICTURE_RECT))
    finally:
        camera.pixel_shift = camera.unsteady = 0
    assert still.still and still.measured and still.fours == 4 and still.within < 0.08 and still.between < 0.08
    assert "(within each four 0.0" in still.describe() and "the fours against each other 0.0" in still.describe()
    assert not moved.still and moved.between > pixelshift.STEP_LIMIT


def test_the_check_finds_light_that_changed_during_a_set():
    grain = cv2.GaussianBlur(np.random.default_rng(2).standard_normal((514, 514)).astype(np.float32), (0, 0), 1.5)
    scene = np.stack([6000 + 800 * grain] * 3, axis=-1).astype(np.uint16)  # film grain, nothing else
    changed = pixelshift.check(shots_of(scene, gains=(1.0, 1.0, 1.05, 1.0)), 0, WHOLE)
    assert not changed.still and changed.light == pytest.approx(0.05, abs=0.005) and "5.0% brighter than the first" in changed.describe()
    steady = pixelshift.check(shots_of(scene), 0, WHOLE)
    assert steady.still and steady.measured and steady.moved < 0.05


def test_a_frame_without_detail_is_taken_as_it_is_but_checked_for_light():
    """Nothing to measure a step on, nothing a step could spoil: no correlation at whatever step decides."""
    flat = np.random.default_rng(3).normal(6000, 40, (514, 514, 3)).astype(np.uint16)  # sensor noise on an even light
    found = pixelshift.check(shots_of(flat), 0, WHOLE)
    assert found.still and not found.measured and "too little detail" in found.describe()
    assert not pixelshift.check(shots_of(flat, gains=(1.0, 0.95, 1.0, 1.0)), 0, WHOLE).still


# ----- scanning -----


def test_a_pixel_shift_scan_keeps_one_merged_raw_per_exposure_and_comes_out_neutral(shifting, tmp_path):
    scanner, preset, log = shifting
    roll = shifted_roll(tmp_path / "Roll.01")
    frame = scanner.scan(roll, preset)
    assert frame.pixel_shift == 4 and frame.files == ["raw/Roll.01_001_R.dng", "raw/Roll.01_001_G.dng", "raw/Roll.01_001_B.dng"]
    assert sorted(path.name for path in (roll.folder / "raw").iterdir()) == ["Roll.01_001_B.dng", "Roll.01_001_G.dng", "Roll.01_001_R.dng"]
    for name in frame.files:  # each the plane of its own colour, at the camera's resolution
        with tifffile.TiffFile(roll.folder / name) as tif:
            assert tif.pages[0].photometric == LINEAR_RAW and tif.pages[0].shape == sim.SENSOR
    assert len([line for line in log if "pixel-shift set: the shots lay within" in line]) == 3
    render(roll, frame)
    image = read(roll.folder / "scans" / "Roll.01_001.tif")
    steps = np.array([patch(image, box) for box in sim.wedge_boxes()])
    assert np.all(np.diff(steps[:, 1]) > 0.02)
    assert np.max(steps.max(axis=1) - steps.min(axis=1)) < 0.01  # grey stays grey: calibrated on single shots, scanned on sets
    assert np.allclose(patch(image, sim.BASE_ROI), invert.LIFT, atol=0.01)  # the film base where calibration put it
    assert clipping(Roll.open(roll.folder), frame) is None
    with tifffile.TiffFile(roll.folder / "scans" / "Roll.01_001.tif") as tif:
        page = tif.pages[0]
        assert "each a pixel-shift set of 4 shots" in page.description
        assert "<tetherinvertScan:PixelShift>4 shots per exposure</tetherinvertScan:PixelShift>" in page.tags["XMP"].value.decode()


def test_a_sixteen_shot_scan_has_twice_the_pixels_each_way_and_comes_out_neutral(shifting, tmp_path):
    scanner, preset, log = shifting
    scanner.camera.pixel_shift = 16
    roll = shifted_roll(tmp_path / "Roll")
    roll.set_settings(pixel_shift=16)
    with sim.film_removed(scanner.camera):
        scanner.capture_flatfield(roll, preset)  # one shot of each set: the flat field of a single shot, stretched to the finer frames
    frame = scanner.scan(roll, preset)
    assert frame.pixel_shift == 16 and len(frame.files) == 3
    with tifffile.TiffFile(roll.folder / frame.files[0]) as tif:
        assert tif.pages[0].shape == (2 * sim.SENSOR[0], 2 * sim.SENSOR[1])
    render(roll, frame)
    image = read(roll.folder / "scans" / "Roll_001.tif")
    assert image.shape == (2 * sim.SENSOR[0], 2 * sim.SENSOR[1], 3)
    steps = np.array([patch(image, box, margin=16) for box in sim.wedge_boxes()])
    assert np.all(np.diff(steps[:, 1]) > 0.02) and np.max(steps.max(axis=1) - steps.min(axis=1)) < 0.01
    assert np.allclose(patch(image, sim.BASE_ROI, margin=16), invert.LIFT, atol=0.01)
    assert len([line for line in log if "pixel-shift set: the shots lay within" in line]) == 3


def test_a_set_that_moved_is_shot_again(shifting, tmp_path):
    scanner, preset, log = shifting
    scanner.camera.unsteady = 1  # the first set of the frame moves
    frame = scanner.scan(shifted_roll(tmp_path / "Roll"), preset)
    assert frame.pixel_shift == 4 and scanner.camera.unsteady == 0
    assert any("red pixel-shift set moved" in line and "shooting it again" in line for line in log)


def test_a_set_that_keeps_moving_gives_the_frame_up_and_keeps_nothing(shifting, tmp_path):
    scanner, preset, _ = shifting
    scanner.camera.unsteady = 3
    roll = shifted_roll(tmp_path / "Roll")
    with pytest.raises(ScanError, match="moved 3 times in a row.*The last set's shots are kept in .*failed/pixel-shift"):
        scanner.scan(roll, preset)
    assert not Roll.open(roll.folder).frames and not [path for path in (roll.folder / "raw").rglob("*") if path.is_file()]
    kept = tmp_path / "home" / "failed" / "pixel-shift"  # to see why: the last refused set, only
    assert sorted(path.name for path in kept.iterdir()) == [f"Roll_001_R_{shot}.dng" for shot in (1, 2, 3, 4)]


def test_pixel_shift_on_one_side_only_is_refused(shifting, tmp_path):
    scanner, preset, _ = shifting
    scanner.camera.pixel_shift = 0  # the camera's menu has it off, the roll has it on
    with pytest.raises(CameraError, match="Pixel Shift is off. Turn it on in the camera's menu, at 4 shots"):
        scanner.scan(shifted_roll(tmp_path / "Roll"), preset)
    scanner.camera.pixel_shift = 4  # the camera's on, the roll's off: one shot of a set would pass for an ordinary exposure
    with pytest.raises(CameraError, match="more than one shot for one release"):
        scanner.scan(Roll.open(tmp_path / "Other"), preset)


def test_calibration_takes_single_shots_only(shifting):
    scanner, _, _ = shifting
    with pytest.raises(CameraError, match="its Pixel Shift is on"):
        scanner.calibrate("Gold", BASE)


def test_a_pixel_shift_sessions_flat_field_keeps_the_first_shot_of_each_set(shifting, tmp_path):
    scanner, preset, _ = shifting
    roll = shifted_roll(tmp_path / "Roll")
    with sim.film_removed(scanner.camera):
        flat = scanner.capture_flatfield(roll, preset)
    assert 0.0 < flat.falloff() < 0.5 and Roll.open(roll.folder).flatfield
    frame = scanner.scan(roll, preset)
    render(roll, frame)
    with tifffile.TiffFile(roll.folder / "scans" / "Roll_001.tif") as tif:
        assert "flat-field corrected" in tif.pages[0].description


def test_the_command_line_scans_with_pixel_shift(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TETHERINVERT_HOME", str(tmp_path / "home"))
    assert cli(["--sim", "calibrate", "Portra", "--base", ",".join(map(str, sim.BASE_ROI))]) == 0
    monkeypatch.setenv("TETHERINVERT_SIM_PIXEL_SHIFT", "4")  # the camera's menu
    roll = tmp_path / "Roll"
    assert cli(["--sim", "scan", str(roll), "--preset", "Portra", "--pixel-shift", "4"]) == 0
    assert Roll.open(roll).pixel_shift == 4 and Roll.open(roll).frames[0].pixel_shift == 4
    assert cli(["--sim", "scan", str(roll), "--preset", "Portra"]) == 0  # kept for the roll
    assert [frame.pixel_shift for frame in Roll.open(roll).frames] == [4, 4]
    monkeypatch.setenv("TETHERINVERT_SIM_PIXEL_SHIFT", "0")
    assert cli(["--sim", "scan", str(roll), "--preset", "Portra", "--pixel-shift", "off"]) == 0
    assert [frame.pixel_shift for frame in Roll.open(roll).frames] == [4, 4, 0] and Roll.open(roll).pixel_shift == 0
    capsys.readouterr()
