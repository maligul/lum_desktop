# LÜM v0.1.54 — 21 dağıtım bölgesi (ED) gruplaması, K10 düzeltmesi

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

## Inputs

**User request (23.12, 11:55):**
- Turkey has 21 distribution regions. Their reading-company names end with "(ED)".
- OSBs (names contain "OSB") and transmission users ("… BÖLGE MÜDÜRLÜĞÜ") are small reading companies.
- For an EIC read by such a company:
  1. take the city from Ekran 2 (approved meters);
  2. find which (ED) serves that city;
  3. count the EIC under that ED.
- If a city appears under two EDs, either is acceptable.
- Analyses run per 21 distribution regions instead of ~500 reading companies.

**Real data (23.12 diagnose):**
- K10 flagged 32 916 of 37 660 solar plants. Median level vs the land reference was 0.367, median shape similarity 0.644.
- Most likely cause: for rooftop plants, LÜM `supply` is the net grid injection after self-consumption, while land plants inject nearly all of their production. Comparing every plant with land plants therefore flags the rooftop class as a whole, not individual plants.

## T1 Distribution region

Function `add_distribution_region(engine, features) -> (features, info)`, with a new feature column `distribution_region`.

**city → ED mapping (from the data itself):**
- Rows whose reading company name contains "(ED)" and which have a city give, per city, the most frequent ED. Ties are broken alphabetically.
- Cities are compared as `upper(trim(city))`.

**Each row's region:**
1. If the company is an ED, the ED itself.
2. Otherwise, the ED of the row's city.
3. Otherwise, the ED of a mapped city whose name appears as a word in the company name (e.g. "BURDUR OSB" → BURDUR). The longest match wins.
4. Otherwise, the company name itself (unmapped).

**`info`:** counts of ED companies, mapped OSB / BÖLGE MÜDÜRLÜĞÜ / other companies, and unmapped company names.

**Where it is used:**
- K2 peer levels use the region instead of the reading company (label "bölge …").
- K10 references and summaries.
- Risk list and Excel get the column "Dağıtım Bölgesi".
- `run_risk` computes it after the features, before K10.

## T2 K10 düzeltmesi

**Reference:** per (distribution region, **class**, hour stamp), the median capacity factor:
- land plants are compared with land plants, rooftop plants with rooftop plants;
- a region × class with fewer than `k10_min_reference` plants uses the national median of that class;
- setting `k10_roof_reference = 'roof' | 'land'`, default 'roof'; 'land' gives the earlier behaviour.

**Additional output:**
- `baseline_land_level`: the plant's level against the **land** reference of its region.
- In the summary, the median of `baseline_land_level` per region × class becomes "Araziye göre seviye", the rooftop ÷ land ratio per region (the user's original v0.1.52 request).

**Reasons, example:** "Bölge baz profiline göre (çatı 812 santral): seviye %-42, saatlik biçim benzerliği 0,61".

**`diagnose_risk`:**
- median monthly capacity factor per class;
- median rooftop ÷ land level;
- region mapping lines.

## Tests

- `test_region_mapping_city_and_name`
- `test_k2_peers_by_region`
- `test_k10_same_class_reference`
- `test_land_level_ratio_in_summary`
- `test_k10_land_reference_setting`
- `test_diagnose_region_lines`

## Correction (23.12, 12:13, user)

The uploads carry raw production and raw consumption; rooftop data is not net of self-consumption, so the self-consumption explanation for the 0.37 ratio is withdrawn.

K10 already compares hourly capacity factors: Σv ÷ Σ(reference cf × kW), which is the user's "kW başına" logic. The rooftop reference is a choice:
- `k10_roof_reference = 'land'` (default): rooftop is compared with the land profile;
- `'roof'`: rooftop is compared with rooftop.

The choice is exposed in the settings dialog. The diagnose adds per-class power and capacity-factor lines to find where the 0.37 comes from.
