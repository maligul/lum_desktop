# v0.1.42 D2a — Analysis Workspace ("7 Analiz ve Raporlama")

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans.

**User goal (08.12):** BI-like, free-form workspace on millions of hourly rows: formulas, formula filters, pivot/summary, export; later ML/outlier detection. Decisions: Turkish Excel formula syntax; Excel + CSV + Parquet export; personal + shared saved analyses. Typical sources: 1+2 merged, 4+5 merged, 1 or 4 alone.

**Architecture:** `analysis/formula.py` (whitelisted Turkish-Excel → DuckDB SQL, Istanbul time, window functions for outliers) · `analysis/spec.py` (source → calcs → row filter → group/measures/pivot → post calcs, one query) · `analysis/sources.py` (screens' rules over many periods; merge12 shared with screen 3) · `analysis/results.py` (materialize once to local Parquet; CSV/Parquet export) · `analysis/templates.py` (personal local + shared owner-protected) · `desktop/screens/analysis.py` + `desktop/analysis_dialogs.py`.

## Tasks
- [x] Formula compiler (20 tests) · analysis steps (16) · sources/results/templates (8) · screen end to end (9)
- [x] Screen 3 uses the shared merge function (no behaviour change; existing tests green)
- [x] Scale check: 1.49 M hourly rows, 40 files, local disk: z-score filter 1.0 s, meter×day 0.5 s, meter×hour pivot 1.0 s, paging ~30 ms
- [x] `scripts/dump_lum_schemas.py` (read-only column list per screen) for the 4+5 join design

## Next (D2b)
- 4+5 merged hourly source (keys from the user's schema dump)
- Rolling/percentile functions, IQR outlier helper, chart of the result
- Shared templates list refresh / rename
