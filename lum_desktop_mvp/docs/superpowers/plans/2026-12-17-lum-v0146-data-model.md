# LÜM v0.1.46 — Veri Modeli ekranı Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sütun Sözlüğü ekranını, tablo bazlı ızgara + ortak alan kaydı + öneri listesi + eşleşme kontrolü sunan "Veri Modeli" ekranıyla değiştirmek (tasarım Faz 1).

**Architecture:** Sözlük dosyası (`metadata/column_dictionary.json`, schema 1) geriye uyumlu genişler: kayıtlara `role`, `description`, `bindings`, `label_for` eklenir; toplu kayıt tek kilitte. Ortak alanlar ayrı dosyada (`metadata/common_fields.json`). Değer eşitleme kuralları `analysis/joins.key_sql` içinde SQL olarak; eşleşme kontrolü DuckDB ile son çekimler üzerinde. Öneriler Python modülünde (EXE paketlemesi gerektirmez).

**Tech Stack:** Python 3.14, PySide6, DuckDB, pytest (offscreen Qt).

**Spec:** `docs/superpowers/specs/2026-12-15-lum-bi-workspace-design.md`; alan bilgisi `docs/lum-veri-bilgisi.md`.

## Global Constraints

- Sözlük dosyası `schema_version` **1 kalır**; v0.1.45 `ColumnDictionaryStore.read()` yeni dosyayı okuyabilmeli (`len(history) == revision`, her kayıtta `display_name` str).
- Ham Parquet/SQL sütun adları asla değişmez; sözlük yalnız meta veri.
- Ortak alan anahtarı `^[a-z][a-z0-9_]*$`; `meter_id`, `period_month` adları korunur (Ekran 3).
- Yalnız açıkça atanmış ortak alan eşleştirir; görünen ad / sütun adı benzerliği eşleştirmez.
- Tüm dosya ve DuckDB işleri GUI thread dışında (`FunctionWorker`).
- EPYS'e istek yok.

## Review Focus

1. Eski sürümün (v0.1.45) yeni sözlük dosyasını okuması → Task 2'de `test_old_reader_accepts_new_entries`.
2. İki kullanıcının aynı anda toplu kaydetmesi → revizyon çakışması, hiçbiri yarım yazılmaz → Task 2 `test_bulk_save_conflict_writes_nothing`.
3. `eic_to_meter_id` kuralına EIC biçiminde olmayan değer (tesisat no, boş, `40ZETSO`) → NULL, hata değil → Task 1.
4. VKN sayı olarak gelirse baştaki sıfırlar → Task 1 `test_vkn_rule_pads_numeric_values`.
5. Kaydedilmemiş değişiklik varken başka tabloya geçmek → değişiklikler kaybolmaz (tablo başına bekleyen değişiklik) → Task 6 `test_pending_edits_survive_table_switch`.

---

### Task 1: Değer eşitleme kuralları

**Files:** Modify `src/lum_app/analysis/joins.py`, `src/lum_app/analysis/spec.py` (KEY_RULES) · Test `tests/test_key_rules.py`

**Interfaces:** Produces `key_sql(reference, data_type, rule) -> str` yeni kurallarla; `KEY_RULES` sözlüğüne Türkçe etiketlerle eklenir: `meter_id` "Sayaç kimliği", `vkn` "VKN", `text_id` "Kimlik (metin)", `eic_to_meter_id` "EIC → Sayaç ID".

- [ ] Test (DuckDB `SELECT {key_sql('v', type, rule)} FROM (VALUES …) t(v)`):
  - `eic_to_meter_id`: `'40Z000000012345K'`→`'12345'`, `'40Z1000000067890A'`→`'67890'`, `'40X000000000777B'`→`'777'`, `'1234567'`→NULL, `'40ZETSO'`→NULL, NULL→NULL, `' 40z000000012345k '`→`'12345'`.
  - `meter_id`: BIGINT 12345 → `'12345'`; VARCHAR `' 12345 '` → `'12345'`; DOUBLE 12345.0 → `'12345'`.
  - `vkn` (`test_vkn_rule_pads_numeric_values`): BIGINT 123456789 → `'0123456789'`; VARCHAR `'0123456789'` → aynı; 11 haneli `'12345678901'` → aynı; BIGINT 1234567890 → `'1234567890'`.
  - `text_id`: BIGINT 42 → `'42'`; VARCHAR `' 42 '` → `'42'`.
- [ ] Çalıştır, FAIL gör.
- [ ] Uygula. `meter_id`/`text_id`: `CAST` → VARCHAR, trim, sondaki `.0` atılır. `vkn`: `text_id` sonucu yalnız rakamsa ve uzunluk < 10 ise `lpad(.., 10, '0')`. `eic_to_meter_id`: `upper(trim(v))`, `^40` ile başlamıyorsa NULL; `ltrim(substr(s, 5, length(s)-5), '0')`; sonuç `^[0-9]+$` değilse NULL.
- [ ] PASS; v0.1.43 join testleri de geçer. Commit.

### Task 2: Sözlük kayıtlarının genişlemesi ve toplu kayıt

**Files:** Modify `src/lum_app/storage/column_dictionary.py` · Test `tests/test_column_dictionary_v2.py`

**Interfaces:**
- `ROLES = ('', 'dimension', 'measure', 'time', 'text', 'technical')`
- Kayıt özellikleri: mevcut `PROPERTIES` + `role: str`, `description: str` (≤500), `bindings: list[dict]` (`{'field': key, 'part': int 0..4, 'rule': str}`; rule `''` = ortak alanın kuralı), `label_for: str` (ortak alan anahtarı veya `''`).
- `canonical_field` boşsa ve `bindings` varsa ilk bağın `field` değeri yazılır (Ekran 3 uyumu).
- `ColumnDictionaryStore.upsert_many(changes: list[tuple[str, str, str, Mapping | None]], *, expected_revision: int, actor: str | None = None) -> dict` — `None` = tanımı kaldır; tek kilit, her değişiklik ayrı history kaydı (revizyon +1'er), doğrulama hatasında hiçbir şey yazılmaz.

- [ ] Testler:
  - `test_new_properties_round_trip`: role/description/bindings/label_for yazılıp okunur.
  - `test_bindings_validation`: bilinmeyen rule, part 5, geçersiz field adı → `ColumnDictionaryError`, dosya değişmez.
  - `test_canonical_field_follows_first_binding`.
  - `test_bulk_save_one_lock_many_revisions`: 3 değişiklik → revision +3, history +3.
  - `test_bulk_save_conflict_writes_nothing`: yanlış `expected_revision` → `ColumnDictionaryConflict`, dosya aynı.
  - `test_bulk_save_invalid_item_writes_nothing`: 2. öğe geçersiz → hiçbir şey yazılmaz.
  - `test_old_reader_accepts_new_entries`: yeni alanlarla yazılmış dosya, mevcut `read()` doğrulamasından geçer (v0.1.45 ile aynı kural).
- [ ] FAIL → uygula → PASS (mevcut `test_column_dictionary_store.py` da geçer) → commit.

### Task 3: Ortak alan kaydı

**Files:** Create `src/lum_app/storage/common_fields.py` · Test `tests/test_common_fields.py`

**Interfaces:**
- `@dataclass(frozen=True) class FieldPart: name: str; rule: str`
- `@dataclass(frozen=True) class CommonField: key: str; name: str; parts: tuple[FieldPart, ...]; description: str = ''` · `composite -> bool` (len(parts) > 1)
- `DEFAULT_FIELDS: tuple[CommonField, ...]` — `docs/lum-veri-bilgisi.md` §3: meter_id(meter_id), eic(text), detail_id(text_id), vkn(vkn), facility_group(parts: VKN/vkn, Grup No/text_id), reading_company(text_id), retail_company(text_id), facility_type(text), source_type(text), period_month(month), hour(hour).
- `CommonFieldStore(layout)`: `path = root/metadata/common_fields.json`, guard `locks/common_fields.guard`; `read() -> dict` (dosya yoksa varsayılanlarla revision 0, yazmaz); `fields(snapshot) -> dict[str, CommonField]`; `upsert(field: CommonField, *, expected_revision, actor=None) -> dict`; `delete(key, *, expected_revision, actor=None) -> dict` (bağlı sütun varsa bile izin verilir; ekran uyarır). Revizyon/history düzeni sözlükle aynı.

- [ ] Testler: varsayılanlar dosyasız okunur ve dosya oluşmaz; upsert/delete revizyon + history; çakışma; geçersiz anahtar / bilinmeyen kural / 0 veya 5+ parça reddi; `facility_group.composite is True`.
- [ ] FAIL → uygula → PASS → commit.

### Task 4: Öneri listesi

**Files:** Create `src/lum_app/storage/dictionary_proposals.py` · Test `tests/test_dictionary_proposals.py`

**Interfaces:** `PROPOSALS: dict[str, dict[str, dict[str, dict]]]` (grup → veri türü → ham sütun → özellikler, Task 2 biçiminde) ve `proposal_for(group, dataset, column) -> dict | None`. İçerik `docs/lum-veri-bilgisi.md` §4 tabloları (Ekran 1 üretim/tüketim/usulsüzlük/tax_groups, Ekran 4 tüketim + üretim, Ekran 2 ham+normalize, Ekran 5 `approved_meter_hourly_other` ve `approved_meter_hourly`, Ekran 6, tüm tablolarda `_lum_*` teknik, `_lum_period` dönem). Birimler: Ekran 1/4 ölçüleri `kWh`, Ekran 2/5/6 ölçüleri `MWh`.

- [ ] Testler:
  - `test_every_proposal_passes_store_validation` (her öğe Task 2 doğrulamasından geçer).
  - `test_bindings_refer_to_default_common_fields`.
  - `test_composite_parts_complete`: `taxNo` part 0 ve `groupNo` part 1 facility_group'a bağlı olduğu her tabloda ikisi de var.
  - `test_known_answers`: Ekran 2 `lossesSupply` birimi `MWh`, görünen adı "Kayıplı Veriş (LÜM üretim)"; Ekran 1 tüketim `eic` bağları `eic` ve `meter_id`(`eic_to_meter_id`); `groupNo` tek başına ortak alan değil; Ekran 2 `effectiveDate` → `period_month`; `org_name` rolü `technical`.
- [ ] FAIL → uygula → PASS → commit.

### Task 5: Eşleşme kontrolü (arka uç)

**Files:** Create `src/lum_app/storage/match_check.py` · Test `tests/test_match_check.py`

**Interfaces:**
- `binding_columns(snapshot, group, dataset, field_key) -> list[tuple[int, str, str]]` — (part, ham sütun, kural) sözlükten; kural boşsa ortak alanın parça kuralı.
- `key_expression(parts: list[tuple[int, str, str]], columns: dict[str, str]) -> str` — tek parça: `key_sql`; bileşik: parçalar `key_sql` ile, `concat_ws('|', …)`, herhangi biri NULL ise NULL.
- `@dataclass MatchReport: field: str; left_label: str; right_label: str; left_values: int; right_values: int; matched: int; left_only: int; right_only: int; left_samples: list[str]; right_samples: list[str]; left_nulls: int; right_nulls: int` · `describe() -> str` (Türkçe, oranlarla).
- `match_tables(engine, catalog, layout, snapshot, fields, field_key, left: tuple[str, str], right: tuple[str, str], period: str) -> MatchReport` — her taraf o dönemin en yeni çekimi (saatlik gruplar için `latest_per_source`), okuma kirası ile; DISTINCT anahtarlar üzerinde sayım; en çok 10 örnek değer.
- `@dataclass RuleAgreement: rows: int; both_present: int; equal: int; differ: int; samples: list[tuple[str, str]]` · `describe()`.
- `rule_agreement(engine, catalog, layout, group, dataset, period, left: tuple[str, str], right: tuple[str, str]) -> RuleAgreement` — aynı tabloda iki (sütun, kural) ifadesinin satır bazında karşılaştırması (ör. `eic`/`eic_to_meter_id` ↔ `meterId`/`meter_id`).
- Hatalar: dönemde çekim yok / bağ yok → `DatasetNotFoundError` Türkçe mesaj.

- [ ] Testler (RunStore ile sahte çekimler): meterId BIGINT ↔ VARCHAR eşleşmesi (`meter_id` kuralı) sayıları; bileşik facility_group (taxNo VARCHAR + groupNo BIGINT) iki tabloda; `rule_agreement` 3 satır: 2 eşit, 1 farklı, 1 eic tesisat no (NULL) → both_present 2; bağ yoksa anlaşılır hata.
- [ ] FAIL → uygula → PASS → commit.

### Task 6: Veri Modeli ekranı

**Files:** Create `src/lum_app/desktop/screens/data_model.py`, `src/lum_app/desktop/data_model_dialogs.py`; Modify `src/lum_app/desktop/main_window.py` (sayfa anahtarı `column_dictionary_page` korunur, sınıf `DataModelPage`, menü adı "Veri Modeli"); Delete `src/lum_app/desktop/screens/column_dictionary.py` ve `tests/test_column_dictionary_page_qt.py` (yerine yeni testler) · Test `tests/test_data_model_page_qt.py`

**Interfaces:**
- `TABLES: tuple[TableRef, ...]`, `TableRef(group, dataset, label)` — Türkçe etiketler: "Ekran 1 · Aylık Üretim", "Ekran 1 · Aylık Tüketim", "Ekran 1 · Usulsüzlük", "Ekran 1 · VKN/Grup Listesi", "Ekran 2 · Onaylı Sayaç (ham)", "Ekran 2 · Onaylı Sayaç (normalize)", "Ekran 4 · Saatlik Üretim", "Ekran 4 · Saatlik Tüketim", "Ekran 5 · Onaylı Sayaç Saatlik", "Ekran 6 · Üç Zamanlı", ve her grubun "Hatalar" tablosu.
- `DataModelPage(config, layout)`: sinyal `dictionary_changed`; öznitelikler testler için: `table_tree`, `grid`, `save_button`, `accept_proposals_button`, `match_button`, `history_button`, `fields_table`, `status_label`; yöntemler `select_table(group, dataset)`, `set_cell(column, prop, value)`, `pending_count() -> int`, `accept_proposals(rows: list[str] | None = None)`, `save()`.
- Izgara sütunları: Ham sütun · Tip · Görünen ad · Rol · Anlamsal tür · Toplama · Birim · Ortak alan · Açıklama · Durum (`kayıtlı` / `öneri` / `değişti` / `—`). Öneri değerleri gri italik gösterilir, kabul edilene kadar kaydedilmez. Rol/anlamsal/toplama hücreleri açılır liste. Ortak alan hücresine çift tık → `BindingDialog` (bağ satırları: ortak alan ▾, parça, kural ▾; ayrıca "Etiket sütunu" ▾).
- Bekleyen değişiklikler tablo başına tutulur; tablo değişince korunur; **Kaydet (N)** tümünü `upsert_many` ile tek işlemde yazar; çakışmada uyarı + yeniden yükleme, bekleyenler korunur.
- Tablo seçilince sütunlar arka planda keşfedilir (mevcut `fields_from_manifests` → yoksa Parquet şeması).
- "★ Ortak alanlar" düğümü: `fields_table` (Anahtar, Ad, Parçalar, Bağlı tablo sayısı) + Ekle / Düzenle / Sil (`CommonFieldDialog`).
- **Eşleşme kontrolü…** → `MatchDialog`: mod "İki tablo" (ortak alan, sol tablo, sağ tablo, dönem) veya "Aynı tablo kural doğrulama"; sonuç metni; işler arka planda.
- **Geçmiş…** → seçili sütunun geçmişi ve "Seçili değişikliği geri al" (mevcut `store.undo`).
- Üst not: "Yalnız ortak alan atanmış sütunlar tablolar arasında eşleştirilir. Ham veri değişmez."

- [ ] Testler (`test_data_model_page_qt.py`):
  - `test_grid_shows_discovered_columns_with_proposals` (öneri durumu, kaydedilmemiş).
  - `test_accept_and_save_proposals_in_one_operation` (revision += satır sayısı; `dictionary_changed` yayılır).
  - `test_pending_edits_survive_table_switch`.
  - `test_conflict_keeps_pending_edits` (başka yazıcı araya girer).
  - `test_saved_entry_shows_saved_state_and_history_undo`.
  - `test_common_field_add_and_delete`.
  - `test_main_window_has_lazy_data_model_page` (menü adı "Veri Modeli").
- [ ] FAIL → uygula → PASS; tam test paketi geçer → commit.

### Task 7: Sürüm, belgeler, paket

**Files:** `pyproject.toml`, `src/lum_app/__init__.py` (0.1.46), `CHANGELOG.md`, `README.md`, Create `GUNCELLEME_v0.1.46.md` (kurulum, test, **Veri Modeli kullanım rehberi** ve **tanı**: `scripts/diagnose_data_model.py` — sözlük ve ortak alan dosyalarının özeti, bağ sayıları, öneriyle fark; salt okuma), Test `tests/test_diagnose_data_model.py`.

- [ ] Tanı scripti testi → uygula → tam test → ZIP (sizin son push'unuza göre değişen dosyalar) → temiz kopyada doğrula → commit.
