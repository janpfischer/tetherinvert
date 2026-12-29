# Developing

Every frame is scanned flat: the master, with nothing clipped and no curve
([why](concepts.md#4-scan-flat-the-master)). On **Develop** you develop each frame from it: a starting
point and a few corrections, seen on screen at once. On **Finish** you then print the whole roll in one
go into `prints/` ([Finishing the roll](finishing.md)).
The flat scans stay as they are. The camera and the RAW files are not needed for any of this.

Best done once the roll is scanned. It works the same during a session, on any frame you open.

## 1. Open the first frame

Click frame 1 in the strip, or **Develop** in the rail (it opens the frame you looked at last).

![A frame open on Develop, its corrections in the column beside it](img/develop-1-frame.png)

1. The strip. **← / →** go to the previous and next frame.
2. What is shown: the frame, its base, and that a double-click shows it at 100 %.
3. **The base**: what the frame is developed from (below). **↑ / ↓** step through them.
4. **Black, grey and white**: three handles under the frame's histogram (below).
5. **The corrections**: − and + for each, the value between them. Left of them each correction's keys
   and a gauge showing which way it moves the picture.
6. **Hold** and **Match the roll**, and **Copy**, **Paste** and **To all frames…** (below).
7. The rail's **Develop** counts the frames due for a print.

The frame is always shown as its print will be.

## 2. Choose the base

- **Flat:** the scan as it is (the default). Milky: black at 10 %, white at 75 %.
- **Conv** (Converted): black set at the picture's own darkest tone, in every channel: the step you
  would otherwise do by hand with Lightroom's tone curve, channel by channel. White stays at 75 %.
- **Conv + W** (Converted + white): the same, and the brightest tone taken up to 98 %.

Compare them with **↑ / ↓**: the corrections stay the same, only the starting point changes.

## 3. Set black, grey and white

<img src="img/develop-2-handles.png" width="381" alt="The three handles under the histogram, grey dragged to the left, Conv marked with a dot">

The histogram shows the picture's tones by their density on the film, from the film base on the left
(dark) to the densest tone on the right (light). Under it are three handles (**2**):

- **Black:** what lies left of it becomes pure black.
- **Grey:** the tone it is on comes out in the middle. It lightens or darkens the midtones; black and
  white stay exactly where they are.
- **White:** what lies right of it becomes pure white.

**In the picture:** press on a tone and drag it **up to make it lighter, down to make it darker**. The
yellow line in the histogram shows the tone under the pointer and names what a drag would move: the
shadows (black), the midtones (grey) or the highlights (white).

**On the histogram:** drag a handle. To the **right is darker**, to the left lighter.

- With **Shift** a drag is five times finer.
- While you drag, what is cut to pure black is shown blue, what is cut to pure white red. Untick
  **Clipping visualisation** under the values to drag without the colours.
- A **double-click** on a handle puts it back where the base has it (the small tick); **Reset** beside the
  values, or a click on the chosen base, puts back all three. **X** takes back all corrections.

The base is where the handles start. With one moved, the base stays chosen and gets a dot (**1**): it still
decides the colour balance: the handles move all colours alike, and what is neutral stays neutral. The values are counted from the base, in
hundredths of the film's density range. Each base keeps its own handles while the roll is open, so
**↑ / ↓** lose nothing.

At 100 % dragging moves the picture; double-click back to drag tones.

## 4. Correct

Press the keys (or click − and +). The picture follows at once.

<img src="img/develop-3-corrected.png" width="381" alt="Frame 1 on Conv with D +2, M −1 and contrast −1">

Here the frame is on **Conv** (**1**), two steps denser (**2**, D +2), one step less magenta (**3**,
M −1) and a little softer (**4**, contrast −1).

| Key | Does |
|---|---|
| **Q** / **A** | D: density, + darker |
| **W** / **S** | C: + more cyan, − more red |
| **E** / **D** | M: + more magenta, − more green |
| **R** / **F** | Y: + more yellow, − more blue |
| **G** / **Shift+G** | contrast harder / softer |
| the key right of **T** / with **Shift** | saturation more / less: **Y** on a US keyboard, **Z** on a German one |
| **T** / **Shift+T** | tone: Standard, All Hard/Soft, Highlight Hard/Soft, Shadow Hard/Soft |
| **H** | Hold: frames without corrections of their own get these, new scans too |
| **X** | take the frame's corrections back, black, grey and white included |
| **⌘C** / **⌘V** | copy the frame's base and corrections / paste them on another |
| **⇧⌘V** | paste only the base and black, grey and white |
| **C** (hold) | compare: the frame without its corrections |
| **↑ / ↓** | the base |
| **← / →** | previous, next frame |

The controls are modelled on the Fujifilm Frontier SP-3000's, with finer steps: one D step is about
1/16 stop. There is no sharpening, and no curve but the one you make with grey, contrast or tone.
**Reset X** takes them back. Everything is saved in the roll as you go.

On a black-and-white frame C, M, Y and saturation are greyed out.

## 5. The next frame

Press **→** and repeat. To take a frame's look along (its corrections, and black, grey and white):

- **To one frame:** **⌘C** (**Copy**) on the one, **⌘V** (**Paste**) on the other. It gets the base and all
  corrections, in place of its own. **⇧⌘V** pastes only the base and the three handles, and its density,
  colour, contrast, saturation and tone stay. This works from one roll to another too.
- **To the next frames:** with **Hold** on (**H**), a frame that has no corrections of its own starts
  with the held ones, so a run of similar frames needs only the odd touch.
- **To the whole roll:** **To all frames…** gives this frame's corrections to every frame, after asking.

The handles are counted from the base, so the same values follow each frame's own darkest and
brightest tone. That is why their base goes along with them; without moved handles, Hold and
**To all frames…** leave each frame the base it has.

## 6. Print the roll

When the frames are developed, open **Finish** and print them: see
[Finishing the roll](finishing.md#prints).

## Match the roll

**Match the roll** develops every frame with the same black and white points (the median over the
roll), so colour and density agree from frame to frame. Off, each frame uses its own. Turn it on for a
roll shot in the same light, or when frames have nothing black in them (fog, snow, a wall): a frame's
own black point is only right when the frame holds something black. Changing it makes every print due.

## What is in the files

**The flat scan** (`scans/`). Per channel, the frame is stretched in log density between the film base
(from the preset) and the densest tone in the picture, then inverted: film base at 10 %, the densest
tone at 75 %, no contrast curve. Tagged gamma 2.2.

**The print** (`prints/`). The flat scan developed with the frame's base and corrections, at full
size, the same way as the picture on screen.

**The print as JPEG** (`prints-jpeg/`, if chosen on Finish). The same print in 8 bits for sharing:
converted to sRGB, at the quality and size chosen, with the same metadata.

**The linear negative** (`negative/`, if chosen). The merged exposures as the sensor recorded them: no
white balance, no inversion. Tagged gamma 1.0.

The TIFFs are 16-bit, losslessly compressed, with an ICC profile (sRGB primaries; ProPhoto, for
stronger colour, from the command line: `tetherinvert render <roll> --primaries prophoto`), and the
roll's [metadata](metadata.md). The primaries are a convention, not a measurement of the light and
sensor.
