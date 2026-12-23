"""21 dağıtım bölgesi (v0.1.54; user 23.12).

Turkey is covered by 21 distribution companies; their reading-company names end with "(ED)".
Small reading companies — OSBs ("… OSB") and transmission users ("… BÖLGE MÜDÜRLÜĞÜ") — are
placed under the ED of their city, so analyses run per 21 regions instead of ~500 companies.

The user's flow (23.12, 13:00), through the company rather than the meter:

1. an ED company is its own region;
2. take the company's id, find its rows in the approved meters (Ekran 2), take their city
   (the most frequent one), find the (ED) seen most in that city in Ekran 2 → that ED;
   works for land plants (tesisat no) that have no Ekran 2 row of their own;
3. otherwise the ED of the meter's own city;
4. otherwise the ED of a city named in the company name ("DENİZLİ OSB" → DENİZLİ);
5. otherwise the company itself (unmapped).

City names are compared after Turkish-aware folding (İ/I, ı/I), so "Denizli" equals "DENİZLİ".
"""
from __future__ import annotations

import pyarrow as pa

from lum_app.risk.checks import _query

ED_SQL = "strpos(upper(coalesce(reading_company_name, '')), '(ED)') > 0"


def _fold(expression: str) -> str:
    """Upper case with İ, I and ı folded to I (DuckDB: upper('i') = 'I', upper('İ') = 'İ')."""
    return f"NULLIF(trim(translate(upper(CAST({expression} AS VARCHAR)), 'İ', 'I')), '')"


def _type_sql() -> str:
    return ("CASE WHEN strpos(upper(coalesce(reading_company_name, '')), 'OSB') > 0 THEN 'OSB' "
            "WHEN strpos(upper(coalesce(reading_company_name, '')), 'BÖLGE MÜDÜRLÜĞÜ') > 0 "
            "THEN 'BÖLGE MÜDÜRLÜĞÜ' ELSE 'diğer' END")


def _empty_cities() -> pa.Table:
    return pa.table({'reading_company': pa.array([], pa.string()), 'reading_company_name': pa.array([], pa.string()),
                     'city': pa.array([], pa.string()), 'n': pa.array([], pa.int64())})


def approved_company_cities(periods, *, run_catalog, engine, config, snapshot, common_fields, layout,
                            cancel=None, lease: bool = True) -> pa.Table:
    """Ekran 2: (reading company id, name, city, meters) for the periods."""
    from lum_app.risk.features import _arrow, _lease, _null, _Source
    approved = _Source(('approved_meter', 'approved_meter'), tuple(periods), run_catalog, engine, config,
                       snapshot, common_fields)
    city = approved.column(config.risk.city_column) if approved.ok and config.risk.city_column else None
    company = approved.key('reading_company') if approved.ok else None
    if city is None or company is None:
        return _empty_cities()
    name = approved.label('reading_company')
    sql = (f'SELECT CAST({company} AS VARCHAR) AS reading_company, '
           f'any_value(CAST({_null(name)} AS VARCHAR)) AS reading_company_name, '
           f'CAST({city} AS VARCHAR) AS city, count(*) AS n FROM ({approved.sql}) AS a '
           f'WHERE {company} IS NOT NULL AND {city} IS NOT NULL GROUP BY 1, 3')
    with _lease(layout, approved.run_ids, lease):
        table = _arrow(engine, sql, cancel)
    return table.cast(_empty_cities().schema)


def add_distribution_region(engine, features: pa.Table, company_cities: pa.Table | None = None
                            ) -> tuple[pa.Table, dict]:
    """Fill ``distribution_region``; return (features, mapping info)."""
    from lum_app.risk.features import FEATURE_COLUMNS, typed_features
    info = {'ed': 0, 'mapped': {'OSB': 0, 'BÖLGE MÜDÜRLÜĞÜ': 0, 'diğer': 0}, 'unmapped': [], 'regions': 0}
    if features is None or not features.num_rows:
        return features, info
    cities = company_cities if company_cities is not None else _empty_cities()
    sql = f'''
WITH f AS (SELECT * EXCLUDE (distribution_region), {_fold('city')} AS _city, {ED_SQL} AS _is_ed FROM features),
e2 AS (SELECT CAST(reading_company AS VARCHAR) AS company, reading_company_name, {_fold('city')} AS _city, n,
              {ED_SQL} AS _is_ed FROM cities),
-- city → ED: Ekran 2 (by meter count) and the features' own ED rows
ed_counts AS (SELECT _city, reading_company_name AS ed, sum(n) AS n FROM e2 WHERE _is_ed AND _city IS NOT NULL
              GROUP BY 1, 2
              UNION ALL
              SELECT _city, reading_company_name, count(*) FROM f WHERE _is_ed AND _city IS NOT NULL GROUP BY 1, 2),
city_ed AS (SELECT _city, arg_max(ed, (n, ed)) AS ed
            FROM (SELECT _city, ed, sum(n) AS n FROM ed_counts GROUP BY 1, 2) GROUP BY 1),
-- company → its most frequent city in Ekran 2 → that city's ED (the user's flow)
company_city AS (SELECT company, arg_max(_city, (n, _city)) AS _city FROM e2
                 WHERE NOT _is_ed AND _city IS NOT NULL GROUP BY 1),
company_ed AS (SELECT cc.company, ce.ed FROM company_city cc JOIN city_ed ce USING (_city)),
names AS (SELECT DISTINCT reading_company_name AS name FROM f WHERE NOT _is_ed AND reading_company_name IS NOT NULL),
by_name AS (SELECT n.name, arg_max(c.ed, (length(c._city), c._city)) AS ed
            FROM names n JOIN city_ed c
              ON strpos(' ' || regexp_replace({_fold('n.name')}, '[^[:alnum:]ÇĞİÖŞÜ]+', ' ', 'g') || ' ',
                        ' ' || c._city || ' ') > 0
            GROUP BY n.name)
SELECT f.* EXCLUDE (_city, _is_ed),
       CASE WHEN f._is_ed THEN f.reading_company_name
            ELSE coalesce(co.ed, ce.ed, bn.ed, f.reading_company_name, f.reading_company) END AS distribution_region,
       f._is_ed AS _is_ed, co.ed IS NOT NULL OR ce.ed IS NOT NULL OR bn.ed IS NOT NULL AS _mapped
FROM f LEFT JOIN company_ed co ON co.company = CAST(f.reading_company AS VARCHAR) AND NOT f._is_ed
       LEFT JOIN city_ed ce ON ce._city = f._city AND NOT f._is_ed
       LEFT JOIN by_name bn ON bn.name = f.reading_company_name AND NOT f._is_ed'''
    table = _query(engine, {'features': features, 'cities': cities}, sql)
    stats = _query(engine, {'t': table}, '''
SELECT count(DISTINCT reading_company_name) FILTER (WHERE _is_ed) AS ed,
       count(DISTINCT distribution_region) AS regions FROM t''').to_pylist()[0]
    info['ed'], info['regions'] = int(stats['ed']), int(stats['regions'])
    for row in _query(engine, {'t': table}, f'''
SELECT {_type_sql()} AS kind, count(DISTINCT reading_company_name) FILTER (WHERE _mapped) AS mapped,
       list(DISTINCT reading_company_name ORDER BY reading_company_name) FILTER (WHERE NOT _mapped) AS unmapped
FROM t WHERE NOT _is_ed AND reading_company_name IS NOT NULL GROUP BY 1''').to_pylist():
        info['mapped'][row['kind']] = int(row['mapped'] or 0)
        info['unmapped'] += [n for n in (row['unmapped'] or []) if n is not None]
    info['unmapped'] = sorted(info['unmapped'])
    return typed_features(table.select(list(FEATURE_COLUMNS))), info
