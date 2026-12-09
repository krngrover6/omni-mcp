# Next tools (planned 2026-12-08, beast mode until the PC move ~2026-12-18)

Ordered by value. Each one comes from something seen live or from a real gap.

| # | Tool | Why (seen where) | Needs app? |
|---|------|------------------|-----------|
| 1 | `physics_drift_compare(fixes="auto")` | Today the winning fix came from vehicle_symmetry_check by hand; let the tool build the fixes itself (suggested CoM, centred CoM, mirrored wheel position) | Isaac to run |
| 2 | `body_axes_explain(path)` | The Toyota trap: rotateX 90 + scale 0.01 means "0,0,height" is wrong for centerOfMass, joint frames, offsets. Says which local axis points forward/up/sideways in the world, the unit of one local step, and converts a world point to local | No (file mode too) |
| 3 | GPU calibration (`scene_gpu_budget` learns) | Nova: estimate 124 MB scene vs ~620 MB real GPU rise. scene_open records nvidia-smi before/after, stores a factor in a json; budget uses it; recalibrate on the 16 GB PC | Composer/Isaac |
| 4 | `pc_path_fix(old_root, new_root)` | pc_migration_check found 79 files with absolute paths; rewrite them (scripts + USD via asset_paths_fix), .bak first, dry run first | No |
| 5 | `pc_first_run` | One call on the new PC: Python/USD/driver/GPU 16 GB/Docker/ports/.mcp.json/watchdog/apps found, with plain next steps | No |
| 6 | Exam labs for the empty domains (`exam_lab(objective)`) | exam_readiness: Content Aggregation 0/5, Debugging 1/5. Builds a tiny practice scene + checker: PointInstancer extra prototype (2.1), invisibleIds (2.3), recolour through an instance (2.2/2.5), "why is my value ignored" (6.2), surprising renders: extent/purpose/orientation/units (6.4) | Composer for live; files offline |
| 7 | `sdg_pilot_run` live check | Built 2026-12-04, never run live | Isaac (warehouse scene) |
| 8 | `drive_test(script)` | Run the user's own wasd_car.py keys as a scripted W/A/D sequence and measure the path (turn radius, drift) | Isaac |
| 9 | `scene_save` uses save_preflight (DONE 2026-12-09: what_gets_written) | Before every MCP save: show the one-line-per-change list (today: exactly 1 line) and refuse when a referenced asset would be rewritten | Any |
| 10 | VRED bridge notes (`vred_usd_check`) | BMW boss: Composer + VRED. Check a USD for what VRED's USD import keeps (materials, variants, units) | No (docs first) |

## More ideas (asked 2026-12-08), tied to the user's goals

| # | Tool | Goal it serves |
|---|------|----------------|
| 11 | `camera_path_from_points` -> DONE 2026-12-09 as `camera_walk` (live) | Hospital tour by hand took hours: give room points, get a smooth walking camera (Rotate ops, not Orient, keys in time codes) |
| 12 | `viewport_compare` -> DONE 2026-12-09 as `before_after_start/finish` | Before/after screenshot of an edit side by side with a "what changed" box (materials, lights, units) |
| 13 | `extension_scaffold(description)` -> DONE 2026-12-09 (5 kinds + extension_try + extension_explain + window_text, live) | Kit extensions (Mercedes advice): a working extension folder from one sentence, then extension_check |
| 14 | `configurator_from_unity` -> DONE 2026-12-09 as `unity_configurator_read` (+ configurator_build, live) | M4 VR configurator: read the Unity project's paint/wheel lists and build USD variantSets (paint, wheels, doors) |
| 15 | `rain_on_car` helper | Physics project: particle rain + collider on the car body, preview first |
| 16 | `streaming_ready_check` -> DONE 2026-12-09 (found the 3 broken livestream links) | Web streaming on Brev: kit-app-template streaming app, ports, web-viewer-sample config |
| 17 | `isaac_lab_*` (on the PC) | Robot-arm video Part B: setup check, ArticulationCfg from the USD, train plan for 16 GB, training-log reader |
| 18 | `interview_quiz` -> DONE 2026-12-09 (+ `interview_answer`) | BMW/Mercedes interviews: questions made from the user's OWN projects (Nova, factory, Toyota) |
| 19 | `vred_roundtrip_diff` | Composer <-> VRED: what survives a USD round trip (materials, variants, units, names) |

Done so far today: name_transcode, cad_name_decode, cad_display_names, scene_gpu_budget, exam_readiness,
pc_migration_check, save_preflight (live), drift axis fix + CoM suggestion (live, Toyota fixed and saved).

## Ideas 20-27 (asked 2026-12-09)

| # | Tool | Why |
|---|------|-----|
| 20 | `scene_savepoint` (+ `_list`, `_restore`; scene_checkpoint already existed = saved files) | DONE 2026-12-09: Scene Optimizer could not be undone; save point of the layer texts, restore in memory (preview first) |
| 21 | `click_python` | DONE 2026-12-09: the USD Python for what the clicks did since click_snapshot (replay test = same scene) |
| 22 | `auto_flashcards` (DONE 2026-12-09: wrong quiz answers -> cards, cards_from_mistakes) | wrong quiz / say-back answers become flashcards by themselves |
| 23 | `homework_check(session=7, part=2)` | conveyor homework (5 objects, stop 5 s at a point) |
| 24 | `portfolio_turntable` (DONE 2026-12-09, live) | turntable GIF/video of the user's own projects for CV / interviews |
| 25 | `pc_benchmark` (DONE 2026-12-09, live: + frame_cap, online_assets, pc_benchmark_history) | load time, FPS RTX vs path traced, GPU use: laptop vs new PC |
| 26 | `variant_speed_test` (DONE 2026-12-09) | time each variant switch (values fast, references slow) |
| 27 | `scene_story` | a whole unknown scene explained in plain words (first BMW day) |

#6 DONE 2026-12-09: `exam_lab` / `exam_lab_check`, 10 labs (2.1-2.5, 6.2 x3, 6.4 x2), each fails first and passes
with its own Python solution (tests).

## Added 2026-12-09 afternoon (from live runs)

- `bridge_code_check` / `router_code_check`: stale-code detector (a reload once left Composer on old code); run by
  bridge_reload automatically.
- scene_safe_edit: attribute before -> after line; checkpoint kept when only the app's own view is unsaved.
- Next ideas: turntable straight from a saved file (opens, records, reopens); `online_assets_check` for any scene
  (asset_collect them before a demo with no internet); homework 7 part 2 checker once the user has a script.
- Stale code root cause (2026-12-09): Kit's FastFinder accepted out-of-date .pyc files; the reload scripts now
  rewrite them first (bytecode_refresh). Next ideas: rims/calipers from unity_configurator_read as more variant menus
  (needs a car with separate rim/caliper prims), camera_walk from picked prims (points = selection centres).

## Added 2026-12-10

- `offline_pack`: internet assets (MDL/textures/arcs, binary layers too) -> local copies keeping the URL folders, MDL textures followed, .bak first; preview is offline. Leftover `delete` arcs ignored (FactoryProps Pallet_C1).
- `demo_ready_check`: one verdict before showing a scene (internet files, missing USD vs textures, units, empty refs, GPU). asset_paths_report no longer calls Composer's .metricsAssembler helpers or deleted leftovers problems.
- `missing_file_finder`: missing textures/MDL/USD the scene USES + same-named files in the project + relative fix; changes only the named files (backup first). Factory: 19 of 20 fixable (textures live in Assets/Material/textures). Not applied to NVIDIA originals.
