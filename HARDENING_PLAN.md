# Sentra hardening plan

Persistent checklist for the security / reliability hardening of the desktop app (`sentra/`, `periocular/`).
The website (`docs/`, `web/`) is out of scope. Status: `[ ]` todo, `[~]` in progress, `[x]` done and tested.

## Phase 1: audit (done)

Findings that drive the work below:

| # | Finding (root cause) | Where |
|---|---|---|
| A1 | The scorer's sliding window kept embeddings with no timestamp. After the owner looked away, the next scoreable frame was averaged with old embeddings, and `last_owner` could be refreshed by stale evidence. | `scorer.py`, `engine._observe` |
| A2 | `cap.read()` ran on the engine thread. A hung driver froze the whole loop, so no timer ran and the UI kept showing the last state. A failed read only produced a toast every 2 s; it never locked. | `engine._run` |
| A3 | No frozen-frame check. A camera returning the same frame looked like a perfectly still owner. | `engine` |
| A4 | Exceptions in the engine thread killed it silently. The UI kept reporting "guarding". | `engine._run`, `window` |
| A5 | `LockWorkStation()` was assumed to work. The log said "locked", and the engine waited 5 s and resumed even if Windows never locked. | `engine._lock` |
| A6 | "Closest face = primary" each frame. When a stranger leaned in closer than the owner, the window mixed both people's embeddings. | `engine._observe` |
| A7 | Every second face larger than 25 px IOD counted as an onlooker, so people walking past or facing away triggered the shield. | `engine._observe` |
| A8 | Wall-clock `time.time()` drove all security timers, so a clock change could stretch or skip them. | `engine`, `monitor` callers |
| A9 | The shield was one window over the union of screen geometries. That breaks with mixed DPI, and monitors added later are not covered. | `window.Shield` |
| A10 | The template store was plain JSON written in place. A crash mid-write corrupted it, and there was no corruption handling. | `periocular/system.TemplateStore` |
| A11 | No PIN attempt throttling. New profiles accepted 4-character PINs. | `PinPage`, `ProfilePage`, `window` |
| A12 | No handling of sleep/resume. Observations from before sleep stayed in the window. | `engine` |
| A13 | No liveness after arming. A photo could hold the session once guarding had started. | `engine` |
| A14 | No image-quality gate. Dark or blurred frames scored like strangers and could start the stranger timer. | `engine._observe` |
| A15 | Config was loaded without validation. A bad value (for example `fps: 0`) could break the engine. | `config.py` |

## Phase 2: critical (P0)

- [x] A1: timestamped observations in the scorer, `score_max_age_s`, and owner confirmation only from fresh evidence
- [x] A2: camera capture on its own thread with frame age, bounded reopen attempts, a camera-fault state and a fail-safe lock
- [x] A3: frozen-frame detector using pixel difference over time plus capture timing
- [x] A4: engine heartbeat, exception capture, a UI-side watchdog, bounded restarts and a fail-safe lock
- [x] A5: lock request, then confirmation by polling the session state, with bounded retries and a lock-failed state (shield shown as a fallback)
- [x] A6: IoU/centre face tracker. A primary-track change resets the scorer and drops the owner state.

## Phase 3: biometric reliability (P1)

- [x] A14: eye-region quality gate (dark, overexposed, blurred, low contrast, too small)
- [x] Prolonged eye closure: an unverified lock while the eyes are closed is reported as "asleep"
- [x] Seat model learns only from fresh confirmed frames (already confirmed-only; add freshness)
- [x] Hysteresis: owner needs fresh evidence; borderline scores keep the state; minimum fresh evidence count

## Phase 4: liveness and onlookers (P1)

- [x] A13: passive blink tracking while guarding. With no blink for `liveness_window_s`, the engine raises an active challenge at a higher fps; failing it locks.
- [x] A7: per-track attention for onlookers (facing the camera, size relative to the owner, slow-moving, persistent)

## Phase 5: Windows and storage (P1)

- [x] A8: monotonic clock for every security timer; wall clock kept only for logs
- [x] A12: detect suspend/resume through a loop time gap; invalidate evidence; shorter re-verify grace
- [x] A9: one shield window per screen, following screens being added or removed
- [x] Remote Desktop detection: a warning that protection is degraded
- [x] Presentation mode: time-limited shield suspension, a visible badge and audit logging
- [x] A10: atomic writes, DPAPI protection on Windows, corruption quarantine and legacy migration
- [x] A11: PIN throttling with backoff; new PINs at least 6 digits and not trivial
- [x] A15: config validation and clamping; a corrupt config is set aside

## Phase 6: UI

- [x] New states (camera, fault, locking, lock_failed, challenge) in the orb, home page, tray and activity log
- [x] Settings: camera list, onlooker sensitivity, presentation mode, liveness checks
- [x] Challenge prompt window

## Phase 7: tests, packaging, docs

- [x] Unit tests for every item above (mocked camera, clock and winapi)
- [x] Extended self-test
- [x] `SECURITY.md` at the repo root: threat model, architecture, edge-case status, manual checklist

## Status (2026-12-05)

All items above are implemented, and the automated suite passes: 65 tests (`python -m pytest tests -q`).
The source self-test (`python -m sentra.app.run --selftest out.txt`) passes with the real models. An offscreen
UI run covered every new state, the cover, presentation mode, the blink prompt and the watchdog.

Still open (needs a real Windows PC with a webcam; see the checklist in SECURITY.md §8):
- [ ] Calibrate the quality, onlooker and frozen thresholds on real footage
- [ ] Run the manual checklist, including authorised presentation-attack tests
- [x] Rebuild the PyInstaller package and run `Sentra.exe --selftest` (2026-12-05: build OK, 554 MB one-folder, self-test "ok")
- [x] Owner looking away locked as "stranger" (found in the first real-webcam test: a turned head or glance scored 0.58-0.63, even on Relaxed). Fix: only frames facing the screen are scored (head within 14/15 deg and iris gaze within 0.12 eye widths of the owner's usual); a new face must be confirmed within `new_face_verify_s` (20 s). Gaze limits REQUIRE VALIDATION on real footage (gaze_x/gaze_y are now in the trace).
- [ ] Optional: listen for WM_POWERBROADCAST instead of relying only on the gap-based wake detection
