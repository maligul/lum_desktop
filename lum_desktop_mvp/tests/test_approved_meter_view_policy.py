"""The approved-meter viewer should prefer the same normalized dataset as screen 3."""
from types import SimpleNamespace

from lum_app.desktop.meter_view_policy import available_meter_views, select_meter_view, describe_meter_view


def _run(*, raw=3, normalized=1):
    return SimpleNamespace(datasets={
        "approved_meter": {"rows": raw},
        "approved_meter_normalized": {"rows": normalized},
    })


def test_normalized_is_the_default_when_both_datasets_exist():
    views = available_meter_views([_run()])
    assert [item[0] for item in views] == ["approved_meter_normalized", "approved_meter"]
    assert "1 satır" in views[0][1]
    assert "Ham" in views[1][1]
    assert select_meter_view(views, explicitly_selected=None) == "approved_meter_normalized"


def test_manual_raw_selection_is_preserved_during_run_change():
    views = available_meter_views([_run(raw=4, normalized=1)])
    assert select_meter_view(views, explicitly_selected="approved_meter") == "approved_meter"


def test_when_normalized_missing_raw_is_shown_instead_of_fake_normalization():
    views = available_meter_views([_run(raw=3, normalized=0)])
    assert [item[0] for item in views] == ["approved_meter"]
    assert select_meter_view(views) == "approved_meter"


def test_when_normalized_becomes_available_default_switches_from_automatic_raw():
    old_views = available_meter_views([_run(raw=3, normalized=0)])
    assert select_meter_view(old_views) == "approved_meter"
    new_views = available_meter_views([_run(raw=3, normalized=1)])
    assert select_meter_view(new_views, explicitly_selected=None) == "approved_meter_normalized"


def test_does_not_combine_raw_and_normalized_row_counts():
    views = available_meter_views([_run(raw=3, normalized=1), _run(raw=4, normalized=1)])
    assert "2 satır" in views[0][1]
    assert "7 satır" in views[1][1]


def test_view_description_tracks_actual_selection_for_export():
    assert 'ham kayıtları dışa aktarır' in describe_meter_view('approved_meter').lower()
    assert 'normalize sonuçları' in describe_meter_view('approved_meter_normalized').lower()


def test_all_runs_mode_warns_that_each_snapshot_may_repeat_meter():
    description = describe_meter_view('approved_meter_normalized', all_runs=True)
    assert 'farklı çekimlerde tekrar' in description.lower()
    assert 'toplam' in description.lower()
