# v0.1.37 P3 — Trash Ownership Checks by Directory Listing + Stuck-Run Maintenance

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Moving/purging a run no longer costs O(all files x path depth) SMB calls; runs stuck in `running` after a crash can be closed safely.

**Evidence (26.11 Windows, read-only probe):** 1-file run inventory 470 s; references stage 470 s with 151 516 is_symlink/is_junction calls (9 401 other files x 16); manifests 4.9 s. Model reproduced locally: old 475 s / new 6.4 s at 3 ms per call.

**Architecture:** `_LinkScanner` memoizes ancestor link checks and lists each run tree once (DirEntry link flags come from the listing), in parallel (8 threads). A link anywhere in another run's tree rejects (stricter than the manifest-path-only check). Own-run manifest entries are validated against the walked file set instead of per-file resolve. Manifests listed once and read in parallel. `run_maintenance.mark_abandoned` closes a `running` run as `failed` only with: age ≥ 24 h (manifest and newest data change), all writer locks acquirable, under the Trash guard; data untouched.

## Tasks
- [x] RED/GREEN: calls do not grow with files per run; hidden link anywhere in another run tree rejected; shared-ancestor link rejected; shared physical reference still detected; own missing/outside file rejected; purge check uses the same scan.
- [x] All existing Trash tests (51, incl. symlink attacks on Linux) unchanged and green; progress count semantics preserved.
- [x] RED/GREEN: abandoned-run detection (age, activity, pipeline locks incl. approved_meter_*), mark refuses active writer/young/non-running/busy, closed run moves to Trash.
- [x] Trash screen: "Takılı Çekimleri Bul" (scan and write in workers, exact Run ID + final confirmation).
- [x] Diagnosis finding text updated (catalog scan is background since v0.1.35).
- [x] Version 0.1.37, CHANGELOG, GUNCELLEME_v0.1.37.md, full suite green.
