# LÜM Period, Filters and Startup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Improved month/date selectors, localized searchable filters, and faster launch with growing manifest volume.

**Architecture:** Keep raw source types and SQL parameterization; add UI-only month presentation and filter translation; defer reads and cache manifest catalog for GUI. All features operate without changing Parquet/API.

**Tech Stack:** Python 3.12–3.14, PySide6, DuckDB, pytest, Windows.

**Spec:** `docs/superpowers/specs/2026-10-27-lum-period-filter-startup-design.md`.

## Global Constraints
- No changes to EPYS payload (`YYYY-MM`), run ID, Parquet or timezone semantics.
- No synchronous distinct scan or manifest scan when launching MainWindow.
- GUI suggest results are bounded; matching backend SQL stays parameterized.
- All changes test-first; GUI/duckdb tests must be run in Windows when dependencies unavailable here.

## Review Focus
- [ ] Quoted or malicious filter strings cannot escape parameterized SQL.
- [ ] `01.10.2026` matches all displayed October 1 values, not just midnight.
- [ ] `2026-10` continues to work on raw period/date text.
- [ ] `NULL`, EIC and meter IDs remain unchanged.
- [ ] Reload after ETL invalidates the cached catalog and makes new runs visible.

## Tasks
1. [ ] Central month label/picker behavior with Qt offscreen tests and pure helpers (RED, GREEN, commit).
2. [ ] Temporal filter normalization and SQL tests, preserving old raw filters (RED, GREEN, commit).
3. [ ] Bounded, on-demand suggestions wired to FilterWidget/ExplorerPage (RED, GREEN, commit).
4. [ ] Deferred screen catalog loads and in-process cache with count tests (RED, GREEN, commit).
5. [ ] Integration regressions, packaging, Windows instructions, final review (run, inspect, commit).
