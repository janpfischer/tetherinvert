# TetherInvert

Tethered film scanning: a camera photographs each negative under a known light, and every frame
becomes a calibrated flat positive.

## Language

### Capturing a frame

**Frame**:
One picture on the film, numbered as the film's edge prints it, and scanned into one master.
_Avoid_: image, negative

**Exposure**:
A frame recorded under one light: red, green, blue, white, the light's colour default, or the
operator's own light. It is one shot, or a pixel-shift set.
_Avoid_: shot (for the whole exposure), capture

**Shot**:
One release of the camera's shutter, giving one RAW file.
_Avoid_: exposure, capture, picture

**Pixel shift**:
The camera moving its sensor by a pixel (or half a pixel) between shots, so that every point of
the film is read through red, green and blue filters.
_Avoid_: high-res shot, sensor shift, multi shooting

**Pixel-shift set**:
The shots of one exposure taken with pixel shift, merged into that exposure with no colour
interpolated.
_Avoid_: series, sequence, group, burst

**RAW**:
A file of the sensor's own counts, with no white balance and no colour interpolated: the camera's
own file of a shot, or the one merged from a pixel-shift set.
_Avoid_: original, camera file

### Framing and focusing

**Live view**:
The camera's continuous picture of the film in the holder, shown in the window for framing,
focusing and drawing the film base rectangle. It is never scanned.
_Avoid_: preview, viewfinder

**Magnification**:
The camera showing part of its sensor in the live view at full detail, around a chosen point, to
focus on the grain.
_Avoid_: zoom (a zoom lens changes its focal length), crop

### Camera settings

**Camera test**:
Test shots that find out what one camera model does over the cable: which image quality brings its
RAW alone, which settings wait for its first shot, whether it shoots at the ISO it is set to.
_Avoid_: calibration (that is a film's), doctor (that checks the installation)

**Camera profile**:
What a camera test found for a camera model, applied every time that model connects.
_Avoid_: camera preset, camera settings

**By hand**:
A camera setting TetherInvert cannot change, so the operator sets it on the camera and keeps it:
the f-stop of a lens without electronic contacts, an ISO fixed on the camera's dial. A preset
records it, and every session reminds the operator of it.
_Avoid_: manual, fixed, locked

**Auto ISO**:
The camera choosing its own ISO for each shot while still reporting the one that was set. It is
switched off for as long as TetherInvert shoots, and put back as it was afterwards.
_Avoid_: ISO auto, auto sensitivity
