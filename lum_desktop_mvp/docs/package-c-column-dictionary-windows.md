# Package C - Windows and shared-folder acceptance

Release: v0.1.32, test build. Use a separate LUM_C_TEST root, not production LUM_DB, until accepted.

## Automated tests (PowerShell)

From `lum_desktop_mvp`, with the existing venv and config.toml preserved:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest tests\test_column_dictionary_store.py tests\test_column_presentation.py tests\test_column_discovery.py tests\test_export_dictionary_headers.py tests\test_column_dictionary_qt.py tests\test_column_dictionary_page_qt.py tests\test_export_temporal.py -q -rs
Remove-Item Env:QT_QPA_PLATFORM
```

Do not proceed with production-root tests if any failure remains. The app can be launched with:

```powershell
.\.venv\Scripts\python.exe -m lum_app.desktop.app --config .\config.toml
```

## Manual acceptance

1. Open **Sutun Sozlugu** in the sidebar. Pick group `monthly_summary` and dataset `production`. Click **Sutunlari Bul**. If no manifest exists, type an actual source field name, e.g. `meterId`.
2. Save its visible name, e.g. `Sayac Kimligi`. Set canonical field to `meter_id`, semantic type to `meter_id`. Check that revision increments, a history entry appears and the operation is recorded under the temporary common root.
3. Visit the corresponding data view. After loading data, table header and filter chooser use `Sayac Kimligi`, but the actual filter field and raw values still use `meterId`. Check that an identifier such as `000125` keeps leading zeros.
4. Export a small filtered dataset. The XLSX header uses `Sayac Kimligi`; the source fields and cell values remain unchanged. Two columns with the same visible name must be disambiguated using `[original_field]`.
5. On a second Windows machine using the SAME test common root, open the dictionary before changing it on the first machine. Save on machine 1, then try saving from the stale view on machine 2. Machine 2 must get a revision-conflict error and may not erase machine 1's edit. Click **Sozlugu Yenile** then reapply the desired change.
6. Select the newest history row on the test field, undo it, verify that a NEW history revision appears and the prior field definition is restored. Undoing an older event after a newer edit of that field must be rejected.
7. Return to a data page; the new labels should appear on revisiting, without restarting the ETL or changing existing Parquet files. A broken or unavailable shared dictionary should not prevent reading original raw data, but editing must fail closed.

## Files and operational rules

- Shared document: `<common-root>/metadata/column_dictionary.json`.
- Permanent shared guard: `<common-root>/locks/column_dictionary.guard` (do not delete this guard while clients are in use).
- Editing is allowed to anyone with filesystem write permission to the shared root; actor is the operating-system user ID and is for audit, not authorization.
- Data runs, EPYS service calls, ETL checkpoints and Parquet data are unchanged.
- `canonical_field` declares meaning; it does **not** authorize a join. Package D will require an explicit join mapping and preview.
- Automatic tests cannot replace a live two-machine SMB test of the guard behavior and permissions.
