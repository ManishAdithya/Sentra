# Periocular Biometric Authentication with Blink Liveness and Cancelable Templates

A complete, CPU-only biometric verification system that recognises a person from the **periocular region**
(eyes, eyelids, eyebrows and surrounding skin). It keeps working when the lower face is covered,
for example by a mask or helmet.

**Security features**

* **Challenge-response blink liveness**: defeats printed-photo and static-screen attacks.
* **Cancelable templates (BioHashing)**: only a 1024-bit (128-byte) code is stored. There is no image and no raw embedding. A stolen template can be revoked and reissued.
* **Two-factor**: biometric plus PIN. The PIN is the key that generates the user's private BioHash projection.
* **Account protection**: an existing username cannot be overwritten, and revoking a template requires passing verification as its owner.
* **Audit log**: records every enrolment, verification and revocation, including refused attempts.

Everything is free. The training/evaluation data is LFW (public, downloaded automatically by scikit-learn),
the face-landmark model is Google MediaPipe (Apache-2.0), and the deep backbone is Meta DINOv2-small (Apache-2.0), run through ONNX Runtime.
No GPU and no PyTorch are needed.

---

## 1. Pipeline

```
 webcam frame
     │
     ▼
 MediaPipe Face Landmarker (478 landmarks)
     │                    │
     │                    └──► Eye Aspect Ratio ──► Blink challenge (liveness)
     ▼
 Geometric normalisation: rotate eyes horizontal, scale to fixed inter-ocular distance,
 crop 2.2 × 0.92 IOD around both eyes + brows  →  192×80 grayscale, CLAHE
     │
     ├──► Hand-crafted: multi-scale uniform LBP (8,1)+(16,2) on a 4×8 grid + HOG
     │         └─► sqrt → PCA (whitened, 300) → LDA (16-D)     ┐
     │                                                          ├─► fused, L2-normalised embedding
     └──► Deep: DINOv2-small ViT (frozen) → CLS + mean + 2×6    │
               spatial token grid → PCA (whitened, 300) → LDA (16-D) ┘
                                                  │
                         user PIN + random salt ──┤ PBKDF2 → seed → random orthonormal projection
                                                  ▼
                               BioHash: 1024 sign bits ──►  compare by Hamming similarity
```

The PCA+LDA projections are learned once, on LFW training identities. New users are enrolled
**without retraining**: enrolment simply stores their BioHash.

## 2. Install (Windows / macOS / Linux, Python 3.9–3.12)

```bash
pip install -r requirements.txt
```

The repository already contains the trained projection matrices and models (`models/`).
You only need the dataset if you want to re-run the evaluation.

## 3. Run the console (recommended)

```bash
python server.py         # opens http://localhost:8000 in your browser
```

Click **Turn on camera** and allow camera access. Everything runs locally; the browser only sends frames to this program on your own computer.

| Tab | What it shows |
|---|---|
| **Scanner** | Live camera with only the eye band lit, landmarks, iris rings, eye-openness graph, the aligned crop the model sees, the pipeline steps, and the match score against the threshold. Enrol / Verify / Revoke buttons (or keys E / V / R). |
| **Template vault** | Each person's stored 1024-bit code as a 32x32 grid. "Last verification" colours the bits that agreed or differed; "Before vs after revoke" shows that a reissued code shares only about 50% of bits with the old one. |
| **Evaluation** | Key results, the full results table and the figures. |
| **Audit log** | Every enrolment, verification and revocation, including refused attempts. |

### Classic OpenCV window (backup)

```bash
python app.py            # --camera 1 for an external webcam
```

| Key | Action |
|---|---|
| **E** | Enrol: type a NEW username (an existing one is refused) and a PIN on screen, then look at the camera (20 good frames are captured, blinks are skipped automatically) |
| **V** | Verify: type username and PIN, then blink the number of times shown within 5 s |
| **R** | Revoke a template: type username and PIN, then pass the blink + face check. Only the owner can revoke. Re-enrol afterwards to reissue |
| **P** | Show/hide the aligned periocular crop |
| **Q** | Quit |

Suggested demo script:

1. Enrol yourself without a mask.
2. Verify without a mask → granted.
3. Put on a mask and verify → still granted.
4. Hold up a printed photo or a phone photo of yourself → "liveness failed".
5. Let a friend try your username and PIN → "biometric mismatch".
6. Revoke and re-enrol, then open `db/templates.json` to show that the stored code changed completely.

`db/audit_log.jsonl` shows every attempt with its score.

**Backup demo without a webcam:**

```bash
python scripts/demo_offline.py
python scripts/demo_offline.py --enrol me1.jpg me2.jpg --probe me3.jpg friend.jpg --mask-probe
```

## 4. Reproduce the evaluation

```bash
python scripts/prepare_lfw.py          # downloads LFW (~230 MB) and makes aligned crops (+ synthetic masks)
python scripts/extract_features.py     # LBP/HOG + DINOv2 descriptors (~20 min on a laptop CPU)
python scripts/evaluate.py             # DET curves, EER, BioHash security analysis -> results/
python scripts/liveness_attack_test.py 100   # simulated printed-photo attacks against the blink check
python scripts/train.py                # fits the deployed projections on all identities -> models/
```

## 5. Project structure

```
periocular/detect.py      landmarks, alignment, periocular & face crops, EAR, synthetic masks
periocular/features.py    LBP/HOG descriptor, DINOv2 ONNX descriptor, PCA+LDA projector
periocular/biohash.py     cancelable templates (PBKDF2 key derivation, random projection, Hamming)
periocular/liveness.py    adaptive blink counter + random blink challenge
periocular/system.py      enrol / verify / revoke, template store, audit log
server.py                 web console backend (FastAPI + WebSocket)
web/index.html            web console interface
periocular/session.py     real-time capture session used by the console
app.py                    classic OpenCV webcam application (backup)
scripts/                  data preparation, feature extraction, evaluation, training, tests
results/                  figures and numbers used in the report
```

## 6. Results (LFW, 183 unseen people, mean of 3 identity-disjoint splits)

| System | EER, no mask | EER, mask |
|---|---|---|
| Face, trained without masks (conventional) | 11.2% | **29.9%** |
| Face, retrained with masked images | 11.1% | 12.3% |
| **Periocular, fused LBP+HOG + DINOv2 (this system)** | **11.7%** | **12.4%** |

| Security test | Result |
|---|---|
| Printed-photo attacks passing blink liveness (100 simulated) | 1 (APCER 1%) |
| Genuine blinks detected (synthetic, 15 and 30 fps) | 100% |
| BioHash EER, impostor holds the stolen PIN | 12.5% (vs 12.2% unprotected) |
| BioHash EER, PIN kept secret | 3.5% |
| Same person, old vs reissued template | similarity 0.502 (a stranger: 0.500) |

Full tables: `results/results.md`. Figures: `results/*.png`.

## 7. Notes

* The decision threshold (`models/config.json`, `biohash_threshold`) is set so that only 1% of impostors pass even if they know the PIN. If your webcam rejects you too often, lower it slightly (e.g. 0.66); `db/audit_log.jsonl` shows your scores.
* `db/` holds the template store and audit log; delete the folder to reset.

## 8. Sentra: identity-aware screen guard (Windows)

Win+L only protects you when you remember to press it. Bluetooth Dynamic Lock and presence sensors
lock when *nobody* is there, but they can't tell **who** is there. Sentra runs in the system tray and
watches the webcam at a few frames per second, using the periocular engine above. It still works
when you wear a mask.

| Situation | What Sentra does |
|---|---|
| You walk away (no face and the chair looks empty for `away_s`, default 10 s) | Locks Windows |
| You look down at your phone (face hidden or tilted, but the seat still looks like you) | Nothing: not scored, not "away" |
| Someone else sits down (match below `stranger_threshold` for `stranger_s`, 3 s) | Locks Windows |
| You are not confirmed for `unverified_s` (60 s), e.g. a face kept hidden | Locks Windows |
| Someone appears behind you for `onlooker_s` (1.5 s) | Shows a privacy shield until they leave (click to hide for 60 s) |
| You press Win+L yourself | Turns the camera off until you unlock, then resumes |

You unlock with Windows' own PIN or Windows Hello as usual. Sentra only locks.

**Download:** the Windows app is on the [Releases page](https://github.com/ManishAdithya/sentra/releases),
and the product site lives in `docs/` (served by GitHub Pages).

**Run from source:**

```bash
python -m sentra             # the desktop app: onboarding, enrolment, guarding, activity, settings
python -m sentra --dry-run   # test mode: logs "would lock" instead of locking
```

Double-clicking `Sentra.pyw` does the same without a console window. The app walks you through
creating a profile: a name, a PIN, and 20 camera views of your eye region. To start guarding you
confirm it's you with your PIN, a random blink challenge and a periocular match. Sentra then keeps
only the BioHash projection derived from your PIN, never the PIN itself. Each score averages the
last `window` frames, and the window is cleared whenever the face leaves, so a newcomer never
inherits your score. Every lock is written to `db/audit_log.jsonl` and shown on the Activity screen.

Settings in the app cover the common options: lock delay, stranger sensitivity, privacy shield,
start with Windows, test mode and camera. Everything else is in `sentra/config.py` and can be
overridden in `sentra_config.json`. In test mode every analysed frame is also appended to
`db/sentra_trace.csv` (time, state, score, onlookers, head pitch/yaw, seat similarity, eye-region skin
share and pattern match, actions), so you can see your own score range and pick thresholds from data.
Set `"trace": true` to record it outside test mode too. In the installed app, settings and
data live in `%LOCALAPPDATA%\Sentra`.

```
sentra/monitor.py      presence state machine (pure logic, unit-tested in tests/test_monitor.py)
sentra/scorer.py       sliding-window owner score under the owner's BioHash key
sentra/engine.py       camera loop: faces -> score -> monitor -> lock / shield; pauses while Windows is locked
sentra/app/            desktop app (PySide6): window and tray, pages, custom widgets, camera workers
sentra/winapi.py       LockWorkStation and lock-state detection
sentra/autostart.py    "Start with Windows" (per-user Run key)
packaging/sentra.spec  PyInstaller build:  pyinstaller packaging/sentra.spec  ->  dist/Sentra/Sentra.exe
tools/screenshots.py   renders every screen to PNG (used by the website)
docs/                  product website
```
