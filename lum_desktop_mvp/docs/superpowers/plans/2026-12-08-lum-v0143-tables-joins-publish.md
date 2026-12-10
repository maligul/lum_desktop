# v0.1.43 — Any table ⟷ any table, join audit, publish to shared folder

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans.

**User decisions (08.12):** free combination of sources (x + y + c, same source different periods), UI-based; duplicate keys → warn and confirm (stored in the analysis); results publishable by topic to the shared folder for Oracle DV. Roadmap: v0.1.44 chunked run + safe stop/resume + per-table pre-aggregation + memory/spill settings; v0.1.45 file tables, chart, extra functions.

**Schema evidence (user dump 08.12):** screen 4 has no meterId (eic + effectiveDate); screen 5 meterEic + effectiveDate; meterId BIGINT (1, 2 raw, 5, 6) vs VARCHAR (2 normalised); 5/6 numbers stored as text.

## Tasks
- [x] Spec v2: tables, join steps (inner/left/full/anti/union), key pairs with rules (raw/number/text/hour/day/month), allow_duplicates; v1 analyses load as table "A"
- [x] joins.py: alias-prefixed columns, key normalisation, chained joins, union by name + `_lum_tablo`, validation; audit (rows, matched/unmatched, duplicate keys, fan-out)
- [x] pipeline.py: prepare/run with NeedsConfirmation; measures convert text numbers
- [x] publish.py: `yayin/<Konu>/<Ad>.csv|parquet` + `.json`, stable or dated, safe names, never creates the root
- [x] presets.py: 1+2 (production/consumption, meterId number) and 4+5 (eic text + effectiveDate hour)
- [x] Screen: Tablolar / Birleştirme tabs, Eşleşme Raporu, confirmation flow, Hazır…, Ortak Klasöre Yayınla…
- [x] Scale (local): 1.49 M ⟷ 1.46 M hourly join on EIC+hour: audit 0.9 s, join+formula+meter×day 1.1 s
