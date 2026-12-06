# Periocular Biometric Authentication with Blink Liveness and Cancelable Templates

A complete, CPU-only biometric verification system that recognises a person from the **periocular region**
(eyes, eyelids, eyebrows and surrounding skin). It keeps working when the lower face is covered,
for example by a mask or helmet.

**Security features**

* **Challenge-response blink liveness**: defeats printed-photo and static-screen attacks.
* **Cancelable templates (BioHashing)**: only a 1024-bit (128-byte) code is stored. There is no image and no raw embedding. A stolen template can be revoked and reissued.
* **Two-factor**: biometric plus PIN. The PIN is the key that generates the user's private BioHash projection.
* **Account protection**: an existing username cannot be overwritten, and revoking a template requires passing verification as its owner.
* **Protected storage**: on Windows the template store is encrypted with DPAPI (tied to your Windows account), written atomically, and set aside rather than trusted if it is ever damaged.
* **Attempt throttling**: repeated failed verifications for a user bring in an increasing wait.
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
6. Revoke and re-enrol, then open the **Template vault** tab to show that the stored code changed completely.
   (`db/templates.json` itself is encrypted on Windows, so it no longer shows the code as plain text.)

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
* `db/` holds the template store and audit log; delete the folder to reset. A store written by an older version is converted to the encrypted format the first time it is opened. After that, older versions (Sentra 1.0) can't read it.

## 8. Sentra: identity-aware screen guard (Windows)

Win+L only protects you when you remember to press it. Bluetooth Dynamic Lock and presence sensors
lock when *nobody* is there, but they can't tell **who** is there. Sentra runs in the system tray and
watches the webcam at a few frames per second, using the periocular engine above. It still works
when you wear a mask.

| Situation | What Sentra does |
|---|---|
| You walk away (no face and the chair looks empty for `away_s`, default 10 s) | Locks Windows |
| You look down at your phone, at another monitor or out of the window | Nothing: only frames where you face the screen are scored, so a turned head or a sideways glance never counts as a stranger |
| Someone else sits down and faces the screen (match below `stranger_threshold` for `stranger_s`, 3 s) | Locks Windows |
| A face appears and isn't confirmed as you within `new_face_verify_s` (20 s), e.g. someone keeping their head turned | Locks Windows |
| You are not confirmed for `unverified_s` (60 s), e.g. a face kept hidden or turned away | Locks Windows |
| Your eyes stay closed (asleep at the desk) | Not scored; locks after `unverified_s` (60 s), and Activity says "Eyes closed for a long time" |
| No natural blink for `liveness_window_s` (90 s), e.g. a photo held up to the camera | Asks for 2–3 blinks within `challenge_s` (8 s); locks if they don't come |
| Someone behind you looks at the screen for `onlooker_s` (1.5 s) | Privacy shield on every monitor until they leave (click to hide for 60 s). People walking past or facing away are ignored |
| The camera is unplugged, blocked by another app, switched off in privacy settings or frozen | Shows "No camera", tries to reopen it, and locks after `camera_fault_lock_s` (20 s) |
| The guard itself stops working | A watchdog restarts it and locks meanwhile; after 3 failures the app says plainly that you are **not** protected |
| Windows doesn't actually lock (e.g. locking disabled by policy) | Retries, then reports "Windows didn't lock" and covers every screen until your face is confirmed |
| The PC sleeps and wakes up | Forgets everything seen before sleep; you must be confirmed within `resume_verify_s` (20 s) |
| You press Win+L yourself | Turns the camera off until you unlock, then resumes |
| Presentation mode is on | No privacy shield for up to 30 min (with a countdown badge); locking still works |
| Remote Desktop session | Warns that protection depends on the remote PC's camera |

You unlock with Windows' own PIN or Windows Hello as usual. Sentra only locks.

**Download:** the Windows app is on the [Releases page](https://github.com/ManishAdithya/Sentra/releases),
and the product site lives in `docs/` (served by GitHub Pages). Unzip it anywhere and run `Sentra\Sentra.exe`.

### What's new (December 2026)

**Security and reliability hardening** (details in [`SECURITY.md`](SECURITY.md), checklist in [`HARDENING_PLAN.md`](HARDENING_PLAN.md)):

* **Fresh evidence only.** Every face score carries a timestamp and belongs to one tracked person. Old frames expire after `score_max_age_s` (3 s), and all security timers use a monotonic clock, so a clock change can't stretch or skip them.
* **Face tracking.** A tracker follows each face over time. If someone else becomes the main face, all evidence is reset, so a newcomer never inherits your score.
* **Facing the screen.** Only frames where your head angle and eye direction (from the iris position) are close to your usual ones are scored. Looking away is "present, not scored", never "stranger".
* **Image quality gate.** Frames that are too dark, overexposed, blurred, low-contrast or too small are not scored, so bad light alone can't make you look like a stranger.
* **Camera health.** Capture runs on its own thread with frame-age and frozen-picture checks. A dead, blocked or frozen camera locks the PC after 20 s instead of silently leaving it open.
* **Verified locks.** After asking Windows to lock, Sentra checks that the session actually locked and retries; if it can't, it says so and covers the screens.
* **Watchdog.** The guard sends a heartbeat. If it stops, the app restarts it (up to 3 times) and locks meanwhile.
* **Liveness while guarding.** Natural blinks are tracked; without one for 90 s a blink challenge appears.
* **Smarter onlookers.** A second face only counts if it faces the screen, is close enough and stays for a while.
* **One shield per monitor.** Works with mixed scaling and follows monitors being plugged in or removed.
* **Sleep/resume, Remote Desktop and presentation mode** are handled (see the table above).
* **Encrypted profile.** Templates are encrypted with Windows DPAPI and written atomically; a damaged store is set aside and an old plain store is converted automatically.
* **PINs.** New profiles need a PIN of at least 6 characters that isn't trivial, and repeated wrong PINs bring in an increasing wait. Existing profiles keep their PIN.
* **Safe settings.** `sentra_config.json` is validated on load: out-of-range values are clamped and a broken file is set aside.

**App redesign**: particle-eye intro, a status orb that shows the current state, scan transitions,
new states on the Home and Activity pages, and new settings (camera list, onlooker sensitivity, blink
checks, presentation mode).

**Upgrading from 1.0:** your profile keeps working, and it is encrypted the first time the new version
opens it. After that, Sentra 1.0 can't read it, so delete any old copy of the app instead of running it.

**Still being tuned:** the image-quality, onlooker, frozen-camera and gaze limits are cautious
defaults that are still being checked on real webcam footage (see the manual checklist in `SECURITY.md`, section 8).
A video of your face played on a phone can fool any ordinary webcam; Sentra doesn't claim otherwise.

### Run from source

```bash
python -m sentra             # the desktop app: onboarding, enrolment, guarding, activity, settings
python -m sentra --dry-run   # test mode: logs "would lock" instead of locking
python -m pytest tests -q    # 72 unit tests (mocked camera, clock and Windows calls)
```

Double-clicking `Sentra.pyw` does the same without a console window. The app walks you through
creating a profile: a name, a PIN, and 20 camera views of your eye region. To start guarding you
confirm it's you with your PIN, a random blink challenge and a periocular match. Sentra then keeps
only the BioHash projection derived from your PIN, never the PIN itself. Every lock is written to
`db/audit_log.jsonl` (with the reason and whether Windows confirmed it) and shown on the Activity screen.

Settings in the app cover the common options: lock delay, stranger sensitivity, privacy shield and
onlooker sensitivity, blink checks, presentation mode, start with Windows, test mode and camera.
Everything else is in `sentra/config.py` and can be overridden in `sentra_config.json`. In test mode
every analysed frame is also appended to `db/sentra_trace.csv` (time, state, track, score, onlookers,
head pitch/yaw, gaze, seat similarity, eye-region checks, image quality, camera status, latency,
actions), so you can see your own score range and pick thresholds from data. Set `"trace": true` to
record it outside test mode too. In the installed app, settings and data live in `%LOCALAPPDATA%\Sentra`.

A packaged build can check itself without opening the camera: `Sentra.exe --selftest result.txt`
writes `ok` or the error.

```
sentra/monitor.py      presence state machine (pure logic, unit-tested)
sentra/scorer.py       timestamped, per-person sliding-window owner score
sentra/engine.py       camera loop: faces -> track -> quality -> score -> monitor -> lock / shield
sentra/tracking.py     face tracker and onlooker attention
sentra/quality.py      eye-region image quality gate
sentra/camera.py       capture thread, camera health and frozen-picture detection
sentra/security.py     PIN rules for new profiles
sentra/winapi.py       lock request + confirmation, lock state, Remote Desktop detection
sentra/config.py       settings with validation
sentra/app/            desktop app (PySide6): window and tray, pages, widgets, watchdog, camera workers
sentra/autostart.py    "Start with Windows" (per-user Run key)
periocular/securefile.py  DPAPI encryption, atomic writes, corruption handling
tests/                 unit tests (tests/test_monitor.py, tests/test_hardening.py)
packaging/sentra.spec  PyInstaller build:  pyinstaller packaging/sentra.spec  ->  dist/Sentra/Sentra.exe
tools/screenshots.py   renders every screen to PNG (used by the website)
docs/                  product website
SECURITY.md            threat model, edge cases and the manual test checklist
```

## Complete System Flowchart

Start at **Launch Sentra** and follow the arrows. This is a conceptual workflow based on the previously discussed architecture; exact transitions and failure policies have not been reverified against the latest source.

```mermaid
flowchart TD
 A([START: Launch Sentra]) --> B[Initialize desktop UI and load configuration]
 B --> C{Registered profile exists?}
 C -->|No| D[Create user profile and set PIN]
 D --> E[Initialize webcam]
 E --> F[Capture live video frames]
 F --> G[Detect facial landmarks]
 G --> H{Valid periocular region?}
 H -->|No| F
 H -->|Yes| I[Crop and normalize eye region]
 I --> J[Extract biometric features]
 J --> K{Enough valid samples collected?}
 K -->|No| F
 K -->|Yes| L[Aggregate biometric features]
 L --> M[Generate transformation using PIN and salt]
 M --> N[Generate BioHash template]
 N --> O[Store protected biometric profile locally]
 O --> P[Select registered profile]
 C -->|Yes| P
 P --> Q[Enter PIN]
 Q --> R{PIN verification successful?}
 R -->|No| Q
 R -->|Yes| S[Initialize authentication camera]
 S --> T[Capture periocular region]
 T --> U[Extract live biometric features]
 U --> V[Apply user-specific BioHash transformation]
 V --> W[Compare against enrolled template]
 W --> X{Biometric identity matches?}
 X -->|No| Y[Reject authentication]
 Y --> Q
 X -->|Yes| Z[Initiate blink-based liveness challenge]
 Z --> AA[Track eye landmarks and eye closure]
 AA --> AB{Valid blink detected within time limit?}
 AB -->|No| Y
 AB -->|Yes| AC[Authentication successful]
 AC --> AD[Activate Sentra Guarding Engine]
 AD --> AE[Initialize monitoring thread, buffers and timers]
 AE --> AF[Capture webcam frame]
 AF --> AG{Camera frame available?}
 AG -->|No| AH[Handle camera failure]
 AH --> AI[Apply camera failure security policy]
 AI --> AJ{Lock required?}
 AJ -->|Yes| LOCK
 AJ -->|No: Retry| AF
 AG -->|Yes| AK[Detect faces and facial landmarks]
 AK --> AL{Any face detected?}
 AL -->|No| AM[Start or update absence timer]
 AM --> AN{Absence exceeds allowed duration?}
 AN -->|Yes| LOCK
 AN -->|No| LOOP
 AL -->|Yes| AO[Locate periocular regions]
 AO --> AP{Usable biometric samples?}
 AP -->|No| AQ[Handle occlusion or poor frame quality]
 AQ --> AR{Grace period exceeded?}
 AR -->|Yes| LOCK
 AR -->|No| LOOP
 AP -->|Yes| AS[Crop and preprocess periocular regions]
 AS --> AT[Extract biometric embeddings]
 AT --> AU[Update sliding-window feature buffer]
 AU --> AV[Aggregate recent biometric features]
 AV --> AW[Apply BioHash transformation]
 AW --> AX[Compare with registered owner template]
 AX --> AY[Calculate and smooth similarity scores]
 AY --> AZ{Identity classification}
 AZ -->|High similarity| BA[Authorized owner recognized]
 AZ -->|Intermediate similarity| BB[Uncertain identity]
 AZ -->|Low similarity| BC[Unauthorized identity detected]
 BB --> BD[Start or update uncertainty timer]
 BD --> BE{Uncertainty persists beyond grace period?}
 BE -->|Yes| LOCK
 BE -->|No| LOOP
 BC --> BF[Start or update unauthorized presence timer]
 BF --> BG{Unauthorized presence confirmed?}
 BG -->|Yes| LOCK
 BG -->|No| LOOP
 BA --> BH[Reset applicable absence and identity timers]
 BH --> BI{Additional person detected?}
 BI -->|Yes| BJ[Evaluate onlooker protection policy]
 BJ --> BK[Activate privacy shield if required]
 BK --> LOOP
 BI -->|No| BL[Deactivate privacy shield if active]
 BL --> BM[Allow normal workstation access]
 BM --> LOOP
 LOOP{Guarding still enabled?}
 LOOP -->|Yes| AF
 LOOP -->|No| STOP[Stop monitoring and release webcam]
 STOP --> END([Return to Sentra dashboard])
 LOCK[Security threat confirmed] --> CA[Request native Windows workstation lock]
 CA --> CB[Windows lock screen activated]
 CB --> CC[Release webcam and suspend monitoring]
 CC --> CD[Wait for Windows session unlock]
 CD --> CE{Windows authentication successful?}
 CE -->|No| CD
 CE -->|Yes| CF[Resume Sentra guarding]
 CF --> AE
 classDef decision fill:#fff4cc,stroke:#ca8a04,color:#222
 classDef safe fill:#dcfce7,stroke:#16a34a,color:#222
 classDef danger fill:#fee2e2,stroke:#dc2626,color:#222
 classDef biometric fill:#ede9fe,stroke:#8b5cf6,color:#222
 classDef privacy fill:#ffedd5,stroke:#f97316,color:#222
 class C,H,K,R,X,AB,AG,AJ,AL,AN,AP,AR,AZ,BE,BG,BI,LOOP,CE decision
 class A,AC,BA,BH,BL,BM,CF safe
 class Y,BC,LOCK,CA,CB danger
 class G,I,J,L,M,N,T,U,V,W,Z,AA,AO,AS,AT,AU,AV,AW,AX,AY biometric
 class AM,AQ,BB,BD,BF,BJ,BK,AH,AI privacy
```

**Legend:** Green — authorized access/start; red — threat and locking; purple — biometric processing; yellow — decisions; orange — protective handling.
