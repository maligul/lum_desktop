#!/usr/bin/env python3
"""EPYS saatlik servis yanıt süresi duman testi (ham ölçüm).

Soru: Ekran 4 saatlik TÜKETİM çekimi gerçekten EPYS yanıt süresi yüzünden mi
yavaş, ve eşzamanlı istekler yanıtı uzatıyor mu?

Ne yapar:
  * Son (veya --monthly-run ile verilen) Ekran 1 çekiminin Parquet
    dosyalarından üretim ve tüketim detay ID'lerini OKUR (salt okuma).
  * Her ID için TEK bir POST atar (yalnızca ilk sayfa, uygulamanın kullandığı
    URL / parametre / sayfa boyutu). Yeniden deneme YOK, sayfalama YOK,
    uygulamanın kuyruk/yazıcı/katalog kodu YOK. Yanıt gövdesi sayılır ve atılır.
  * Faz 1 - SIRALI: tek istek, ardından sabit bekleme (--gap). Üretim ve
    tüketim istekleri dönüşümlü gider (U, T, U, T ...) -> iki servis aynı
    dakikalarda ölçülür, saat farkı karşılaştırmayı bozmaz.
  * Faz 2 - EŞZAMANLI: --workers iş parçacığı; her biri her isteğinden önce
    rastgele süre bekler (--jitter-min..--jitter-max). Yine dönüşümlü görevler,
    Faz 1'den FARKLI ID'ler (önbellek etkisi olmasın).
  * Her fazdan önce her servise 1 ısınma isteği (bağlantı kurulumu) atılır,
    istatistiğe katılmaz.

Ölçülenler (istek başına):
  sunucu   = isteğin gönderilmesinden yanıt başlıklarının gelmesine kadar
             (requests 'elapsed'; EPYS'in düşünme + kuyruk süresi)
  toplam   = gövde indirme dahil süre
  bayt, satır sayısı, HTTP durumu, EPYS errorCode

Yazma: varsayılan olarak HİÇBİR dosya yazılmaz; sonuç ekrana basılır.
--save verilirse yalnızca yerel lum_health_reports klasörüne özet yazılır.
Ortak klasöre asla yazmaz. TGT/parola ekrana veya dosyaya yazılmaz.

Kullanım (proje klasöründe):
  önizleme (istek yok):
    .\\.venv\\Scripts\\python.exe scripts\\epys_latency_probe.py --config config.toml --period 2026-11
  çalıştır:
    .\\.venv\\Scripts\\python.exe scripts\\epys_latency_probe.py --config config.toml --period 2026-11 --execute
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import random
import re
import statistics
import sys
import threading
import time
from typing import Any

DATASETS = ("production", "consumption")
LABEL = {"production": "Uretim", "consumption": "Tuketim"}
_CODE = re.compile(r'"errorCode"\s*:\s*"([^"]+)"')


@dataclass
class Sample:
    phase: str
    dataset: str
    source_id: str
    started: float                 # monotonic, relative to probe start
    server_seconds: float | None = None
    total_seconds: float | None = None
    status: int | None = None
    rows: int | None = None
    bytes: int | None = None
    error: str = ""
    in_flight: int = 1
    warmup: bool = False
    page: int = 1
    page_size: int = 0
    total_pages: int | None = None


@dataclass
class Target:
    url: str
    parameter: str
    page_size: int


@dataclass
class ProbeResult:
    samples: list[Sample] = field(default_factory=list)


def _count_items(body: Any) -> int | None:
    return _page_info(body)[0]


def _page_info(body: Any) -> tuple[int | None, int | None]:
    """(items on this page, totalPages if the service reports it)."""
    try:
        content = body["body"]["content"]
    except (KeyError, TypeError):
        return None, None
    if isinstance(content, dict):
        items = content.get("items")
        total = content.get("totalPages")
        try:
            total = int(total) if total is not None else None
        except (TypeError, ValueError):
            total = None
        return (len(items) if isinstance(items, list) else None), total
    return (len(content) if isinstance(content, list) else None), None


_X509_STRICT = [True]          # set from config [http] x509_strict in main()


def make_session(verify):
    """Plain keep-alive session WITHOUT any retry (raw timings).

    Uses the app's TlsAdapter so ``[http] x509_strict = false`` (corporate VPN
    certificates without Authority Key Identifier) applies here too.
    """
    import requests

    try:
        from lum_app.api.tls import TlsAdapter
    except ImportError:                          # older app without tls.py
        from requests.adapters import HTTPAdapter as TlsAdapter  # type: ignore[assignment]
        extra = {}
    else:
        extra = {"x509_strict": _X509_STRICT[0]}
    session = requests.Session()
    adapter = TlsAdapter(max_retries=0, pool_connections=4, pool_maxsize=4, **extra)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.verify = verify
    return session


class _InFlight:
    def __init__(self) -> None:
        self.value = 0
        self.lock = threading.Lock()

    def enter(self) -> int:
        with self.lock:
            self.value += 1
            return self.value

    def leave(self) -> None:
        with self.lock:
            self.value -= 1


def one_request(session, target: Target, dataset: str, source_id: Any, token: Callable[[], str],
                timeout: float, phase: str, t0: float, in_flight: _InFlight,
                warmup: bool = False, page: int = 1, page_size: int | None = None) -> Sample:
    import requests

    size = page_size or target.page_size
    sample = Sample(phase=phase, dataset=dataset, source_id=str(source_id),
                    started=time.monotonic() - t0, warmup=warmup, page=page, page_size=size)
    payload = {target.parameter: source_id, "page": {"number": page, "size": size}}
    headers = {"Content-Type": "application/json", "Accept": "application/json", "TGT": token()}
    sample.in_flight = in_flight.enter()
    started = time.perf_counter()
    try:
        response = session.post(target.url, json=payload, headers=headers, timeout=(15, timeout))
        content = response.content                     # full body download
        sample.total_seconds = time.perf_counter() - started
        sample.server_seconds = response.elapsed.total_seconds()
        sample.status = response.status_code
        sample.bytes = len(content)
        if response.status_code == 200:
            try:
                sample.rows, sample.total_pages = _page_info(json.loads(content))
            except ValueError:
                sample.error = "JSON degil"
        else:
            codes = sorted(set(_CODE.findall(response.text[:4000])))
            sample.error = f"HTTP {response.status_code}" + (f" {','.join(codes)}" if codes else "")
    except requests.Timeout:
        sample.total_seconds = time.perf_counter() - started
        sample.error = "zaman asimi"
    except requests.RequestException as exc:
        sample.total_seconds = time.perf_counter() - started
        sample.error = type(exc).__name__
    finally:
        in_flight.leave()
    return sample


def interleave(ids: dict[str, list[Any]]) -> list[tuple[str, Any]]:
    tasks: list[tuple[str, Any]] = []
    longest = max((len(values) for values in ids.values()), default=0)
    for index in range(longest):
        for dataset in DATASETS:
            values = ids.get(dataset, [])
            if index < len(values):
                tasks.append((dataset, values[index]))
    return tasks


def run_sequential(targets, tasks, warm, token, *, gap, timeout, verify, t0, sink,
                   sleep=time.sleep) -> None:
    session = make_session(verify)
    in_flight = _InFlight()
    for dataset, source_id in warm:
        sink(one_request(session, targets[dataset], dataset, source_id, token, timeout,
                         "sirali", t0, in_flight, warmup=True))
        sleep(gap)
    for index, (dataset, source_id) in enumerate(tasks, 1):
        sample = one_request(session, targets[dataset], dataset, source_id, token, timeout,
                             "sirali", t0, in_flight)
        sink(sample)
        _progress("sirali", index, len(tasks), sample)
        if index < len(tasks):
            sleep(gap)


def run_concurrent(targets, tasks, warm, token, *, workers, jitter, timeout, verify, t0, sink,
                   seed, sleep=time.sleep) -> None:
    session = make_session(verify)
    warm_flight = _InFlight()
    for dataset, source_id in warm:
        sink(one_request(session, targets[dataset], dataset, source_id, token, timeout,
                         "eszamanli", t0, warm_flight, warmup=True))
    queue = list(tasks)
    lock = threading.Lock()
    in_flight = _InFlight()
    done = [0]

    def worker(number: int) -> None:
        rng = random.Random(seed * 1000 + number)
        own = make_session(verify)
        while True:
            with lock:
                if not queue:
                    return
                dataset, source_id = queue.pop(0)
            sleep(rng.uniform(*jitter))
            sample = one_request(own, targets[dataset], dataset, source_id, token, timeout,
                                 "eszamanli", t0, in_flight)
            with lock:
                sink(sample)
                done[0] += 1
                _progress("eszamanli", done[0], len(tasks), sample)

    threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


_QUIET = [False]


def _progress(phase, index, total, sample: Sample) -> None:
    if _QUIET[0]:
        return
    server = f"{sample.server_seconds:.2f}" if sample.server_seconds is not None else "-"
    print(f"  [{phase} {index}/{total}] {LABEL[sample.dataset]:7} sunucu={server} sn "
          f"paralel={sample.in_flight} {sample.error}", flush=True)


def _pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    k = (len(ordered) - 1) * p
    low = int(k)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (k - low)


def stats(samples: list[Sample]) -> dict[str, Any]:
    ok = [s for s in samples if s.status == 200 and s.server_seconds is not None]
    server = [s.server_seconds for s in ok]
    total = [s.total_seconds for s in ok if s.total_seconds is not None]
    errors = Counter(s.error for s in samples if s.error)
    return {
        "n": len(samples), "ok": len(ok),
        "empty": sum(1 for s in ok if s.rows == 0),
        "server_median": statistics.median(server) if server else None,
        "server_mean": statistics.mean(server) if server else None,
        "server_p90": _pct(server, 0.9) if server else None,
        "server_max": max(server) if server else None,
        "total_median": statistics.median(total) if total else None,
        "download_median": (statistics.median([s.total_seconds - s.server_seconds for s in ok])
                            if ok else None),
        "bytes_median": statistics.median([s.bytes or 0 for s in ok]) if ok else None,
        "rows_median": statistics.median([s.rows or 0 for s in ok]) if ok else None,
        "in_flight_median": statistics.median([s.in_flight for s in samples]) if samples else None,
        "in_flight_mean": statistics.mean([s.in_flight for s in samples]) if samples else None,
        "errors": dict(errors),
    }


def _f(value, digits=2, unit=" sn") -> str:
    return "-" if value is None else f"{value:.{digits}f}{unit}"


def report_lines(result: ProbeResult, settings: dict[str, Any]) -> list[str]:
    lines = [f"EPYS saatlik servis ham yanit suresi testi  {datetime.now().isoformat(timespec='seconds')}"]
    lines += [f"  {key}: {value}" for key, value in settings.items()]
    lines.append("")
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for phase in ("sirali", "eszamanli"):
        phase_samples = [s for s in result.samples if s.phase == phase and not s.warmup]
        if not phase_samples:
            continue
        lines.append(f"== Faz: {phase.upper()} ==")
        lines.append("servis   n  basarili bos  sunucu-ortanca  sunucu-p90  sunucu-max  "
                     "indirme-ort  satir-ort  KB-ort  paralel-ort  hatalar")
        for dataset in DATASETS:
            subset = [s for s in phase_samples if s.dataset == dataset]
            if not subset:
                continue
            st = stats(subset)
            table[(phase, dataset)] = st
            kb = "-" if st["bytes_median"] is None else f"{st['bytes_median'] / 1024:.0f}"
            lines.append(
                f"{LABEL[dataset]:7} {st['n']:3} {st['ok']:8} {st['empty']:3}  "
                f"{_f(st['server_median']):>14}  {_f(st['server_p90']):>10}  "
                f"{_f(st['server_max']):>10}  {_f(st['download_median']):>11}  "
                f"{_f(st['rows_median'], 0, ''):>9}  {kb:>6}  "
                f"{_f(st['in_flight_median'], 1, ''):>11}  "
                f"{', '.join(f'{k}={v}' for k, v in st['errors'].items()) or '-'}")
        lines.append("")
    lines.append("== Karsilastirma ==")
    for phase in ("sirali", "eszamanli"):
        p, c = table.get((phase, "production")), table.get((phase, "consumption"))
        if p and c and p["server_median"] and c["server_median"]:
            ratio = c["server_median"] / p["server_median"]
            lines.append(f"  {phase}: tuketim / uretim sunucu suresi = {ratio:.2f}x "
                         f"({_f(c['server_median'])} / {_f(p['server_median'])})")
    for dataset in DATASETS:
        s, e = table.get(("sirali", dataset)), table.get(("eszamanli", dataset))
        if s and e and s["server_mean"] and e["server_mean"]:
            ratio = e["server_mean"] / s["server_mean"]
            gain = (e["in_flight_mean"] or 1) / ratio
            lines.append(f"  {LABEL[dataset]}: eszamanli / sirali ORTALAMA sunucu suresi = {ratio:.2f}x "
                         f"({_f(e['server_mean'])} / {_f(s['server_mean'])}); "
                         f"~{e['in_flight_mean']:.1f} paralelde is hacmi ~{gain:.1f}x")
    lines.append("")
    lines.append("== Yorum ==")
    lines += interpret(table)
    return lines


def interpret(table: dict[tuple[str, str], dict[str, Any]]) -> list[str]:
    out = []
    p, c = table.get(("sirali", "production")), table.get(("sirali", "consumption"))
    if p and c and p["server_median"] and c["server_median"]:
        ratio = c["server_median"] / p["server_median"]
        if ratio >= 1.5:
            out.append(f"- Tek tek ve araliklarla gonderilen isteklerde bile tuketim servisi uretimden "
                       f"{ratio:.1f} kat yavas: yavaslik EPYS'in tuketim servisinin kendisinde.")
        elif ratio <= 1 / 1.5:
            out.append(f"- Siralida tuketim uretimden {1 / ratio:.1f} kat HIZLI: tuketim servisi kendi "
                       "basina yavas degil.")
        else:
            out.append("- Siralida iki servisin yanit suresi benzer (fark 1.5 kattan az): "
                       "tek istekte tuketim servisi belirgin yavas degil.")
        for name, st in (("uretim", p), ("tuketim", c)):
            if st["download_median"] is not None and st["server_median"] and \
                    st["download_median"] > st["server_median"]:
                out.append(f"- {name}: govde indirme sunucu suresinden uzun; yanit boyutu/ag etkili.")
    # Throughput decides, not the median: N parallel requests whose MEAN time
    # grows by r give ~N/r times the requests per second (v2 of this verdict).
    for dataset in DATASETS:
        s, e = table.get(("sirali", dataset)), table.get(("eszamanli", dataset))
        if s and e and s["server_mean"] and e["server_mean"]:
            ratio = e["server_mean"] / s["server_mean"]
            gain = (e["in_flight_mean"] or 1) / ratio
            if gain >= 1.5:
                out.append(f"- {LABEL[dataset]}: eszamanlilik ortalama yaniti {ratio:.2f}x uzatiyor ama "
                           f"~{e['in_flight_mean']:.1f} paralelde is hacmi ~{gain:.1f}x artiyor; "
                           "paralel istek hizlandirir (uyarlamali paralellik uygun).")
            else:
                out.append(f"- {LABEL[dataset]}: eszamanli isteklerde ortalama yanit {ratio:.1f} kat "
                           f"uzuyor, is hacmi yalniz ~{gain:.1f}x; EPYS ayni anda gelen istekleri "
                           "kuyruga aliyor/sinirliyor. Paralel istek sayisini artirmak hizlandirmaz.")
    errors = sum(sum(st["errors"].values()) for st in table.values())
    if errors:
        out.append(f"- Toplam {errors} hatali istek var (tablodaki 'hatalar' sutunu); 429/503 "
                   "varsa EPYS sinirlama yapiyor demektir.")
    return out or ["- Yorum icin yeterli basarili istek yok."]


MAX_PAGES_PER_ID = 100


def fetch_all_pages(session, target: Target, dataset: str, source_id: Any, size: int,
                    token: Callable[[], str], *, timeout: float, gap: float, t0: float,
                    sink, sleep=time.sleep) -> None:
    """Sequentially page through ONE ID with page size ``size`` (like screen 4)."""
    in_flight = _InFlight()
    for page in range(1, MAX_PAGES_PER_ID + 1):
        sample = one_request(session, target, dataset, source_id, token, timeout,
                             f"sayfa{size}", t0, in_flight, page=page, page_size=size)
        sink(sample)
        if sample.status != 200 or sample.rows is None:
            return
        if sample.total_pages is not None:
            if page >= sample.total_pages:
                return
        elif sample.rows < size:
            return
        sleep(gap)


def run_page_sizes(targets, ids: dict[str, list[Any]], token, *, sizes: list[int],
                   ids_per_size: int, gap: float, timeout: float, verify, seed: int,
                   sleep=time.sleep) -> ProbeResult:
    """For every page size: distinct IDs per service, all pages, sequential."""
    result = ProbeResult()
    session = make_session(verify)
    t0 = time.monotonic()
    warm = _InFlight()
    for dataset in DATASETS:                        # connection warm-up, not counted
        if ids.get(dataset):
            result.samples.append(one_request(session, targets[dataset], dataset, ids[dataset][0],
                                              token, timeout, "isinma", t0, warm, warmup=True))
    plan = []
    for dataset in DATASETS:
        pool = ids.get(dataset, [])[1:]
        for index, size in enumerate(sizes):
            chunk = pool[index * ids_per_size:(index + 1) * ids_per_size]
            plan += [(dataset, size, source_id) for source_id in chunk]
    random.Random(seed).shuffle(plan)               # sizes/services interleaved in time
    for number, (dataset, size, source_id) in enumerate(plan, 1):
        before = len(result.samples)
        fetch_all_pages(session, targets[dataset], dataset, source_id, size, token,
                        timeout=timeout, gap=gap, t0=t0, sink=result.samples.append, sleep=sleep)
        pages = result.samples[before:]
        if not _QUIET[0]:
            total = sum(s.server_seconds or 0 for s in pages)
            rows = sum(s.rows or 0 for s in pages)
            errors = ",".join(sorted({s.error for s in pages if s.error}))
            print(f"  [sayfa {number}/{len(plan)}] {LABEL[dataset]:7} size={size:<5} "
                  f"{len(pages)} sayfa, {rows} satir, sunucu toplam {total:.2f} sn {errors}",
                  flush=True)
        sleep(gap)
    return result


def page_report_lines(result: ProbeResult, settings: dict[str, Any], totals: dict[str, int],
                      workers_for_projection: int = 10) -> list[str]:
    lines = [f"EPYS sayfa boyutu testi  {datetime.now().isoformat(timespec='seconds')}"]
    lines += [f"  {key}: {value}" for key, value in settings.items()]
    lines += ["", "servis   sayfa  ID  sayfa/ID  satir/ID  ilk-sayfa-ort  sayfa-basi-ort  "
                  "ID-basi-toplam-ort  ID-basi-ortanca  hatalar"]
    best: dict[str, tuple[float, int]] = {}
    for dataset in DATASETS:
        sizes = sorted({s.page_size for s in result.samples
                        if s.dataset == dataset and s.phase.startswith("sayfa")})
        for size in sizes:
            samples = [s for s in result.samples
                       if s.dataset == dataset and s.phase == f"sayfa{size}"]
            by_id: dict[str, list[Sample]] = {}
            for sample in samples:
                by_id.setdefault(sample.source_id, []).append(sample)
            complete = [v for v in by_id.values() if all(s.status == 200 for s in v)]
            if not complete:
                continue
            per_id = [sum(s.server_seconds or 0 for s in v) for v in complete]
            first = [v[0].server_seconds for v in complete if v[0].server_seconds is not None]
            each = [s.server_seconds for v in complete for s in v if s.server_seconds is not None]
            errors = Counter(s.error for s in samples if s.error)
            mean_id = statistics.mean(per_id)
            best_entry = best.get(dataset)
            if best_entry is None or mean_id < best_entry[0]:
                best[dataset] = (mean_id, size)
            lines.append(
                f"{LABEL[dataset]:7} {size:6} {len(complete):3} "
                f"{statistics.mean(len(v) for v in complete):9.1f} "
                f"{statistics.mean(sum(s.rows or 0 for s in v) for v in complete):9.0f} "
                f"{_f(statistics.mean(first)):>14} {_f(statistics.mean(each)):>15} "
                f"{_f(mean_id):>19} {_f(statistics.median(per_id)):>16}  "
                f"{', '.join(f'{k}={v}' for k, v in errors.items()) or '-'}")
    lines += ["", "== Tahmin (tum donem, %d paralel, eszamanlilik etkisi haric) ==" % workers_for_projection]
    for dataset, (mean_id, size) in best.items():
        hours = totals.get(dataset, 0) * mean_id / workers_for_projection / 3600
        lines.append(f"  {LABEL[dataset]}: en iyi sayfa boyutu {size} -> ID basi {mean_id:.2f} sn, "
                     f"{totals.get(dataset, 0):,} ID icin ~{hours:.1f} saat")
    return lines


def resolve_ids(config, period: str, monthly_run: str | None, per_dataset: int, seed: int,
                needed_override: int | None = None):
    from lum_app.etl.helpers import distinct_values
    from lum_app.paths import RootLayout
    from lum_app.storage.catalog import RunCatalog

    layout = RootLayout(config.common_root)
    catalog = RunCatalog(layout)
    run = catalog.get(monthly_run) if monthly_run else catalog.latest("monthly_summary", period)
    if run.group != "monthly_summary" or run.period != period:
        raise SystemExit(f"{run.run_id} bu donemin Ekran 1 cekimi degil")
    ids: dict[str, list[Any]] = {}
    totals: dict[str, int] = {}
    # Deliberately no run_read_lease: it writes an in-use marker to the share,
    # and this probe must not write anything there. Reading takes ~1 s.
    if True:
        for dataset in DATASETS:
            values = distinct_values(catalog.files(run, dataset), config.columns.detail_id_for(dataset))
            unique = sorted({str(v): v for v in values}.items())
            totals[dataset] = len(unique)
            # 1 warm-up + per_dataset sequential + per_dataset concurrent, all distinct
            needed = min(len(unique), needed_override or (2 * per_dataset + 2))
            ids[dataset] = [value for _, value in random.Random(seed).sample(unique, needed)]
    return run.run_id, ids, totals


def run_probe(targets: dict[str, Target], ids: dict[str, list[Any]], token: Callable[[], str], *,
              per_dataset: int, gap: float, workers: int, jitter: tuple[float, float],
              timeout: float, verify, phases: str, seed: int, sleep=time.sleep) -> ProbeResult:
    result = ProbeResult()
    lock = threading.Lock()

    def sink(sample: Sample) -> None:
        with lock:
            result.samples.append(sample)

    t0 = time.monotonic()
    # Layout per dataset: [warm-up 1][sequential N][concurrent N][warm-up 2] - no ID twice.
    warm1 = [(d, ids[d][0]) for d in DATASETS if ids.get(d)]
    seq = {d: ids[d][1:1 + per_dataset] for d in DATASETS if d in ids}
    conc = {d: ids[d][1 + per_dataset:1 + 2 * per_dataset] for d in DATASETS if d in ids}
    warm2 = [(d, ids[d][1 + 2 * per_dataset]) for d in DATASETS
             if len(ids.get(d, [])) > 1 + 2 * per_dataset] or warm1
    if phases in ("both", "seq"):
        print(f"Faz 1 SIRALI: {sum(map(len, seq.values()))} istek, aralarda {gap} sn", flush=True)
        run_sequential(targets, interleave(seq), warm1, token, gap=gap, timeout=timeout,
                       verify=verify, t0=t0, sink=sink, sleep=sleep)
    if phases in ("both", "conc"):
        tasks = interleave(conc if phases == "both" else seq)
        print(f"Faz 2 ESZAMANLI: {len(tasks)} istek, {workers} isci, her istekten once "
              f"{jitter[0]}-{jitter[1]} sn rastgele bekleme", flush=True)
        run_concurrent(targets, tasks, warm2 if phases == "both" else warm1, token, workers=workers, jitter=jitter,
                       timeout=timeout, verify=verify, t0=t0, sink=sink, seed=seed, sleep=sleep)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--period", required=True, help="YYYY-AA")
    parser.add_argument("--monthly-run", help="ID'lerin alinacagi Ekran 1 run_id (varsayilan: en yeni)")
    parser.add_argument("--per-dataset", type=int, default=30, help="faz basina servis basina istek (5-100)")
    parser.add_argument("--gap", type=float, default=1.0, help="sirali fazda istekler arasi bekleme sn (>=0.5)")
    parser.add_argument("--workers", type=int, default=10, help="eszamanli faz isci sayisi (2-20)")
    parser.add_argument("--jitter-min", type=float, default=0.5)
    parser.add_argument("--jitter-max", type=float, default=3.0)
    parser.add_argument("--timeout", type=float, default=120.0, help="okuma zaman asimi sn")
    parser.add_argument("--phases", choices=("both", "seq", "conc"), default="both")
    parser.add_argument("--page-sizes", help="SAYFA BOYUTU MODU: ornek 15,100,2000 - her boyut icin "
                        "ayri ID'ler, ID'nin tum sayfalari sirayla cekilir")
    parser.add_argument("--ids-per-size", type=int, default=5, help="sayfa modunda boyut/servis basina ID (2-20)")
    parser.add_argument("--page-gap", type=float, default=0.3, help="sayfa modunda istekler arasi bekleme sn (>=0.2)")
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--quiet", action="store_true", help="istek basina satir basma")
    parser.add_argument("--save", action="store_true",
                        help="ozeti yerel lum_health_reports klasorune yaz (ortak alana asla)")
    parser.add_argument("--execute", action="store_true", help="canli istekleri baslat")
    args = parser.parse_args()
    if not 5 <= args.per_dataset <= 100:
        parser.error("--per-dataset 5-100 olmali")
    if args.gap < 0.5:
        parser.error("--gap en az 0.5 sn olmali (EPYS'i yormamak icin)")
    if not 2 <= args.workers <= 20:
        parser.error("--workers 2-20 olmali")
    if not 0.2 <= args.jitter_min <= args.jitter_max <= 30:
        parser.error("0.2 <= --jitter-min <= --jitter-max <= 30 olmali")
    _QUIET[0] = args.quiet
    sizes: list[int] = []
    if args.page_sizes:
        try:
            sizes = sorted({int(x) for x in args.page_sizes.split(",") if x.strip()})
        except ValueError:
            parser.error("--page-sizes ornek: 15,100,2000")
        if not sizes or min(sizes) < 1 or max(sizes) > 10000 or len(sizes) > 6:
            parser.error("--page-sizes 1-10000 arasi en fazla 6 deger")
        if not 2 <= args.ids_per_size <= 20:
            parser.error("--ids-per-size 2-20 olmali")
        if args.page_gap < 0.2:
            parser.error("--page-gap en az 0.2 sn olmali")

    src = Path(__file__).resolve().parents[1] / "src"
    sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import normalize_period

    config = load_config(args.config)
    _X509_STRICT[0] = bool(getattr(config.http, "x509_strict", True))
    config.require_urls(*(f"hourly_{d}_url" for d in DATASETS))
    period = normalize_period(args.period)
    run_id, ids, totals = resolve_ids(
        config, period, args.monthly_run, args.per_dataset, args.seed,
        needed_override=(1 + len(sizes) * args.ids_per_size) if sizes else None)
    targets = {d: Target(config.services.hourly_url_for(d), config.services.hourly_parameter_for(d),
                         config.etl.hourly_page_size) for d in DATASETS}
    settings = {
        "donem": period, "Ekran 1 run": run_id,
        "toplam ID": ", ".join(f"{LABEL[d]} {totals[d]:,}" for d in DATASETS),
        "istek/servis/faz": args.per_dataset, "sirali bekleme": f"{args.gap} sn",
        "eszamanli": f"{args.workers} isci, {args.jitter_min}-{args.jitter_max} sn rastgele",
        "sayfa boyutu": config.etl.hourly_page_size, "yeniden deneme": "yok",
        "servisler": ", ".join(f"{LABEL[d]}={targets[d].url.rsplit('/', 1)[-1]}?{targets[d].parameter}"
                               for d in DATASETS),
    }
    planned = (2 * args.per_dataset if args.phases != "both" else 4 * args.per_dataset) + 4
    if sizes:
        settings = {k: v for k, v in settings.items()
                    if k not in {"istek/servis/faz", "sirali bekleme", "eszamanli", "sayfa boyutu"}}
        settings.update({"mod": "sayfa boyutu", "sayfa boyutlari": ",".join(map(str, sizes)),
                         "boyut/servis basina ID": args.ids_per_size,
                         "istekler arasi bekleme": f"{args.page_gap} sn", "paralellik": "yok (tek istek)"})
        rows_guess = 744
        planned = 2 + len(DATASETS) * args.ids_per_size * sum(-(-rows_guess // s) for s in sizes)
    print("\n".join(f"{k}: {v}" for k, v in settings.items()))
    print(f"Planlanan istek: yaklasik {planned} (EPYS'e).")
    if not args.execute:
        print("Onizleme: istek atilmadi. Calistirmak icin --execute ekleyin.")
        return 0

    from lum_app.api.auth import Credentials, TgtProvider
    username = os.environ.get(config.auth.username_env) or input("EPYS kullanici adi: ")
    password = getpass.getpass("EPYS parola (gizli): ")
    provider = TgtProvider(config.auth, config.http, Credentials(username, password))
    provider.get()                                   # TGT outside every timing
    if sizes:
        result = run_page_sizes(targets, ids, provider.get, sizes=sizes,
                                ids_per_size=args.ids_per_size, gap=args.page_gap,
                                timeout=args.timeout, verify=config.http.verify_value, seed=args.seed)
        lines = page_report_lines(result, settings, totals)
        print("\n" + "\n".join(lines))
        if args.save:
            out = Path("lum_health_reports")
            out.mkdir(exist_ok=True)
            target = out / f"epys_page_size_{datetime.now():%Y%m%d_%H%M%S}.txt"
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"\nYerel ozet: {target}")
        return 0
    result = run_probe(targets, ids, provider.get, per_dataset=args.per_dataset, gap=args.gap,
                       workers=args.workers, jitter=(args.jitter_min, args.jitter_max),
                       timeout=args.timeout, verify=config.http.verify_value,
                       phases=args.phases, seed=args.seed)
    lines = report_lines(result, settings)
    print("\n" + "\n".join(lines))
    if args.save:
        out = Path("lum_health_reports")
        out.mkdir(exist_ok=True)
        target = out / f"epys_latency_{datetime.now():%Y%m%d_%H%M%S}.txt"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nYerel ozet: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
