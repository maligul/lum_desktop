"""Proposed dictionary entries per table (v0.1.46).

Source: docs/lum-veri-bilgisi.md (user explanations 16–17.12 + schema dump).
Shown as "öneri" in the Veri Modeli grid; nothing is saved until the user
accepts. Units: screen 1/4 (LÜM) kWh, screen 2/5/6 (approved meter) MWh.
Each table binds a (common field, part) to at most one column.
"""
from __future__ import annotations

import copy
from typing import Any


def P(display_name: str, role: str, semantic: str = '', aggregation: str = '', unit: str = '',
      bindings: tuple = (), label_for: str = '', description: str = '') -> dict[str, Any]:
    return {'display_name': display_name, 'role': role, 'semantic_type': semantic,
            'default_aggregation': aggregation, 'unit': unit,
            'bindings': [dict(b) for b in bindings], 'label_for': label_for,
            'description': description}


def B(field: str, part: int = 0, rule: str = '') -> dict[str, Any]:
    return {'field': field, 'part': part, 'rule': rule}


def DIM(name: str, *, semantic: str = 'text', aggregation: str = 'none', bindings: tuple = (),
        label_for: str = '', description: str = '') -> dict[str, Any]:
    return P(name, 'dimension', semantic, aggregation, bindings=bindings, label_for=label_for,
             description=description)


def MEASURE(name: str, unit: str = '', *, semantic: str = 'measure', aggregation: str = 'sum',
            description: str = '') -> dict[str, Any]:
    return P(name, 'measure', semantic, aggregation, unit, description=description)


def TECH(name: str) -> dict[str, Any]:
    return P(name, 'technical', 'text', 'none')


TECHNICAL = {
    '_lum_source_id': TECH('Kaynak ID (teknik)'),
    '_lum_run_id': TECH('Çekim ID (teknik)'),
    '_lum_extracted_at': TECH('Çekim zamanı (teknik)'),
    '_lum_dataset': TECH('Veri türü (teknik)'),
    '_lum_request_period': TECH('İstek dönemi (teknik)'),
    '_lum_request_version': TECH('İstek versiyonu (teknik)'),
    '_lum_request_meter_id': TECH('İstek sayaç ID (teknik)'),
    '_lum_request_meter_reading_company_id': TECH('İstek kurum ID (teknik)'),
    '_lum_source_approved_run_id': TECH('Kaynak onaylı çekim (teknik)'),
    '_lum_facility_group_detail_id': TECH('Tesis grup detay ID (teknik)'),
    '_lum_period': P('Dönem', 'time', 'period', 'none', bindings=(B('period_month'),)),
}

VERSION = P('Versiyon', 'time', 'period', 'none', description='Düzeltme dönemi; sayaç okuyanlar 1 yıla kadar '
                                      'geriye dönük düzeltebilir. Çekim son versiyonu alır.')

LUM_COMMON = {
    **TECHNICAL,
    'period': P('Dönem (tarih)', 'time', 'period', 'none'),
    'version': VERSION,
    'meterReadingCompanyId': DIM('Sayaç Okuyan Kurum ID', aggregation='distinct_count',
                                 bindings=(B('reading_company'),)),
    'meterReadingCompany': DIM('Sayaç Okuyan Kurum', label_for='reading_company'),
    'taxNo': DIM('VKN', aggregation='distinct_count',
                 bindings=(B('vkn'), B('facility_group', 0)),
                 description='Metin kalmalı; baştaki sıfırlar anlamlı.'),
    'groupNo': DIM('Grup No', bindings=(B('facility_group', 1),),
                   description='Tek başına kimlik değil; VKN ile birlikte tesis grubu.'),
    'meterId': DIM('Sayaç ID', semantic='meter_id', aggregation='distinct_count',
                   bindings=(B('meter_id'),), description='ETSO kodu ile aynı.'),
}

RETAIL = {
    'organizationId': DIM('Perakende Şirket ID', aggregation='distinct_count',
                          bindings=(B('retail_company'),)),
    'organizationName': DIM('Perakende Şirket', label_for='retail_company'),
    'tariffType': DIM('Tarife Tipi'),
    'skttStatus': DIM('SKTT Durumu', description='Son kaynak tedarik tarifesi durumu.'),
    'mainFacilityEic': DIM('Ana Sayaç ID (OSB)', description='OSB ana sayacı; az sayaçta dolu.'),
    'facilityContractPower': MEASURE('Sözleşme Gücü', semantic='power',
                                     description='Tesisler arası toplanır, dönemler arası toplanmaz.'),
}

PRODUCTION_FACILITY = {
    'sourceType': DIM('Kaynak Türü', bindings=(B('source_type'),)),
    'productionFacilityType': DIM('Üretim Tesis Tipi', bindings=(B('facility_type'),),
                                  description='Yönetmelik 5/1 bendi (5.1.h, 5.1.d …).'),
    'is51C': DIM('5.1.c Kapsamında'),
    'is51D': DIM('5.1.d Kapsamında'),
    'installedPower': MEASURE('Kurulu Güç', semantic='power',
                              description='Tesisler arası toplanır, dönemler arası toplanmaz.'),
    'uniqueId': DIM('EIC / Tesisat No', aggregation='distinct_count',
                    bindings=(B('eic', 0, 'eic'),),
                    description='40 ile başlıyorsa EIC; değilse kurumun verdiği tesisat no '
                                '(o zaman Sayaç ID ve EIC boş gelir).'),
}

ERRORS = {
    **TECHNICAL,
    'request_name': DIM('İstek'),
    'error': P('Hata', 'text', 'text', 'none'),
    'error_kind': DIM('Hata Türü', description='veri_yok = EPYS bu ID için veri yok dedi; hata = gerçek hata.'),
    'traceback': TECH('Hata ayrıntısı (teknik)'),
    'facilityGroupDetailId': DIM('Tesis Grup Detay ID', semantic='number'),
}

MONTHLY_PRODUCTION = {
    **LUM_COMMON, **PRODUCTION_FACILITY,
    'id': DIM('Detay ID', semantic='number', bindings=(B('detail_id'),),
              description='Saatlik isteğin anahtarı.'),
    'supply': MEASURE('Üretim', 'kWh'),
    'withdrawal': MEASURE('Tüketim (üretim tesisi)', 'kWh'),
}

MONTHLY_CONSUMPTION = {
    **LUM_COMMON, **RETAIL,
    'id': DIM('Detay ID', semantic='number', bindings=(B('detail_id'),),
              description='Saatlik isteğin anahtarı.'),
    'eic': DIM('EIC', aggregation='distinct_count', bindings=(B('eic'),)),
    'withdrawal': MEASURE('Tüketim', 'kWh'),
    'availableCapacity': MEASURE('Mevcut Limit', 'kWh',
                                 description='Stok: dönemler arası toplanmaz (yıllıkta son dönem).'),
    'additionalLimit': MEASURE('Limit Değişimi', 'kWh', description='+/− düzeltme (akış).'),
    'newLimit': MEASURE('Yeni Limit', 'kWh',
                        description='Stok; bedelli üretim hesabı bu limite göre.'),
    'description': P('Açıklama', 'text', 'text', 'none'),
}

IRREGULARITY = {
    **{k: v for k, v in LUM_COMMON.items() if k != 'meterId'},
    'irregularityType': DIM('Usulsüzlük Tipi', description='Yönetmelik madde 28/7–8.'),
    'meterEic': DIM('EIC', aggregation='distinct_count',
                    bindings=(B('eic'), B('meter_id', 0, 'eic_to_meter_id'))),
    'unauthorizedDetectionContractedPower': MEASURE('Kaçak Tespit Anı Sözleşme Gücü',
                                                    semantic='power'),
}

TAX_GROUPS = {
    **{k: v for k, v in LUM_COMMON.items() if k != 'meterId'},
    'facilityGroupDetailId': DIM('Tesis Grup Detay ID', semantic='number'),
    'groupStatus': DIM('Grup Durumu'),
    'isLastVersion': DIM('Son Versiyon'),
}

HOURLY_COMMON = {
    'effectiveDate': P('Saat', 'time', 'datetime', 'none', bindings=(B('hour'),)),
    '_lum_parent_detail_id': DIM('Detay ID', semantic='number', bindings=(B('detail_id'),)),
}

HOURLY_CONSUMPTION = {
    **{k: v for k, v in LUM_COMMON.items() if k != 'meterId'}, **RETAIL, **HOURLY_COMMON,
    'eic': DIM('EIC', aggregation='distinct_count',
               bindings=(B('eic'), B('meter_id', 0, 'eic_to_meter_id'))),
    'withdrawal': MEASURE('Saatlik Tüketim', 'kWh'),
}

HOURLY_PRODUCTION = {
    **LUM_COMMON, **PRODUCTION_FACILITY, **HOURLY_COMMON,
    'supply': MEASURE('Saatlik Üretim', 'kWh'),
    'withdrawal': MEASURE('Saatlik Tüketim (üretim tesisi)', 'kWh'),
}

APPROVED_DUPLICATE = 'EPYS alanının Türkçe kopyası (gizli).'

APPROVED_METER = {
    **TECHNICAL,
    'organization.key': DIM('Perakende Şirket ID', aggregation='distinct_count',
                            bindings=(B('retail_company'),)),
    'organization.value': DIM('Perakende Şirket', label_for='retail_company'),
    'meterReadingCompany.key': DIM('Sayaç Okuyan Kurum ID', aggregation='distinct_count',
                                   bindings=(B('reading_company'),)),
    'meterReadingCompany.value': DIM('Sayaç Okuyan Kurum', label_for='reading_company'),
    'readingType.key': DIM('Okuma Tipi ID'),
    'readingType.value': DIM('Okuma Tipi', description='Üç zamanlı / saatlik.'),
    'usageType.key': DIM('Kullanım Tipi ID'),
    'usageType.value': DIM('Kullanım Tipi'),
    'city.key': DIM('Şehir ID'),
    'city.value': DIM('Şehir'),
    'profileSubscription.key': DIM('Profil Abone Grubu ID'),
    'profileSubscription.value': DIM('Profil Abone Grubu'),
    'region': DIM('Bölge'),
    'meterName': DIM('Sayaç Adı', label_for='meter_id'),
    'meterId': DIM('Sayaç ID', semantic='meter_id', aggregation='distinct_count',
                   bindings=(B('meter_id'),)),
    'meterEic': DIM('EIC', aggregation='distinct_count', bindings=(B('eic'),)),
    'effectiveDate': P('Dönem (tarih)', 'time', 'period', 'none',
                       description='Ayın başı; saat değil.'),
    'effectiveDateStart': P('Geçerlilik Başlangıcı', 'time', 'datetime', 'none',
                            description='Perakende ay içinde değişirse sayaç iki satır olur.'),
    'effectiveDateEnd': P('Geçerlilik Bitişi', 'time', 'datetime', 'none'),
    'version': VERSION,
    'supply': MEASURE('Veriş (kayıpsız)', 'MWh'),
    'withdrawal': MEASURE('Çekiş (kayıpsız)', 'MWh'),
    'lossesSupply': MEASURE('Kayıplı Veriş (LÜM üretim)', 'MWh',
                            description='Ekran 1 Üretim (kWh) karşılığı; 1 MWh = 1000 kWh.'),
    'lossesWithdrawal': MEASURE('Kayıplı Çekiş (LÜM tüketim)', 'MWh',
                                description='Ekran 1 Tüketim (kWh) karşılığı; 1 MWh = 1000 kWh.'),
    **{f'organizationConfiguration.{name}.{part}': P(
        f'Kurum Yapılandırması {name} {part}', 'text', 'text', 'none',
        description='Anlamı netleşecek.')
       for name in ('supply', 'withdrawal', 'supplyDeduction', 'withdrawalDeduction',
                    'licenceOwner') for part in ('key', 'value')},
    'org_id': TECH('Kurum ID (kopya)'),
    'org_name': TECH('Kurum adı (kopya)'),
    'SAYAC OKUYAN KURUM ID': TECH('Sayaç okuyan kurum ID (kopya)'),
    'SAYAC OKUYAN KURUM AD': TECH('Sayaç okuyan kurum adı (kopya)'),
    'Okuma Tipi': TECH('Okuma tipi (kopya)'),
    'Sayac Kullanım Tipi Key': TECH('Sayaç kullanım tipi ID (kopya)'),
    'Sayac Kullanım Tipi': TECH('Sayaç kullanım tipi (kopya)'),
}
for _name in ('org_id', 'org_name', 'SAYAC OKUYAN KURUM ID', 'SAYAC OKUYAN KURUM AD',
              'Okuma Tipi', 'Sayac Kullanım Tipi Key', 'Sayac Kullanım Tipi'):
    APPROVED_METER[_name]['description'] = APPROVED_DUPLICATE

APPROVED_NORMALIZED = {
    **APPROVED_METER,
    'kontrol_durumu': DIM('Kontrol Durumu', description='Normalizasyon kontrol sonucu.'),
    'normalize_kaynak': DIM('Normalize Kaynağı'),
    **{name: TECH(f'{name} (normalizasyon)') for name in (
        'original_row_count', 'full_row_count', 'supply_partial_sum', 'withdrawal_partial_sum',
        'lossesSupply_partial_sum', 'lossesWithdrawal_partial_sum', 'supply_full_value',
        'supply_diff', 'withdrawal_full_value', 'withdrawal_diff', 'lossesSupply_full_value',
        'lossesSupply_diff', 'lossesWithdrawal_full_value', 'lossesWithdrawal_diff')},
}

INPUT_REJECTS = {
    **TECHNICAL,
    'meterReadingCompanyId': DIM('Sayaç Okuyan Kurum ID', aggregation='distinct_count',
                                 bindings=(B('reading_company'),)),
    'uniqueId/eic': DIM('EIC / Tesisat No', aggregation='distinct_count',
                        bindings=(B('eic', 0, 'eic'),)),
    'reason': DIM('Red Nedeni'),
}

METER_HOURLY = {
    **TECHNICAL,
    'effectiveDate': P('Saat', 'time', 'datetime', 'none', bindings=(B('hour'),)),
    'version': VERSION,
    'meterId': DIM('Sayaç ID', semantic='meter_id', aggregation='distinct_count',
                   bindings=(B('meter_id'),)),
    'meterEic': DIM('EIC', aggregation='distinct_count', bindings=(B('eic'),)),
    'name': DIM('Sayaç Adı', label_for='meter_id'),
    'supply': MEASURE('Saatlik Veriş (kayıpsız)', 'MWh'),
    'withdrawal': MEASURE('Saatlik Çekiş (kayıpsız)', 'MWh'),
    'lossesSupply': MEASURE('Saatlik Kayıplı Veriş', 'MWh'),
    'lossesWithdrawal': MEASURE('Saatlik Kayıplı Çekiş', 'MWh'),
    '_lum_parent_detail_id': TECH('Üst kayıt ID (teknik)'),
}

PHASE_HOURLY = {
    **{k: v for k, v in METER_HOURLY.items() if not k.startswith(('supply', 'withdrawal', 'losses'))},
    'effectiveDate': P('Dönem (tarih)', 'time', 'period', 'none'),
    'effectiveDateStart': P('Geçerlilik Başlangıcı', 'time', 'datetime', 'none'),
    'effectiveDateEnd': P('Geçerlilik Bitişi', 'time', 'datetime', 'none'),
    'profileGroupMeterId': DIM('Profil Grup Sayaç ID'),
    'profileSubscription.key': DIM('Profil Abone Grubu ID'),
    'profileSubscription.value': DIM('Profil Abone Grubu'),
    'usageType.key': DIM('Kullanım Tipi ID'),
    'usageType.value': DIM('Kullanım Tipi'),
    'dayTime': MEASURE('Gündüz', 'MWh'),
    'peakTime': MEASURE('Puant', 'MWh'),
    'nightTime': MEASURE('Gece', 'MWh'),
    'lossesDayTime': MEASURE('Kayıplı Gündüz', 'MWh'),
    'lossesPeakTime': MEASURE('Kayıplı Puant', 'MWh'),
    'lossesNightTime': MEASURE('Kayıplı Gece', 'MWh'),
}

PROPOSALS: dict[str, dict[str, dict[str, dict[str, Any]]]] = {
    'monthly_summary': {
        'production': MONTHLY_PRODUCTION, 'consumption': MONTHLY_CONSUMPTION,
        'irregularity': IRREGULARITY, 'tax_groups': TAX_GROUPS, 'errors': ERRORS,
    },
    'hourly_detail': {
        'production': HOURLY_PRODUCTION, 'consumption': HOURLY_CONSUMPTION, 'errors': ERRORS,
    },
    'approved_meter': {
        'approved_meter': APPROVED_METER, 'approved_meter_normalized': APPROVED_NORMALIZED,
        'input_rejects': INPUT_REJECTS, 'errors': ERRORS,
    },
    'approved_meter_hourly': {'meter_hourly': METER_HOURLY, 'errors': ERRORS},
    'approved_meter_hourly_other': {'meter_hourly': METER_HOURLY, 'errors': ERRORS},
    'approved_meter_phase_hourly': {'meter_hourly': PHASE_HOURLY, 'errors': ERRORS},
}


def proposal_for(group: str, dataset: str, column: str) -> dict[str, Any] | None:
    found = PROPOSALS.get(group, {}).get(dataset, {}).get(column)
    return copy.deepcopy(found) if found is not None else None
