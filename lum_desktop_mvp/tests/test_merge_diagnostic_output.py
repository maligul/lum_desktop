"""Filesystem safety / JSON & CSV contract tests; real Parquet covered by Windows CLI tests."""
import csv
import inspect
import json
import re
from pathlib import Path

import pytest

from lum_app.storage.merge_diagnostic_output import write_merge_diagnostic_reports


class FakeConnection:
    """Fake only external DuckDB COPY IO; tests atomicity, presentation and row contract."""
    def __init__(self, rows=50, fail_copy=False, mismatch=False):
        self.rows=rows
        self.fail_copy=fail_copy
        self.mismatch=mismatch
        self.description=[]
        self._result=[]
        self.sqls=[]

    def execute(self, sql):
        self.sqls.append(sql)
        if sql.lstrip().upper().startswith('COPY '):
            if self.fail_copy:
                raise OSError('simulated disk full')
            path=re.search(r"TO '((?:''|[^'])+)'", sql).group(1).replace("''", "'")
            Path(path).write_bytes(b'PAR1-simulated')
        elif 'read_parquet' in sql and 'COUNT(*)' in sql:
            self._result=[(self.rows-1 if self.mismatch else self.rows,)]
        elif 'LIMIT ' in sql:
            size=int(re.search(r'LIMIT\s+(\d+)',sql).group(1))
            self.description=[(col,) for col in ('diagnostic_row','raw_summary_meter_id','raw_summary_period',
                                 '_lum_source_id','raw_alternative_id','classification','trim_ascii_flag')]
            self._result=[(i+1, '408080771', '2026-08', '987654321', '40Z-000771X', 'candidate_only', 1)
                          for i in range(min(size,self.rows))]
        return self

    def fetchone(self):
        return self._result[0]

    def fetchall(self):
        return self._result


def _summary(**kwargs):
    return {
        'period':'2026-08', 'dataset':'consumption',
        'summary_run_id':'r-s', 'meter_run_id':'r-m',
        'meter_dataset':'approved_meter_normalized',
        'summary_meter_id':'meterId','meter_meter_id':'meterId',
        'baseline': {'summary_rows':55,'matched_summary_rows':5,'unmatched_summary_rows':50},
        'hypotheses': {'trim_ascii_rows':10}, 'warnings':[],
        **kwargs,
    }


def test_all_unmatched_rows_exported_without_deduplication(tmp_path):
    connection=FakeConnection(rows=50)
    result=write_merge_diagnostic_reports(connection,summary=_summary(),
                                          details_sql='SELECT * FROM detailed_unmatched', output_root=tmp_path)
    assert result['details'].exists()
    assert result['summary'].exists()
    assert json.loads(result['summary'].read_text(encoding='utf-8'))['detail_rows']==50
    assert 'DISTINCT' not in connection.sqls[0].upper()


def test_masked_sample_has_no_raw_key(tmp_path):
    result=write_merge_diagnostic_reports(FakeConnection(),summary=_summary(),
                                          details_sql='SELECT 1',output_root=tmp_path)
    text=result['examples'].read_text(encoding='utf-8-sig')
    assert '408080771' not in text
    assert '987654321' not in text
    assert '40Z-000771X' not in text
    assert '***' in text


def test_unmasked_sample_requires_explicit_opt_in(tmp_path):
    result=write_merge_diagnostic_reports(FakeConnection(),summary=_summary(),
                            details_sql='SELECT 1',output_root=tmp_path,mask_sample=False)
    assert '408080771' in result['examples'].read_text(encoding='utf-8')


def test_sample_size_max_50_and_default_30(tmp_path):
    assert inspect.signature(write_merge_diagnostic_reports).parameters['sample_size'].default==30
    with pytest.raises(ValueError):
        write_merge_diagnostic_reports(FakeConnection(),summary=_summary(),details_sql='SELECT 1',
                                      output_root=tmp_path,sample_size=51)
    with pytest.raises(ValueError):
        write_merge_diagnostic_reports(FakeConnection(),summary=_summary(),details_sql='SELECT 1',
                                      output_root=tmp_path,sample_size=19)


def test_failed_copy_does_not_publish_complete_report(tmp_path):
    with pytest.raises(OSError):
        write_merge_diagnostic_reports(FakeConnection(fail_copy=True),summary=_summary(),
                                      details_sql='SELECT 1',output_root=tmp_path)
    assert not any(p.name=='summary.json' for p in tmp_path.rglob('summary.json'))
    assert not any(p.is_dir() for p in tmp_path.iterdir())


def test_json_contains_no_secrets_or_absolute_shared_paths(tmp_path):
    summary=_summary()
    summary['password']='confidential'
    summary['TGT']='super-secret'
    summary['url']='https://epys.example.com/secret'
    summary['source_files']=['/shared/really/secret.parquet']
    output=write_merge_diagnostic_reports(FakeConnection(),summary=summary,
                                           details_sql='SELECT 1',output_root=tmp_path)
    text=output['summary'].read_text(encoding='utf-8')
    for sensitive in ('confidential','super-secret','https://','/shared/really/secret.parquet'):
        assert sensitive not in text
    assert json.loads(text)['status']=='complete'


def test_complete_marker_only_when_counts_agree(tmp_path):
    with pytest.raises(ValueError, match='satır'):
        write_merge_diagnostic_reports(FakeConnection(mismatch=True),summary=_summary(),
                                      details_sql='SELECT 1',output_root=tmp_path)
    assert not any(p.name=='summary.json' for p in tmp_path.rglob('summary.json'))


def test_csv_sample_limited_by_sample_size(tmp_path):
    result=write_merge_diagnostic_reports(FakeConnection(),summary=_summary(),
                          details_sql='SELECT 1',output_root=tmp_path,sample_size=20)
    with result['examples'].open(encoding='utf-8-sig',newline='') as file:
        assert len(list(csv.DictReader(file))) == 20


def test_publish_retries_when_windows_holds_the_folder(tmp_path, monkeypatch):
    """23.12 (Windows): os.replace of the new folder failed once with WinError 5 while a scanner held
    a freshly written file. Publishing retries briefly instead of failing."""
    import lum_app.storage.merge_diagnostic_output as module
    real, calls = module.os.replace, []

    def flaky(source, target):
        calls.append(source)
        if len(calls) < 3:
            raise PermissionError(5, 'Erişim engellendi')
        return real(source, target)
    monkeypatch.setattr(module.os, 'replace', flaky)
    monkeypatch.setattr(module.time, 'sleep', lambda _s: None)
    result = write_merge_diagnostic_reports(FakeConnection(rows=50), summary=_summary(),
                                            details_sql='SELECT * FROM detailed_unmatched', output_root=tmp_path)
    assert len(calls) == 3 and result['directory'].is_dir()
