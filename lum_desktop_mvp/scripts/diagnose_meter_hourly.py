"""Read-only live diagnostic: at most three POST queries, no ETL/storage writes."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from lum_app.api.auth import Credentials, TgtProvider
from lum_app.api.client import ApiClient
from lum_app.config import load_config
from lum_app.etl.approved_meter_hourly import (
    ApprovedMeterHourlyPipeline,
    ApprovedMeterPhaseHourlyPipeline,
)
from lum_app.paths import RootLayout


def preview(value, secrets=()):
    sensitive = {'tgt', 'password', 'username', 'authorization', 'cookie',
                 'set-cookie', 'token', 'clientip', 'hostname'}
    if isinstance(value, dict):
        return {k: '[MASKED]' if k.lower() in sensitive else preview(v, secrets)
                for k, v in value.items()}
    if isinstance(value, list):
        return {'list_count': len(value), 'first_item': preview(value[0], secrets) if value else None}
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, '[MASKED]')
        value = re.sub(r'https?://[^\s"<>]+', '[URL]', value)
        return value[:2000]
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', required=True)
    parser.add_argument('--limit', type=int, choices=[1, 2, 3], default=3)
    parser.add_argument('--page-size', type=int, choices=[15, 800], default=800)
    parser.add_argument('--transport', choices=['json-body', 'query-json-page'], default='json-body')
    parser.add_argument('--route', choices=['other', 'phase'], default='other')
    args = parser.parse_args()
    config = load_config(args.config)
    pipeline_type = (ApprovedMeterPhaseHourlyPipeline if args.route == 'phase'
                     else ApprovedMeterHourlyPipeline)
    config.require_urls(pipeline_type.SERVICE_URL_FIELD)
    config.http.max_attempts = 1
    pipeline = pipeline_type(config, RootLayout(config.common_root), None)
    sources = pipeline._source_ids(args.period, 'meter_hourly')
    # Prefer different versions in the small sample.
    picked, seen = [], set()
    for source in sources:
        p, v, _ = json.loads(source)
        if (p, v) not in seen:
            picked.append(source)
            seen.add((p, v))
        if len(picked) == args.limit:
            break
    for source in sources:
        if len(picked) >= args.limit:
            break
        if source not in picked:
            picked.append(source)
    print('Kaynak run_id:', pipeline.source_run_id)
    print('Benzersiz dönem/versiyon/sayaç:', len(sources))
    print('Yön:', args.route, '| Gönderim:', args.transport,
          '| En çok', args.limit, 'POST; sayfalama/retry yok.')
    if not picked:
        return
    username = os.environ.get(config.auth.username_env) or input('Kullanıcı adı: ')
    password = getpass.getpass('Parola (ekranda görünmez): ')
    provider = TgtProvider(config.auth, config.http, Credentials(username, password))
    token = provider.get()
    secrets = (username, password, token)
    client = ApiClient(config.http, provider)
    session = client._session()
    try:
        for number, source in enumerate(picked, 1):
            payload = pipeline.request_payload(source)
            payload['page']['size'] = args.page_size
            print(f'\nTEST {number} | Kaynak üçlü:', source)
            print('Payload:', json.dumps(payload, ensure_ascii=False))
            kwargs = {'json': payload}
            if args.transport == 'query-json-page':
                kwargs = {'params': {**payload, 'page': json.dumps(payload['page'], separators=(',', ':'))}}
            started = perf_counter()
            try:
                response = session.post(
                    getattr(config.services, pipeline_type.SERVICE_URL_FIELD),
                    headers={'TGT': token, 'Accept': 'application/json', 'Content-Type': 'application/json'},
                    timeout=(config.http.connect_timeout_seconds, config.http.read_timeout_seconds),
                    verify=config.http.verify_value, allow_redirects=False, **kwargs,
                )
                print('HTTP:', response.status_code, '| saniye:', round(perf_counter()-started, 2))
                print('Content-Type:', response.headers.get('Content-Type'))
                try:
                    body = response.json()
                except ValueError:
                    print('JSON olmayan yanıt:', preview(response.text, secrets))
                    continue
                print('Yanıt özeti (listelerde yalnız ilk kayıt):')
                print(json.dumps(preview(body, secrets), ensure_ascii=False, indent=2, default=str)[:12000])
                try:
                    client._validate_service_status(body)
                    content = client._content(body)
                    if isinstance(content, dict) and 'items' not in content:
                        print('TEŞHİS: body.content.items yok; mevcut uygulama şemasıyla uyumsuz.')
                    else:
                        items = content.get('items') if isinstance(content, dict) else content
                        print('Beklenen yoldaki kayıt sayısı:', len(items) if isinstance(items, list) else 'liste değil')
                except Exception as exc:
                    print('Servis/şema hatası:', preview(str(exc), secrets))
            except Exception as exc:
                print('İstek hatası:', preview(str(exc), secrets))
    finally:
        session.close()


if __name__ == '__main__':
    main()
