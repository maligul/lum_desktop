"""K6 — Isolation Forest over the meter-month features (v0.1.51, spec §6).

One model per kind × source type × facility class (consumption: one model). A group with
fewer than ``if_min_rows`` usable rows is scored by the broader kind × class model, and the
reason names the model used. Features are standardized by median / IQR inside the model's
training rows; ``mom_ratio`` enters as its logarithm. A feature missing in more than half
of a kind × class is left out of its models; rows still missing a used feature are skipped
and counted, never filled with 0. The top ``if_contamination`` share of each model's
anomaly scores is triggered; score 0.5 at that boundary, 1.0 for the most anomalous row.
Reproducible: ``random_state = 0``.
"""
from __future__ import annotations

import numpy as np
import pyarrow as pa

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS

MODEL_STAT_COLUMNS = ('model', 'kind', 'rows', 'fallback_rows', 'triggered', 'features')
KIND_LABELS = {'production': 'Üretim', 'consumption': 'Tüketim'}
FEATURE_LABELS = {
    'cv': 'değişkenlik (cv)', 'zero_hour_ratio': 'sıfır saat', 'night_share': 'gece payı',
    'capacity_factor': 'kapasite faktörü', 'per_kw_avg': 'kW başına ortalama',
    'peak_to_power': 'tepe/güç', 'mom_ratio': 'önceki aya oran',
}
MISSING_LIMIT = 0.5
NO_SKLEARN = 'Isolation Forest kullanılamıyor (scikit-learn yok)'


def _empty_findings() -> pa.Table:
    types = {'score': pa.float64(), 'triggered': pa.bool_(), 'deviation': pa.float64()}
    return pa.table({c: pa.array([], types.get(c, pa.string())) for c in FINDING_COLUMNS})


def _empty_stats() -> pa.Table:
    types = {'rows': pa.int64(), 'fallback_rows': pa.int64(), 'triggered': pa.int64()}
    return pa.table({c: pa.array([], types.get(c, pa.string())) for c in MODEL_STAT_COLUMNS})


def _forest_class():
    try:
        from sklearn.ensemble import IsolationForest
    except ImportError:
        return None
    return IsolationForest


def _thousands(number: int) -> str:
    return f'{number:,}'.replace(',', '.')


def _matrix(columns: dict, features: list[str], rows: list[int]) -> np.ndarray:
    index = np.asarray(rows, dtype=np.int64)
    data = np.empty((len(rows), len(features)))
    for j, name in enumerate(features):
        values = np.asarray(columns[name], dtype=float)[index]     # None → nan
        if name == 'mom_ratio':
            values = np.log(np.maximum(values, 1e-3))
        data[:, j] = values
    return data


def _standardize(train: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    median = np.median(train, axis=0)
    q75, q25 = np.percentile(train, [75, 25], axis=0)
    scale = (q75 - q25) / 1.349
    std = np.std(train, axis=0)
    scale = np.where(scale > 1e-12, scale, np.where(std > 1e-12, std, 1.0))
    return median, scale


class _Model:
    def __init__(self, forest_class, label: str, kind: str, data: np.ndarray, features: list[str],
                 contamination: float) -> None:
        self.label, self.kind, self.features = label, kind, features
        self.median, self.scale = _standardize(data)
        z = (data - self.median) / self.scale
        self.forest = forest_class(n_estimators=200, random_state=0, n_jobs=1).fit(z)
        self.train = np.sort(-self.forest.score_samples(z))
        self.contamination = contamination
        self.threshold = float(np.quantile(self.train, 1 - contamination))
        self.rows, self.fallback_rows, self.triggered = len(data), 0, 0

    def score(self, data: np.ndarray):
        z = (data - self.median) / self.scale
        anomaly = -self.forest.score_samples(z)
        share = np.searchsorted(self.train, anomaly, side='right') / len(self.train)
        low = 1 - self.contamination
        scores = np.clip(0.5 + 0.5 * (share - low) / self.contamination, 0.5, 1.0)
        return z, anomaly >= self.threshold, scores

    def reason(self, z_row: np.ndarray) -> str:
        top = np.argsort(-np.abs(z_row))[:3]
        parts = [f'{FEATURE_LABELS[self.features[j]]} z={z_row[j]:+.1f}'.replace('.', ',') for j in top]
        return f'Model ({self.label}, {_thousands(self.rows)} tesis-ay): ' + ', '.join(parts)


def check_isolation_forest(features: pa.Table, settings: RiskConfig) -> tuple[pa.Table, dict, pa.Table]:
    """K6 findings, skip counts and per-model statistics."""
    skips: dict = {}
    forest_class = _forest_class()
    if forest_class is None:
        skips['mesaj'] = NO_SKLEARN
        return _empty_findings(), skips, _empty_stats()
    if features is None or not features.num_rows:
        return _empty_findings(), skips, _empty_stats()
    wanted = list(settings.if_features)
    columns = features.select(['kind', 'meter', 'period', 'source_type', 'facility_class', 'total_kwh']
                              + wanted).to_pydict()
    contamination = float(settings.if_contamination)
    minimum = int(settings.if_min_rows)
    classes: dict[tuple, list[int]] = {}
    for row, (kind, klass) in enumerate(zip(columns['kind'], columns['facility_class'])):
        # 22.12: an all-zero month (cv empty) is K8's finding; K6 flagged every one of them again
        if columns['total_kwh'][row] is not None and float(columns['total_kwh'][row]) == 0:
            skips['sıfır_ay'] = skips.get('sıfır_ay', 0) + 1
            continue
        classes.setdefault((kind, klass if kind == 'production' else None), []).append(row)
    findings: list[dict] = []
    stats: list[_Model] = []
    for (kind, klass), rows in sorted(classes.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        used = [f for f in wanted
                if sum(1 for r in rows if columns[f][r] is None) <= MISSING_LIMIT * len(rows)]
        class_label = (f'{KIND_LABELS.get(kind, kind)} · {klass}' if kind == 'production'
                       else KIND_LABELS.get(kind, kind))
        if not used:
            skips['eksik_değişken'] = skips.get('eksik_değişken', 0) + len(rows)
            skips.setdefault('eksik_ayrıntı', {})[class_label] = f'{len(rows)} (tüm değişkenler çoğunlukla boş)'
            continue
        data = _matrix(columns, used, rows)
        present = ~np.isnan(data)
        valid = present.all(axis=1)
        groups: dict[str, list[int]] = {}
        for position in range(len(rows)):
            source = columns['source_type'][rows[position]] if kind == 'production' else None
            groups.setdefault(source or '?', []).append(position)
        broad_label = (f'{KIND_LABELS.get(kind, kind)} · {klass} (genel)' if kind == 'production'
                       else f'{KIND_LABELS.get(kind, kind)} (genel)')
        assignments: list[tuple[_Model, list[int]]] = []
        unscored: list[int] = []

        def fit(label: str, train: list[int], columns_used: list[int]) -> _Model:
            model = _Model(forest_class, label, kind, data[np.ix_(train, columns_used)],
                           [used[j] for j in columns_used], contamination)
            model.columns = columns_used
            stats.append(model)
            return model

        # 1) full feature set: own source group, else the kind × class model
        everything = [p for p in range(len(rows)) if valid[p]]
        all_columns = list(range(len(used)))
        fallback: list[int] = []
        for source, positions in sorted(groups.items()):
            complete = [p for p in positions if valid[p]]
            if len(complete) >= minimum:
                label = f'{source} · {klass}' if kind == 'production' else KIND_LABELS.get(kind, kind)
                assignments.append((fit(label, complete, all_columns), complete))
            else:
                fallback += complete
        if fallback:
            if len(everything) >= minimum:
                model = fit(broad_label, everything, all_columns)
                model.fallback_rows = len(fallback)
                assignments.append((model, fallback))
            else:
                skips['küçük_grup'] = skips.get('küçük_grup', 0) + len(fallback)
        # 2) rows missing some features: a model without exactly those features (never filled)
        patterns: dict[tuple, dict[str, list[int]]] = {}
        for source, positions in groups.items():
            for p in positions:
                if not valid[p]:
                    key = tuple(j for j in all_columns if present[p, j])
                    patterns.setdefault(key, {}).setdefault(source, []).append(p)
        for key, by_source in sorted(patterns.items()):
            missing = [FEATURE_LABELS[used[j]] for j in all_columns if j not in key]
            suffix = f" ({', '.join(missing)} olmadan)"
            if not key:
                unscored += [p for ps in by_source.values() for p in ps]
                continue
            columns_used = list(key)
            usable = [p for p in range(len(rows)) if present[p, columns_used].all()]
            broad = None                      # one broad reduced model per pattern, not per source
            for source, targets in sorted(by_source.items()):
                own = [p for p in groups[source] if present[p, columns_used].all()]
                if len(own) >= minimum:
                    label = (f'{source} · {klass}' if kind == 'production' else KIND_LABELS.get(kind, kind))
                    model = fit(label + suffix, own, columns_used)
                elif len(usable) >= minimum:
                    if broad is None:
                        broad = fit(broad_label + suffix, usable, columns_used)
                    model = broad
                else:
                    unscored += targets
                    continue
                model.fallback_rows += len(targets)
                assignments.append((model, targets))
        if unscored:
            skips['eksik_değişken'] = skips.get('eksik_değişken', 0) + len(unscored)
            empty = (~present[unscored]).sum(axis=0)
            parts = ', '.join(f'{used[j]} {int(empty[j])}' for j in np.argsort(-empty, kind='stable') if empty[j])
            skips.setdefault('eksik_ayrıntı', {})[class_label] = f'{len(unscored)} ({parts})'
        for model, positions in assignments:
            z, triggered, scores = model.score(data[np.ix_(positions, model.columns)])
            for offset in np.nonzero(triggered)[0]:
                row = rows[positions[offset]]
                model.triggered += 1
                findings.append({'kind': kind, 'meter': columns['meter'][row], 'period': columns['period'][row],
                                 'check': 'K6', 'score': float(scores[offset]), 'triggered': True,
                                 'reason': model.reason(z[offset]), 'peer_group': model.label,
                                 'deviation': None})
    stats_table = pa.table({
        'model': [m.label for m in stats], 'kind': [m.kind for m in stats],
        'rows': pa.array([m.rows for m in stats], pa.int64()),
        'fallback_rows': pa.array([m.fallback_rows for m in stats], pa.int64()),
        'triggered': pa.array([m.triggered for m in stats], pa.int64()),
        'features': [', '.join(m.features) for m in stats]}) if stats else _empty_stats()
    if not findings:
        return _empty_findings(), skips, stats_table
    findings.sort(key=lambda r: (r['kind'], r['meter'], r['period']))
    table = pa.table({c: [r[c] for r in findings] for c in FINDING_COLUMNS})
    return table.cast(_empty_findings().schema), skips, stats_table
