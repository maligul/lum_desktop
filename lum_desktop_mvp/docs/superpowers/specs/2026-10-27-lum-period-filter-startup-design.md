# LÜM period picker, filter UX and startup design — 2026-10-27

## Intent and constraints
Users must select months naturally, click the whole period field to open a calendar, and filter the values they see on screen using Turkish dates instead of raw ISO. Existing technical Run IDs, API `YYYY-MM` payloads, Parquet schemas and precision must remain unchanged. Launch latency should not grow linearly with the number of manifest JSON files.

## Chosen architecture (user delegated the implementation choice)
- **Period UI:** retain the established `QDateEdit` API to avoid breaking Data Management behavior, use a full-surface popup calendar, and show a distinct selected month label. All view-period combos display `Eylül 2026` but keep raw `2026-09` item data. No changes to EPYS parameters.
- **Filtering:** preserve existing `FilterSpec`/DuckDB parameterization and operators. Allow localized `dd.MM.yyyy` / `dd.MM.yyyy - HH.mm` in temporal filters using temporal-expression SQL, while keeping ISO-compatible raw values. Add searchable, manually requested distinct-value suggestions with a bounded result count, asynchronously loaded from the *selected source and column*. Display localized labels; select a value to filter by its original raw value. Do not fetch all distinct IDs for multimillion-row sources or scan them automatically at startup.
- **Startup:** UI screens are constructed but their remote-manifest `reload()` work is deferred until first navigation. GUI catalog instances share a short-lived in-process manifest snapshot and refresh after completed ETL; standalone `RunCatalog` remains uncached for tools and tests. Work avoids EPYS calls and does not rewrite any files on shared storage.

## Alternatives and trade-offs
1. **Only string transforms:** cheap, but typing friendly dates still fails and there are no suggestions. Rejected.
2. **Always load all unique values in GUI:** intuitive for small files, but catastrophic memory/latency for millions of meter/hour IDs. Rejected.
3. **Chosen:** manual date input + bounded searchable suggestions + lazy catalogs; small query overhead only when user requests suggestions.

## Testing and safety
Use test-first pure temporal conversion and filter SQL contract tests (without DuckDB when missing), Qt/offscreen widget tests on Windows, and a synthetic manifest-count regression for lazy startup. Keep null and timezone behavior explicit; do not filter identifiers as dates or change database values. Input suggestions are advisory: typed queries continue to work if the value is beyond the limit. No data downloads or overwrites are part of this release.
