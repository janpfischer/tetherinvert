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
