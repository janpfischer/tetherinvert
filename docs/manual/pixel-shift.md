# Pixel shift

Some cameras can move their sensor between shots. TetherInvert offers two sets:

- **4 shots**, a pixel apart: every point of the film is read through a red, a green and a blue
  filter, so no colour has to be interpolated. Under the red LED every pixel has its own red, where
  a single shot has red at a quarter of them and fills in the rest. The frame keeps the camera's
  size (6064 × 4040 on a Zf).
- **16 shots**: four such sets, each half a pixel from the others. Every set gives the picture in full
  colour, and the four together fill a grid twice as fine: twice the pixels each way (12128 × 8080,
  98 megapixels, on a Zf), four times the files and the time.

With Pixel shift on, TetherInvert takes every exposure as such a set, checks it, and merges it into
one RAW. Calibration, the flat field and everything after the scan work as without.

## What it needs

- **A camera with Pixel Shift** that libgphoto2 controls. TetherInvert places the shots of a set as
  the Nikon Z bodies take them (Zf, Z8, Z6III). A camera that moves its sensor in another order has
  every set refused as moved: see [below](#if-every-set-is-refused).
- **A still stand.** A set takes several seconds, sixteen shots longer, and anything that moves
  meanwhile (film, holder, stand, light) spoils it.
- **Time, disk and memory.** A merged exposure under one LED is about the size of one of the camera's
  RAWs with 4 shots, about four times that with 16; under white light or the colour default, three
  times as much again. A 16-shot frame takes several gigabytes of memory while it is rendered.

## Switch it on

Once per camera model: choose the camera under **Cameras** and tick **This camera has Pixel Shift**. A
camera does not say over the cable whether it has it, and the camera test cannot find it out. Until
then **Roll** does not show Pixel shift. The camera need not have been tested, and testing it again keeps the tick.

Then for a roll:

1. In the camera's menu, turn **Pixel shift shooting** on (Nikon: Photo shooting menu): **On
   (series)**, so it stays on, **4** or **16 shots**, the shortest delay and interval.
2. On **Roll**, under *Camera*, choose **Pixel shift: 4 shots per exposure** or **16 shots per
   exposure**, as many as the camera's, then start the session. The line above the button reminds
   you to set the camera.
3. Take the flat field as usual. Each release brings a set; TetherInvert keeps its first shot, since
   the bare light has no detail to gain.

**Calibrate with Pixel Shift off** in the camera's menu: calibration takes single shots.

## At each exposure

1. One release brings the set; the status line counts the shots in.
2. TetherInvert measures where each shot's picture lies against where the sensor should have put it,
   and how bright it is. A set that moved more than 0.3 px, or whose light changed by more than 2 %,
   is shot again, up to three sets; then the scan stops and says why, and keeps the last set's shots
   in `~/.tetherinvert/failed/pixel-shift/` (only that set). A set is never aligned instead: aligning
   would interpolate, which is what pixel shift avoids. With 16 shots the message says whether the
   shots of a four lay off, or the fours against each other.
3. A still set is merged into one RAW, `raw/Roll01_001_R.dng`, and its shots are deleted. The log says
   how still each set was.

A frame without detail to measure on, such as an empty one, is taken as it is; its light is still
checked.

## The files

- The merged RAW is a DNG without a mosaic. It holds only the colours its exposure is for: red for the
  red exposure, all three for white light and the colour default. It is the exposure's RAW like any
  other: frames are rendered from it, and **Clean RAWs** deletes it.
- The flat positive's description says *each a pixel-shift set of 4 shots* (or 16), and *TetherInvert
  Scan › Pixel shift* says *4 shots per exposure*, in Lightroom's Metadata panel too.
- Every frame records how it was shot, so a roll can mix frames with and without, and with 4 and 16.
  A roll continued starts with its own choice; change it on Roll to scan on otherwise. With a camera
  Pixel shift is not switched on for, it goes on in single shots, and Roll says so before you start.

On the command line, `--pixel-shift 4`, `16` or `off` on `scan` and `flatfield` sets it for the roll:
see [Command line](command-line.md).

## If every set is refused

| Message | What to do |
|---|---|
| *The camera sent 1 shot for one release, not 4: its Pixel Shift is off* | Turn Pixel Shift on in the camera's menu, at as many shots, or set Pixel shift off for the roll. |
| *The camera sent more than one shot for one release* | The camera's Pixel Shift is on, the roll's is not (or you are calibrating). Turn it off in the camera's menu, or choose Pixel shift on Roll (not shown there: [switch it on](#switch-it-on) for the camera first). |
| *The camera sent 16 shots for one release, not 4* | The camera and the roll are set to different sets: make them the same. |
| *The red pixel-shift set moved 3 times in a row* | Something moved while the sets were shot: the stand, the holder, the film, or a light that flickers. If the stand is still and every set is refused, the camera moves its sensor in another order: please [report it](troubleshooting.md#reporting-a-problem) with the camera's model and the shots kept in `~/.tetherinvert/failed/pixel-shift/`. |
