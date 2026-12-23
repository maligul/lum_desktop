"""21 dağıtım bölgesi (v0.1.54; user 23.12).

Turkey is covered by 21 distribution companies; their reading-company names end with "(ED)".
Small reading companies — OSBs ("… OSB") and transmission users ("… BÖLGE MÜDÜRLÜĞÜ") — are
placed under the ED that serves their city, so analyses run per 21 regions instead of ~500
reading companies:

1. an ED company is its own region;
2. otherwise the ED of the meter's city (Ekran 2), the ED most often seen in that city;
3. otherwise the ED of a mapped city named in the company name ("BURDUR OSB" → BURDUR);
4. otherwise the company itself (unmapped).
"""
from __future__ import annotations

import pyarrow as pa

from lum_app.risk.checks import _query

ED_SQL = "strpos(upper(coalesce(reading_company_name, '')), '(ED)') > 0"


def _type_sql() -> str:
    return ("CASE WHEN strpos(upper(coalesce(reading_company_name, '')), 'OSB') > 0 THEN 'OSB' "
            "WHEN strpos(upper(coalesce(reading_company_name, '')), 'BÖLGE MÜDÜRLÜĞÜ') > 0 "
            "THEN 'BÖLGE MÜDÜRLÜĞÜ' ELSE 'diğer' END")


def add_distribution_region(engine, features: pa.Table) -> tuple[pa.Table, dict]:
    """Fill ``distribution_region``; return (features, mapping info)."""
    from lum_app.risk.features import FEATURE_COLUMNS, typed_features
    info = {'ed': 0, 'mapped': {'OSB': 0, 'BÖLGE MÜDÜRLÜĞÜ': 0, 'diğer': 0}, 'unmapped': [], 'regions': 0}
    if features is None or not features.num_rows:
        return features, info
    city = "NULLIF(upper(trim(CAST(city AS VARCHAR))), '')"
    sql = f'''
WITH f AS (SELECT * EXCLUDE (distribution_region), {city} AS _city, {ED_SQL} AS _is_ed FROM features),
counts AS (SELECT _city, reading_company_name AS ed, count(*) AS n FROM f
           WHERE _is_ed AND _city IS NOT NULL GROUP BY 1, 2),
city_ed AS (SELECT _city, arg_max(ed, (n, ed)) AS ed FROM counts GROUP BY 1),
names AS (SELECT DISTINCT reading_company_name AS name FROM f WHERE NOT _is_ed AND reading_company_name IS NOT NULL),
by_name AS (SELECT n.name, arg_max(c.ed, (length(c._city), c._city)) AS ed
            FROM names n JOIN city_ed c
              ON strpos(' ' || regexp_replace(upper(n.name), '[^[:alnum:]ÇĞİÖŞÜ]+', ' ', 'g') || ' ',
                        ' ' || c._city || ' ') > 0
            GROUP BY n.name)
SELECT f.* EXCLUDE (_city, _is_ed),
       CASE WHEN f._is_ed THEN f.reading_company_name
            ELSE coalesce(ce.ed, bn.ed, f.reading_company_name, f.reading_company) END AS distribution_region,
       f._is_ed AS _is_ed, ce.ed IS NOT NULL OR bn.ed IS NOT NULL AS _mapped
FROM f LEFT JOIN city_ed ce ON ce._city = f._city AND NOT f._is_ed
       LEFT JOIN by_name bn ON bn.name = f.reading_company_name AND f._city IS NULL AND NOT f._is_ed'''
    table = _query(engine, {'features': features}, sql)
    stats = _query(engine, {'t': table}, f'''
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
