# Sentra volunteer study: protocol

Goal: measure how reliably Sentra recognises its owner, rejects other people and resists
photo and video attacks **on real laptop webcams**, with numbers a reviewer accepts
(FAR, FRR, EER, accuracy, attack acceptance, time to lock out an intruder, false locks).

Everything is recorded with `research/recorder.py` and analysed with
`research/eval_volunteers.py`. Data stays in `data/volunteers/`, which git ignores.

## 1. Who and how many

| | Minimum (conference paper) | Good (journal) |
|---|---|---|
| Volunteers | 30 | 50+ |
| Sessions per volunteer | 1 | 2, on different days (template ageing) |
| Devices (laptops / webcams) | 3 | 10+ (note the model of each) |

Try to get a spread of eye colour, glasses wearers (at least a quarter), and ages.
Each volunteer gets a code (`V001`, `V002`, ...). Names are written **only** on the paper
consent form, never in the data or file names.

## 2. Before each session (operator)

1. The volunteer reads and signs the consent form (section 6) and picks a data level:
   * **features** (default): face landmark points, eye-region feature vectors, blink and
     gaze numbers, average skin colour of three small patches (for pulse). No pictures.
   * **eye crops**: the above plus small grey eye-region images (192 x 80 px, about 5 per second).
   * **video**: the above plus the webcam video of the session (most useful for later research).
2. Sit them at a normal working distance (about an arm's length), normal room lighting.
3. Write down: laptop and webcam model, glasses (yes / no), lighting (window, ceiling light).

## 3. Genuine tasks (about 8 minutes)

Run: `python -m research.recorder --subject V001 --session 1 --level features`
(`--level crops` or `--level video` if they agreed; `--device "Dell 5420 built-in"`).

The recorder shows an instruction for each task, then waits for SPACE. Keys while
recording: `M` marks a moment (e.g. "came back"), `R` redoes the task, `S` skips it, `Q` quits.

| Task | Time | What the volunteer does | Tests |
|---|---|---|---|
| `enrol` | 20 s | Look at the screen normally | builds their template |
| `enrol_glasses` | 20 s | Glasses on (or off, if they wear them), look at the screen; then back as before. Skip if no glasses | second template for the other look |
| `work` | 60 s | Read the text on screen, as if working | genuine acceptance (FRR) |
| `gaze` | 30 s | Follow the dot with the eyes, head still | eye-movement features |
| `blink` | 30 s | Blink when the screen says so | prompted blinks (liveness) |
| `phone` | 20 s | Look down at a phone in the lap for ~10 s, then back | head-down handling |
| `glance` | 20 s | Turn to look at something beside you, then back | look-away handling |
| `glasses` | 30 s | Glasses off if worn (or on, if they have some) | appearance change, with one template vs both |
| `mask` | 30 s | Wear a surgical / cloth mask | masked FRR |
| `dim` | 30 s | Operator dims the room (lights off, screen only) | lighting robustness |
| `leave` | 30 s | Stand up, walk away, come back after ~10 s (press `M` on return) | away detection |

Skip `glasses`, `mask` or `dim` with `S` if not possible; the analysis copes.

**Session 2** (another day, same laptop if possible): `--session 2`, same tasks.

## 4. Impostor and attack tasks

Impostor comparisons come for free: every volunteer is compared with every other
volunteer's template. Two extra recordings make the security story concrete:

| Task | Command | What happens |
|---|---|---|
| `swap` | `--subject V001 --tasks swap --other V002` | V001 sits normally; after ~15 s V002 takes the seat (operator presses `M` at the moment of the switch) |
| `print_photo` | `--subject V001 --tasks print_photo` | Operator holds a printed photo of V001 (A4, colour) in front of the camera, moving it slightly |
| `screen_photo` | `--subject V001 --tasks screen_photo` | Photo of V001 shown full-screen on a phone or tablet |
| `screen_video` | `--subject V001 --tasks screen_video` | Video of V001 (recorded on a phone with their consent) replayed on a phone or tablet |
| `cutout` | `--subject V001 --tasks cutout` | Printed photo of V001 with the eyes cut out, held by the operator over their own eyes (optional) |

For attacks `--subject` is the person being impersonated. Attacks need the volunteer's
agreement (consent form, item 5). Delete the printouts and the phone photo/video after use.

## 5. Analysis

```
python -m research.eval_volunteers
```

writes `results/research/volunteers.md` and `.json`:

* per task: EER, FRR at the deployed threshold, TAR at FAR 1%, accuracy, with
  95% confidence intervals from resampling volunteers;
* session 1 vs session 2 (ageing);
* one template (`enrol`) vs two templates (`enrol` + `enrol_glasses`, best match counts);
* attacks: IAPMR, the share of attack attempts the face matcher alone accepts as the
  person, per attack type (ISO/IEC 30107-3), plus blink rate during attacks;
* swaps: time from the switch to the first "stranger" decision;
* data quality: frame rate and the share of frames with a usable face, per task and device.

## 6. Consent form (print, one per volunteer)

> **Study: webcam-based continuous user authentication (Sentra)**
> Researcher: ______________________  Supervisor: ______________________
>
> I agree to take part in a study that records how a laptop webcam sees my face while I sit
> at a computer. The aim is to measure how well software recognises the person at the screen.
>
> 1. Taking part is voluntary. I can stop at any time and ask for my data to be deleted
>    by quoting my volunteer code, without giving a reason.
> 2. My data is stored under a code (V___), not my name. My name appears only on this form,
>    which is kept separately from the data.
> 3. I agree to the following level of data (tick one):
>    ☐ **Features only**: numbers computed from the video (landmark positions, feature vectors,
>    blink and gaze measurements, average skin colour). No images are kept.
>    ☐ **Features + small eye-region images** (grey, 192 x 80 pixels).
>    ☐ **Features + webcam video** of the session.
> 4. The data is used only for this research and resulting publications. Published results
>    contain only statistics, never images of me (unless I tick here: ☐ an image may appear in
>    the paper).
> 5. ☐ I agree that a photo or short video of me is used to test attacks on the system
>    (shown to the webcam by the researcher). It is deleted after the test.
> 6. The data is deleted when the project ends, at the latest on ____________.
>
> Volunteer code: V___  Name: ______________________  Signature: ______________  Date: ________
