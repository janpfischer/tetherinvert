# Your rig

## The camera

| Setting | Value |
| --- | --- |
| USB mode | PC Remote (not Mass Storage or MTP) |
| Exposure mode | M. On a Nikon Z f, the shutter dial on **1/3 STEP**: on a marked speed the dial holds the shutter. |
| Image quality | RAW only. Once the camera is tested (below), TetherInvert sets it when the camera connects. |
| Save destination | Computer only, if you do not want a copy on the card. TetherInvert asks the camera for this; some bodies take it only from their own menu. Sony A6700: MENU → Network → Cnct./PC Remote → Remote Shoot Setting → Still Img. Save Dest. → Destination Only. `tetherinvert status` says what the camera does. |
| ISO, aperture | Under the live view, or on the camera. Calibration uses them as they are and the preset records them; a session puts the camera back on its preset's. A lens without electronic contacts, or an ISO the camera holds on its dial, is set *by hand*: the f-stop is asked for at calibration, and every session reminds you of both. |
| Auto ISO | Switched off while a calibration or a session runs, and back on afterwards. With it on, some cameras shoot at an ISO of their own while still reporting the one they are set to; TetherInvert checks the ISO the first RAW of every calibration and every frame was taken at, and stops when it is not the one set. |

When it connects, TetherInvert also picks the camera's largest live view.

### Testing the camera

Each camera does its own things over the cable, whatever its settings are called: a Nikon Z f sends a
JPEG for the choice named *NEF (Raw)* and its NEF alone for *NEF+Fine*, and lets its shutter be set
only after the first shot of each connection. **Cameras › Test connected camera…** finds this out once per camera
model, from a few test shots (no film or light needed; every shot is deleted, and ISO, aperture and
shutter are put back):

- which image quality brings the RAW alone, judged by what a shot brings;
- which settings can be set from here, and which only after a first shot;
- whether the camera shoots at the ISO it is set to, and which Auto ISO switch has to be off for that;
- whether it shows its live view on its own screen when asked, and gives it back (no shot needed):
  then **On camera** appears under the live view.

**Cameras** in the rail lists every camera tested, with what its test found. From then on, every time that model connects,
its image quality is set to RAW only as tested, without a shot. A camera that lets a setting be set only
after a first shot gets that shot, deleted, when a calibration or a session starts, or when you pick
that setting under the live view.

A camera that has not been tested is left as it is; the log says so once. After a firmware update the
log suggests testing again. The profiles are kept in `~/.tetherinvert/cameras.json`.

Currently the camera test can not detect if a camera supports pixel shift. If yours has it, tick **This camera has Pixel
Shift** there: **Roll** then offers [Pixel shift](pixel-shift.md) whenever that model is connected. It is kept
apart from the test, in `~/.tetherinvert/pixel-shift.json`.

### Under the live view

Many cameras lock their own controls while they are tethered. The row under the live view sets them
instead:

- **ISO** and **Aperture**: what the next calibration uses and records in the preset.
- **Shutter**: only how bright the live view is. Calibration finds the shutter itself.
- **Magnify**: how much the camera magnifies the live view, to focus on the grain. Double-click the
  live view to magnify there, at the step nearest 100 % (one sensor pixel per live-view pixel), and
  double-click again (or **Esc**) for the whole frame; **+** and **−** change how much. Magnified, the
  arrow keys, or the arrows at the edges of the live view, move the magnified part by half its width;
  no rectangle is drawn, and every shot shows the whole frame again first. Nikon, Sony and Canon cameras offer it; others show no
  Magnify.
- **On camera**: on a camera whose test found it can, the live view on the camera's own
  screen or viewfinder instead of *controlled by computer*, with its dials and buttons working. The
  window's live view stops meanwhile, since a camera shows it in one place at a time, and the row only
  shows what is set on the camera. Click **On camera** again to bring it back. Anything TetherInvert asks of
  the camera first takes it back by itself: a scan, a calibration, magnifying. Nikon cameras
  (tried on a Z f) and Canon cameras offer it; others show no such button.
- **Battery**: the camera's charge, as it reports it. From 20 % down it is shown in the warning
  colour and the log says so once: charge or change the battery before a long calibration or roll.

A value you pick shows *setting…* until the camera has taken it. One it refuses goes back, and the log
says why. A setting the camera holds (its dial) or does not report (a lens without contacts) is shown
and cannot be picked. While a session runs, the row shows the preset's settings and cannot be changed.

TetherInvert controls the camera through [libgphoto2](http://www.gphoto.org/proj/libgphoto2/support.php),
which supports many bodies from Sony, Canon, Nikon, Fujifilm and others.

On macOS the system camera service grabs a free camera and can hold it for minutes. The window keeps
the camera for as long as it is open, so prefer it to one-off commands. If the camera reads as in
use, unplug and replug the cable and quit Photos, Image Capture and sync clients.

## The light

- **Scanlight:** the data USB-C port (the other is power only), a power supply of at least 2 A.
  The window finds it within a few seconds, and shows its LED temperature under **Devices**.
- **Your own light:** see [Lights](lights.md#working-with-your-own-light): constant, fixed
  setting, no stray light.

Camera and light are connected separately: the window says which one is missing, and a cable that
comes loose costs only that device.

## The window

**Devices** at the foot of the rail shows what is connected.

<img src="img/devices.png" width="421" alt="The Devices popover beside the rail: Ready, the camera, the light and its LED temperature">

1. The chip: *Ready*, *Camera missing*, *Light missing*, *Camera and light missing*, or *Not needed
   here* on Develop, Finish and the list of presets.
2. The camera, the light and the light's LED temperature: green when connected, red *not connected*.
   With your own light the light reads *none: own light*.
3. What needs them: scanning, starting a session and calibrating.
4. The rail's dot: green or red where the devices are needed, grey where they are not.

## Checking it

**Help › Run Doctor…** shows what is installed and connected, takes one test shot, and says whether
the file decodes. Without the window, `tetherinvert doctor`
prints the same; close the window first then, as only one program can hold the camera.
