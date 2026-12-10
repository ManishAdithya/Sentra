# Sentra: security design, threat model and testing

This covers the desktop app (`sentra/`, `periocular/`). It describes what Sentra protects against, how it fails safe, what it cannot do, and how to test it on a real Windows PC.

## 1. What Sentra is for

Sentra is a convenience and deterrence layer on top of Windows' own lock screen. It locks the session when:
- you walk away,
- someone else sits down,
- it can't confirm it's you,
- its own monitoring stops working.

It also covers the screen when someone appears to be reading over your shoulder.

Unlocking is always Windows' job: PIN, password or Hello. **Sentra never unlocks anything.** The worst a fooled Sentra can do is fail to lock.

## 2. Threat model

| Adversary | In scope? | What Sentra does |
|---|---|---|
| Opportunist who sits at an unlocked PC after you leave | Yes | Away lock (10 s default), stranger lock (~3 s), unverified lock (60 s) |
| Colleague reading over your shoulder | Yes, best effort | Privacy shield based on attention: facing the camera, close enough, steady, for long enough |
| Someone holding up a printed photo or a phone picture of you | Partly | Passive blink tracking while guarding, plus an active blink challenge after 90 s without a blink; the frozen-frame check rejects perfectly static input |
| Pre-recorded or live video of you (a replay attack) | **No** | A video with natural blinks passes the RGB liveness checks. This needs depth or IR hardware. |
| Someone who knows your PIN | Not enough on its own | They still need your eyes. The PIN only keys the template transform. |
| Malware or a person running as your Windows user | **No** | It can stop Sentra, edit its settings, call DPAPI and read memory. Sentra doesn't try to hide or resist this (no stealth, no anti-uninstall). |
| Administrator or physical disk access, other user accounts | Templates are protected | DPAPI encrypts the store for your Windows account. Another account, or the disk on another PC, can't read it or change it unnoticed. |
| Screen capture or remote-control software | **No** | The privacy shield is a top-most window, not a capture-proof overlay. |

## 3. Architecture

```
CameraSource thread ──newest frame + time──▶ Engine thread ──events──▶ UI (Qt) thread
 (owns the device;                            (tracking, quality,        (window, tray, shield,
  a hung read only                             scoring, liveness,         challenge prompt,
  ages the frame)                              PresenceMonitor,           WATCHDOG)
                                               lock confirmation)
```

**`camera.py`**
- One owner of the webcam. Opening is retried a bounded number of times.
- Reports how old the latest frame is and why it failed.
- `FrozenDetector` flags pixel-identical frames over `frozen_s`. Real sensor noise keeps still scenes from being flagged.

**`tracking.py`**
- Tracks faces from frame to frame by box overlap and centre distance.
- The primary person is only replaced when they are gone, or when someone else is clearly and persistently closer.
- Every replacement is reported, and the scorer window is cleared.
- Onlooker attention per track uses head yaw, size relative to the owner, speed and persistence. Sensitivity is set in Settings.

**`quality.py`**
- Rejects dark, washed-out, flat, blurred or too-small eye crops before scoring.
- A rejected frame is "not scored". It never counts as a stranger.

**`scorer.py`**
- BioHash similarity over a sliding window of embeddings.
- Each embedding carries its capture time and its track.
- Scores use only fresh evidence (`score_max_age_s`, at least `min_window` frames) from one person.

**`monitor.py`**
- A pure, deterministic state machine on the monotonic clock. Its states:

  | State | Meaning |
  |---|---|
  | OWNER | Owner confirmed by fresh evidence |
  | CHECKING | Someone is there; identity not settled |
  | AWAY | Nobody there; away timer running |
  | STRANGER | Fresh evidence says it isn't the owner |
  | CHALLENGE | The owner must blink as asked |
  | CAMERA | No trustworthy picture; fail-safe timer running |
  | LOCKING | Lock requested, waiting for Windows to confirm |
  | LOCK_FAILED | Windows didn't lock; screen covered, retrying |
  | LOCKED | Windows confirmed locked |
  | PAUSED | The user paused guarding |

- The invariants are listed in the module docstring and tested.

**`engine.py`**
- Never analyses the same frame twice. Heartbeat on every iteration.
- Discards all evidence after sleep or wake (an iteration gap of 20 s or more), after a pause and after an unlock.
- Exceptions are logged. Three in a row end the thread, which the watchdog then sees.

**`winapi.LockRequest`**
- A lock is *requested*, then *confirmed* only when the Windows session reports locked.
- Retries are bounded. Failure is reported, never logged as a lock.

**UI watchdog (`window._watchdog`)**
- Triggers when the engine thread is dead, or its heartbeat is older than `watchdog_s`.
- Response: Windows is locked (fail safe), the event is logged and the engine is restarted.
- At most 3 restarts in 10 minutes. After that guarding stops, and the app says plainly that the screen is **not** protected.

**Privacy shield**
- One window per monitor, so mixed DPI and portrait screens work. It follows monitors being added, removed or resized.
- When a lock fails, the same windows become a cover that a click can't dismiss. Only the owner's fresh confirmation removes it.

**Presentation mode**
- Time-limited (30 or 60 minutes), shown on the home screen, in the tray and in the activity log.
- It suspends only the privacy shield. Locking keeps working.

## 4. Biometric template protection: what BioHashing does and doesn't give you

- **What's stored:** each profile has a random 16-byte salt and a 1024-bit code `sign(Q·e)`. `e` is the averaged periocular embedding and `Q` is a random orthonormal projection seeded by PBKDF2-SHA256(PIN, salt, 100 000 iterations).
  - No images or embeddings are stored.
  - Liveness frames and the camera feed stay in memory and are discarded.
- **Revocable and unlinkable:** a new salt or PIN gives an unrelated code. The evaluation shows about 0.50 similarity between two codes of the same person, the same as a stranger.
- **Not a cryptographic hash:**
  - The code is a *similarity-preserving* projection. Someone holding the code and the key (PIN + salt) can test candidate eye embeddings against it, and the projection leaks approximate information about `e`.
  - The PIN is short. 100 000 PBKDF2 iterations slow down guessing but don't prevent it.
  - Protection relies on the code, salt and PIN not all being available to an attacker together. That's why the store is DPAPI-encrypted and why the PIN is never stored.
- **Eye-movement check (`gaze_check`, on by default):** after the blink challenge, confirming it's you (to start guarding, add a look or revoke) shows a full-screen dot. It jumps between 5 random places over 6 s, and the eyes must follow it (gaze-to-dot correlation ≥ 0.5).
  - Why: a video of the owner replayed on a phone blinks and passed the blink challenge in the pilot, but it can't follow a dot it has never seen.
  - Pilot result (one person): following scored 0.70–0.87; a phone photo scored 0.09–0.12 and a phone video replay 0.11–0.24.
  - The dot is drawn on the screen showing the app; with a separate webcam on another monitor the eyes still move, but less.
  - **While guarding:** the dot also appears when a face comes back after the seat was empty for at least 5 s (`return_check_s`), or when a different tracked face appears. The first face just after arming or unlocking is exempt.
    - It closes this attack: the owner leaves, and someone holds up a phone replaying a video of them, then uses the laptop from behind it. The video matches and blinks, but can't follow the dot, so Windows locks within `gaze_challenge_s` (12 s, including 1.5 s to get ready).
    - Blinks don't pass a dot challenge.
    - Glancing away or looking down at a phone (seat still occupied) doesn't trigger it.
    - The periodic no-blink check (every 90 s without a natural blink) still asks for blinks only.
    - Remaining gap: a replay slid in front of the camera without the face ever being lost, and staying the same tracked face. The planned passive check (does the gaze follow the mouse and typing?) targets that.
- **Extra looks (glasses on / off):** a profile can hold up to 2 more codes under the same key, and the best match counts.
  - Why: in the volunteer pilot, the owner enrolled without glasses scored about 0.62 with glasses on, below the 0.69 bar, so they were rejected every time.
  - Adding a look needs a full verification first: PIN, the blink challenge, and a match against the current looks.
  - The new frames must come from the same face, never lost for more than 2 s and never jumping in place or size. The new code must also still resemble an enrolled one (similarity ≥ 0.55, against about 0.5 for a stranger). Together these stop someone from enrolling their own eyes after the owner has passed the check.
  - Revoking the profile removes every look.
  - Cost: each extra look gives impostors one more template to match, so FAR rises slightly. The volunteer analysis reports one look against all looks.
- **In memory while guarding:**
  - Held: the projection matrix `Q`, derived from the PIN, and the template bits.
  - Not held: the PIN, which is dropped right after arming.
  - A process-memory reader running as your user can obtain `Q`; that is outside the threat model.

## 5. Storage

- **Templates file (`db/templates.json`, `%LOCALAPPDATA%\Sentra\db` when installed)**
  - Format `sentra-store-2`. On Windows, DPAPI encrypts and authenticates it for the current user. Elsewhere it is stored with a SHA-256 checksum, which detects damage but not deliberate edits.
  - Writes go to a temp file, are read back and checked, then moved into place with `os.replace`.
  - Older plain stores are migrated automatically on first load, so no profile is lost.
  - A file that can't be read is renamed `*.corrupt-<time>` (never overwritten). The app then starts empty and says so.
- **Failed confirmations:** these are throttled per user. After 5 failures, waits run 30 s, 60 s, 120 s … up to 15 min. The throttle state is stored inside the protected file and uses wall-clock time so it survives restarts. A same-user attacker can reset it; that's accepted.
- **Adding and deleting profiles**
  - The first profile on a PC can be made freely. After that, a new profile is only offered once an enrolled person passes a full check (their PIN, a face match, blinks and the eye-movement dot). The approval lasts 5 minutes and covers one new profile.
  - Deleting a profile (Settings) asks for the same full check of that profile's owner, then removes its template and every look.
  - Both gates live in the app. Someone who can write to the templates file as the same Windows user can still bypass them; that matches the throttle note below.
- **Forgot PIN:** the PIN is never stored, so it can't be recovered. The owner proves who they are with their Windows sign-in instead: Windows Hello when set up (Sentra only gets "verified"), otherwise the standard Windows Security password box for the signed-in account (Windows checks it with `LogonUser`; the account's SID must match the one Sentra runs as; the password is wiped from memory straight after). That grants one reset within 5 minutes, in memory only. The owner then chooses a new PIN and enrols their eyes again; the old template and every extra look are replaced. Anyone who knows the Windows password can already unlock the PC, so this adds nothing for them. A failed Windows check counts toward the throttle. Not offered when approving someone else's new profile.
- **Wrong PIN:** each profile keeps a 12-bit PIN tag (PBKDF2, same cost as the template key). The PIN screen uses it to say "Wrong PIN" before the camera step, and a wrong PIN counts toward the throttle. It is deliberately short: a typo is caught 4095 times in 4096, but a stolen and decrypted profile file can't confirm a PIN offline, only narrow the guesses (about 1 in 4096 PINs share the tag). Profiles made before this get their tag at their next successful check.
- **PIN rules:** new profiles need at least 6 characters, not one character repeated, not a simple sequence, and not a common PIN. Existing 4-character PINs keep working, because the PIN is part of the template key.
- **Settings (`sentra_config.json`)**
  - Every value is validated and clamped on load, and written atomically.
  - A file that isn't valid JSON is set aside and the defaults are used.
  - Settings are not encrypted: the user is allowed to change them.
- **Audit log (`audit_log.jsonl`)**
  - Records events, reasons, scores, attempt counts and wall-clock timestamps.
  - Never records the PIN, images, embeddings or projection matrices.

## 6. Edge-case status

- **FIXED** means code plus a deterministic automated test.
- **MITIGATED** means it is handled, but the result depends on real-world signals.
- **REQUIRES VALIDATION** means it is implemented but must be checked on real hardware.
- **FUNDAMENTAL LIMITATION** means it can't be solved with an RGB webcam or within this threat model.

| Edge case | Status | Notes / test |
|---|---|---|
| Stale embeddings refreshing the owner | FIXED | `test_scorer_never_scores_from_stale_embeddings`, `test_engine_never_reuses_a_frame` |
| Two people's embeddings mixed | FIXED | `test_scorer_never_mixes_two_tracks`, `test_engine_new_person_in_front_resets_evidence` |
| Stranger inherits the owner state | FIXED | `test_identity_change_drops_owner_immediately`, tracker tests |
| Webcam unplugged, disabled or busy; open fails | FIXED (logic) / REQUIRES VALIDATION (real drivers) | `test_camera_open_failure_is_reported`, `test_engine_camera_loss_goes_to_camera_state_and_locks` |
| `cap.read()` hangs | FIXED | `test_hung_camera_read_cannot_block_and_is_detected` |
| Frozen or static camera | FIXED (identical frames) / MITIGATED (near-identical virtual cameras) | `test_frozen_detector_flags_identical_frames_only` |
| Engine crash, exception or deadlock | FIXED (engine side) / REQUIRES VALIDATION (UI watchdog on Windows) | `test_engine_thread_failure_is_visible`; watchdog exercised in an offscreen UI run |
| `LockWorkStation` not confirmed | FIXED | `test_lock_request_*`, `test_engine_reports_lock_failure_and_owner_uncovers` |
| Manual Win+L | FIXED | is_locked path; camera released, fresh grace after unlock |
| Wall-clock changes affecting timers | FIXED | every security timer uses `time.monotonic` |
| Sleep, hibernate, resume, lid | MITIGATED | iteration-gap detection discards evidence and shortens the grace (`test_engine_wake_from_sleep_discards_evidence`); Windows usually locks on resume anyway |
| Fast user switching, sign-out | MITIGATED | the session lock flag reads "locked"; the camera is released |
| Printed photo or still image | MITIGATED | blink challenge; frozen detection; `test_liveness_*` |
| Video replay, 3D masks | FUNDAMENTAL LIMITATION | needs IR or depth hardware |
| Prolonged eye closure, sleeping | FIXED | bounded by `unverified_s`, reported as "asleep" (`test_long_eye_closure_is_reported_as_asleep`) |
| Darkness, glare, blur, tiny eye region | MITIGATED / REQUIRES VALIDATION | quality gate only rejects extremes; thresholds need checking on real footage |
| Hands, phone or hair over the eyes | MITIGATED | eye-visibility check relative to the owner's own learned values; unscored, bounded by timers |
| Sunglasses | MITIGATED | can't be scored, so bounded by `unverified_s` (the owner is locked out until they're removed) |
| Masks | FIXED by design | periocular model (evaluation: 88.3% vs 87.6%) |
| Extreme head rotation | MITIGATED | pose gate: unscored, bounded |
| Owner leaning out, chair moved, clothes changed | MITIGATED | seat model learns only from fresh confirmed frames; seat occupancy never confirms identity |
| Onlooker vs passer-by vs person facing away | MITIGATED / REQUIRES VALIDATION | `test_onlooker_needs_attention_not_just_presence`; yaw is only an approximation of gaze |
| Someone slides into the seat without leaving the frame (same face track, no dot) | MITIGATED | swap check: the eye region is compared with the owner seen earlier this session (`swap_similarity` 0.80; one person stays above 0.86 within a session, `research/swap_calibration.py`); after a suspected swap only a familiar eye region or a score of owner_threshold + 0.08 confirms; `tests/test_swap.py` |
| Close relatives (eye region scores ~0.70-0.73) | MITIGATED / REQUIRES VALIDATION | at the default bar a relative can pass a start check. Swap check while guarding; Strict raises the owner bar to 0.76; a start match below 0.80 warns that the light is too poor to tell lookalikes apart. Seen with one relative on 2026-12-08; the volunteer study should include family members |
| People outside the camera's view | FUNDAMENTAL LIMITATION | |
| Multiple monitors, DPI, hot-plug | FIXED (code) / REQUIRES VALIDATION (hardware) | a shield window per screen, following screen changes |
| Screen capture or remote viewing of the shielded screen | FUNDAMENTAL LIMITATION | |
| Remote Desktop | MITIGATED | detected and shown as degraded; logged at arming |
| Virtual machines, virtual webcams | MITIGATED | static virtual cameras trip the frozen check; VMs are not detected specifically |
| Camera selection and switching | FIXED | Settings > Find cameras (only while not guarding); one owner of the device at a time |
| Corrupt or partially written store | FIXED | `test_damaged_store_is_quarantined_not_overwritten`, atomic writes |
| Legacy profile migration | FIXED | `test_legacy_store_is_migrated_without_losing_profiles` |
| PIN guessing | FIXED | throttling, `test_attempt_throttling_backs_off_and_resets`, `test_enrol_verify_throttle_and_revoke_through_auth` |
| Bad config values | FIXED | `test_config_validation_*` |
| Threshold calibration | NOT CHANGED | thresholds (0.69 / 0.66) come from earlier live traces; no new measurements, so no change |

## 7. Automated tests

```
python -m pytest tests -q          # 65 tests, no camera, models or Windows APIs needed
Sentra.exe --selftest out.txt      # packaged build: models, landmarker, UI modules, storage, fail-safe path
```

## 8. Manual Windows checklist

Run each with **Test mode on first** (Settings), then for real. Check the Activity page after each.

1. **Normal use:** work for 15 min; no lock, no shield, no blink prompt if you blink normally.
2. **Leave the desk:** locks about 10 s after the chair is empty. Head down at a phone must not lock within `unverified_s`.
   Looking at another monitor, the keyboard or out of the window (head or eyes) must never lock as "stranger"; only after `unverified_s` of not looking at the screen.
3. **Stranger sits down:** locks in about 3 s. The stranger never shows as "You".
4. **Owner and stranger swap quickly:** the stranger never inherits "You". Look for the identity change in the trace (`track` column).
5. **Owner and stranger both in view, stranger closer for over 1 s:** the scored person switches and the evidence resets.
6. **Eyes closed for over 60 s:** locks, and the activity log says "Eyes closed for a long time".
7. **Spectacles; sunglasses; hand over eyes; phone over face:** with spectacles the owner is still confirmed; the others leave the screen unscored and lock within 60 s.
8. **Lights off; strong backlight; switch a lamp on and off:** never "stranger" from bad light alone; locks if it lasts 60 s.
9. **Unplug the webcam while guarding:** "No camera" shows, one or more camera restarts are logged, and Windows locks within 20 s.
10. **Another app grabs the camera, or camera privacy is switched off:** same as step 9.
11. **Frozen camera** (OBS virtual camera showing a still image): "No camera" after about 6 s, lock after 20 s.
12. **Engine failure:** kill the engine thread with a debugger. Windows locks and guarding restarts; after 3 failures the app says it is NOT protected.
13. **Locking disabled** (`DisableLockWorkstation` policy on a test VM): "Windows didn't lock", the cover appears on every monitor and a click doesn't dismiss it; the owner's face removes it.
14. **Sleep and resume; lid close and open:** after waking, the owner must be confirmed within 20 s.
15. **Win+L and unlock:** the camera is off while locked; guarding resumes after unlock.
16. **Multiple monitors:** shield on every monitor, including after plugging one in, with mixed scaling and a portrait monitor.
17. **Shoulder surfing:** a colleague behind you, facing the screen, gets the shield in about 2 s. Someone walking past, or sitting nearby facing away, doesn't.
18. **Presentation mode:** no shield for the chosen time; the badge counts down; locking still works; it ends by itself.
19. **Remote Desktop session:** the home screen says protection depends on the camera.
20. **Presentation attacks (authorised test material only):** a printed photo and a phone photo trigger the blink challenge within 90 s and lock when it isn't passed. Record the results; a video replay is expected to pass (see §2).
21. **PIN throttling:** six wrong confirmations in a row bring up the wait message.
22. **Upgrade:** an old profile still works after updating, and `templates.json` is no longer readable as plain text.

## 9. Remaining limitations

- Only frames where the face points at the screen (head angle and iris gaze near the owner's usual) are scored. Someone who keeps their head turned is never scored as a stranger; a newly appeared face therefore has to be confirmed within `new_face_verify_s` (20 s) or the PC locks.

- A close relative can score above the default owner bar (0.69). In dim light the owner's own score drops to the same range (~0.70-0.76), so no single bar separates them there: the swap check and the weak-match warning help, Strict helps in good light. Switching the room lights off mid-session can trip the swap check for the real owner, who is then locked within `new_face_verify_s` unless the match is strong.
- RGB-only liveness can be beaten by video replay. The blink challenge needs the user to see the prompt, which is a top-most card on the primary monitor.
- Quality, onlooker and frozen-frame thresholds are conservative defaults and have not yet been measured on real footage.
- Sleep detection relies on an iteration gap. It does not listen for `WM_POWERBROADCAST`. Windows normally locks on resume, which Sentra respects.
- Seat occupancy is a colour-histogram cue. Similar clothing on a stranger can look "occupied", but that never confirms anyone, and the unverified timer still applies.
- The packaged build (`pyinstaller packaging\sentra.spec`) was rebuilt and `Sentra.exe --selftest` passed on 2026-12-05.
  It has not been run against a real webcam yet (see §8).
