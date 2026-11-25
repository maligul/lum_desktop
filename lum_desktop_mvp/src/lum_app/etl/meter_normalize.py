from __future__ import annotations

import numpy as np
import pandas as pd

from lum_app.errors import ConfigurationError

VALUE_COLS = ["supply", "withdrawal", "lossesSupply", "lossesWithdrawal"]
GROUP_COLS = ["meterId", "_lum_normalize_period"]


def _partial_covers_full_range(group: pd.DataFrame) -> bool:
    if group.empty:
        return False
    ordered = group.sort_values(["_start", "_end"])
    if ordered["_start"].iloc[0] != ordered["_min_start"].iloc[0]:
        return False
    if ordered["_end"].iloc[-1] != ordered["_max_end"].iloc[0]:
        return False
    if len(ordered) > 1:
        starts = ordered["_start"].iloc[1:].reset_index(drop=True)
        expected = ordered["_end"].iloc[:-1].reset_index(drop=True) + pd.Timedelta(1, unit="s")
        if not starts.equals(expected):
            return False
    return True


def normalize_approved_meter_frame(
    frame: pd.DataFrame,
    tolerance: float = 0.0001,
) -> pd.DataFrame:
    """Kullanıcının full/partial sayaç normalizasyon kuralının modüler sürümü."""

    if frame.empty:
        return frame.copy()
    required = set(["meterId", "version"] + VALUE_COLS + ["effectiveDateStart", "effectiveDateEnd"])
    missing = required - set(frame.columns)
    if missing:
        raise ConfigurationError(
            "Sayaç normalizasyonu için eksik sütunlar: " + ", ".join(sorted(missing))
        )

    df = frame.copy()
    df["meterId"] = df["meterId"].astype(str).str.strip()
    df["version"] = df["version"].astype(str).str.strip()
    df["_start"] = pd.to_datetime(df["effectiveDateStart"], errors="coerce")
    df["_end"] = pd.to_datetime(df["effectiveDateEnd"], errors="coerce")
    # Version is a reading revision, not a meter identity. The same meter may
    # arrive as partial revisions (1-8, 9-30) and one full-month revision.
    # Normalize them together, but never collapse different effective months.
    period = (
        df["effectiveDate"].astype(str).str.strip().str.extract(
            r"^(\d{4}-(?:0[1-9]|1[0-2]))", expand=False
        )
        if "effectiveDate" in df.columns
        else pd.Series(index=df.index, dtype="object")
    )
    period = period.fillna(df["_start"].astype(str).str.slice(0, 7))
    if not period.str.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])").all():
        raise ConfigurationError("Sayaç normalizasyonunda geçerli dönem belirlenemedi.")
    df["_lum_normalize_period"] = period
    df["_version_numeric"] = pd.to_numeric(df["version"], errors="coerce").fillna(-np.inf)
    for column in VALUE_COLS:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["_min_start"] = df.groupby(GROUP_COLS, dropna=False)["_start"].transform("min")
    df["_max_end"] = df.groupby(GROUP_COLS, dropna=False)["_end"].transform("max")
    # Group extrema alone are not a full month: a lone 1-8 September row
    # must remain a partial interval even though it spans its observed range.
    whole_month = (
        df["_start"].dt.strftime("%Y-%m").eq(df["_lum_normalize_period"])
        & df["_end"].dt.strftime("%Y-%m").eq(df["_lum_normalize_period"])
        & df["_start"].dt.day.eq(1)
        & df["_start"].dt.hour.eq(0)
        & df["_start"].dt.minute.eq(0)
        & df["_end"].dt.day.eq(df["_end"].dt.days_in_month)
        & df["_end"].dt.hour.eq(23)
        & df["_end"].dt.minute.eq(59)
        & df["_end"].dt.second.eq(59)
    )
    df["_is_full"] = (
        (df["_start"] == df["_min_start"])
        & (df["_end"] == df["_max_end"])
        & whole_month
    )
    group_info = df.groupby(GROUP_COLS, as_index=False, dropna=False).agg(
        original_row_count=("meterId", "size"), full_row_count=("_is_full", "sum")
    )

    partial = df.loc[~df["_is_full"]].copy()
    if partial.empty:
        partial_sums = pd.DataFrame(columns=GROUP_COLS + [f"{c}_partial_sum" for c in VALUE_COLS])
        partial_count = pd.DataFrame(columns=GROUP_COLS + ["_partial_count"])
        partial_coverage = pd.DataFrame(columns=GROUP_COLS + ["_partial_full_coverage"])
    else:
        partial_sums = (
            partial.groupby(GROUP_COLS, as_index=False, dropna=False)[VALUE_COLS]
            .sum(min_count=1)
            .rename(columns={column: f"{column}_partial_sum" for column in VALUE_COLS})
        )
        partial_count = (
            partial.groupby(GROUP_COLS, dropna=False).size().rename("_partial_count").reset_index()
        )
        coverage_rows: list[dict[str, object]] = []
        for keys, group in partial.groupby(GROUP_COLS, sort=False, dropna=False):
            coverage_rows.append(
                {
                    **dict(zip(GROUP_COLS, keys, strict=True)),
                    "_partial_full_coverage": _partial_covers_full_range(group),
                }
            )
        partial_coverage = pd.DataFrame(coverage_rows)

    full_all = df.loc[df["_is_full"]].copy()
    if full_all.empty:
        full_rows = full_all.copy()
    else:
        full_all["_value_non_null_count"] = full_all[VALUE_COLS].notna().sum(axis=1)
        full_all["_original_order"] = np.arange(len(full_all))
        full_rows = (
            full_all.sort_values(
                GROUP_COLS + ["_value_non_null_count", "_version_numeric", "_original_order"]
            )
            .drop_duplicates(subset=GROUP_COLS, keep="last")
            .copy()
        )

    multiple_full_groups = group_info.loc[group_info["full_row_count"] > 1, GROUP_COLS]
    if not full_rows.empty and not multiple_full_groups.empty:
        multi_full = full_all.merge(multiple_full_groups, on=GROUP_COLS, how="inner")
        multi_status = multiple_full_groups.copy()
        diff_columns: list[str] = []
        for column in VALUE_COLS:
            diff_name = f"_{column}_multi_full_diff"
            temp = (
                multi_full.groupby(GROUP_COLS, dropna=False)[column]
                .agg(
                    lambda values: (
                        values.dropna().max() - values.dropna().min()
                        if len(values.dropna()) > 1
                        else 0
                    )
                )
                .rename(diff_name)
                .reset_index()
            )
            multi_status = multi_status.merge(temp, on=GROUP_COLS, how="left")
            diff_columns.append(diff_name)
        multi_status["_multiple_full_consistent"] = (
            multi_status[diff_columns].fillna(0).abs().le(tolerance).all(axis=1)
        )
        full_rows = full_rows.merge(
            multi_status[GROUP_COLS + ["_multiple_full_consistent"]],
            on=GROUP_COLS,
            how="left",
        )
    elif not full_rows.empty:
        full_rows["_multiple_full_consistent"] = np.nan

    if not full_rows.empty:
        full_rows = full_rows.merge(group_info, on=GROUP_COLS, how="left")
        full_rows = full_rows.merge(partial_sums, on=GROUP_COLS, how="left")
        full_rows = full_rows.merge(partial_count, on=GROUP_COLS, how="left")
        full_rows = full_rows.merge(partial_coverage, on=GROUP_COLS, how="left")
        full_rows["_partial_count"] = (
            pd.to_numeric(full_rows["_partial_count"], errors="coerce")
            .astype("Float64")
            .fillna(0)
            .astype(int)
        )
        full_rows["_partial_full_coverage"] = (
            full_rows["_partial_full_coverage"].astype("boolean").fillna(False).astype(bool)
        )
        for column in VALUE_COLS:
            full_rows[f"{column}_full_value"] = full_rows[column]
            full_rows[f"{column}_diff"] = (
                full_rows[f"{column}_partial_sum"] - full_rows[f"{column}_full_value"]
            )
        difference_columns = [f"{column}_diff" for column in VALUE_COLS]
        full_rows["_consistent"] = False
        valid_coverage = (full_rows["_partial_count"] > 0) & full_rows["_partial_full_coverage"]
        full_rows.loc[valid_coverage, "_consistent"] = (
            full_rows.loc[valid_coverage, difference_columns].abs().le(tolerance).all(axis=1)
        )
        conditions = [
            full_rows["_multiple_full_consistent"].eq(False),
            full_rows["_multiple_full_consistent"].eq(True) & full_rows["_partial_count"].eq(0),
            full_rows["_multiple_full_consistent"].eq(True)
            & full_rows["_partial_full_coverage"]
            & full_rows["_consistent"],
            full_rows["_multiple_full_consistent"].eq(True)
            & full_rows["_partial_full_coverage"]
            & ~full_rows["_consistent"],
            full_rows["_multiple_full_consistent"].eq(True)
            & full_rows["_partial_count"].gt(0)
            & ~full_rows["_partial_full_coverage"],
            full_rows["full_row_count"].eq(1) & full_rows["_partial_count"].eq(0),
            full_rows["full_row_count"].eq(1)
            & full_rows["_partial_full_coverage"]
            & full_rows["_consistent"],
            full_rows["full_row_count"].eq(1)
            & full_rows["_partial_full_coverage"]
            & ~full_rows["_consistent"],
            full_rows["full_row_count"].eq(1)
            & full_rows["_partial_count"].gt(0)
            & ~full_rows["_partial_full_coverage"],
        ]
        choices = [
            "birden_fazla_full_satır_tutarsız",
            "birden_fazla_full_satır_tutarlı",
            "birden_fazla_full_satır_tutarlı_partial_uyumlu",
            "birden_fazla_full_satır_tutarlı_partial_uyumsuz",
            "birden_fazla_full_satır_tutarlı_partial_eksik",
            "tek_full_satır",
            "tutarlı_full_satır_kullanıldı",
            "tutarsız_full_satır_kullanıldı",
            "partial_eksik_full_satır_kullanıldı",
        ]
        full_rows["kontrol_durumu"] = np.select(conditions, choices, default="kontrol_edilemedi")
        full_rows["normalize_kaynak"] = "full_range_row"

    if not full_rows.empty:
        groups_with_full = full_rows[GROUP_COLS].drop_duplicates()
        no_full = df.merge(groups_with_full.assign(_has_full=True), on=GROUP_COLS, how="left")
        no_full = no_full.loc[no_full["_has_full"].isna()].copy()
    else:
        no_full = df.copy()
        no_full["_has_full"] = np.nan

    if no_full.empty:
        no_full_base = pd.DataFrame()
    else:
        # Partial versions can overlap. If they do, adding their totals
        # would double-count energy. Fail closed for this group and keep
        # the original rows available for a manual review.
        no_full = no_full.sort_values(GROUP_COLS + ["_start", "_end"]).copy()
        running_end = no_full.groupby(GROUP_COLS, dropna=False)["_end"].cummax()
        previous_end = running_end.groupby(
            [no_full[column] for column in GROUP_COLS], dropna=False
        ).shift(1)
        invalid_intervals = (
            no_full["_start"].isna() | no_full["_end"].isna()
            | (no_full["_start"] > no_full["_end"])
        )
        no_full["_has_overlap"] = (
            (no_full["_start"] <= previous_end) | invalid_intervals
        )
        overlaps = (
            no_full.groupby(GROUP_COLS, as_index=False, dropna=False)["_has_overlap"]
            .any()
        )
        no_full_base = (
            no_full.sort_values(GROUP_COLS + ["_start", "_end"])
            .drop_duplicates(subset=GROUP_COLS, keep="first")
            .copy()
        )
        no_full_sums = no_full.groupby(GROUP_COLS, as_index=False, dropna=False)[VALUE_COLS].sum(
            min_count=1
        )
        no_full_base = no_full_base.drop(columns=VALUE_COLS).merge(
            no_full_sums, on=GROUP_COLS, how="left"
        )
        no_full_ranges = no_full.groupby(GROUP_COLS, as_index=False, dropna=False).agg(
            _real_min_start=("_start", "min"), _real_max_end=("_end", "max")
        )
        no_full_base = no_full_base.merge(no_full_ranges, on=GROUP_COLS, how="left")
        no_full_base["effectiveDateStart"] = no_full_base["_real_min_start"]
        no_full_base["effectiveDateEnd"] = no_full_base["_real_max_end"]
        no_full_base["kontrol_durumu"] = "full_satır_yok_parçalar_toplandı"
        no_full_base["normalize_kaynak"] = "partial_rows_summed"
        no_full_base = no_full_base.merge(group_info, on=GROUP_COLS, how="left")
        no_full_base = no_full_base.drop(columns=["_has_overlap"], errors="ignore")
        no_full_base = no_full_base.merge(overlaps, on=GROUP_COLS, how="left")
        conflict = no_full_base["_has_overlap"].fillna(False).astype(bool)
        no_full_base.loc[conflict, VALUE_COLS] = np.nan
        no_full_base.loc[conflict, "kontrol_durumu"] = "cakisan_araliklar_toplanmadi"
        no_full_base.loc[conflict, "normalize_kaynak"] = "overlap_review_required"

    if not full_rows.empty:
        full_rows["effectiveDateStart"] = full_rows["_min_start"]
        full_rows["effectiveDateEnd"] = full_rows["_max_end"]

    result_parts = [part for part in (full_rows, no_full_base) if not part.empty]
    result = (
        pd.concat(result_parts, ignore_index=True, sort=False) if result_parts else pd.DataFrame()
    )
    helper_columns = [
        "_start",
        "_end",
        "_min_start",
        "_max_end",
        "_is_full",
        "_consistent",
        "_partial_count",
        "_partial_full_coverage",
        "_multiple_full_consistent",
        "_value_non_null_count",
        "_original_order",
        "_version_numeric",
        "_lum_normalize_period",
        "_has_overlap",
        "_has_full",
        "_real_min_start",
        "_real_max_end",
    ]
    return result.drop(columns=helper_columns, errors="ignore").reset_index(drop=True)
