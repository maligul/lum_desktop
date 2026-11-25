from lum_app.desktop.job_activity import finish_label


def test_partial_and_failed_are_not_displayed_as_success():
    assert finish_label('partial') == 'Kısmi tamamlandı (hatalar var)'
    assert finish_label('failed') == 'Başarısız'
    assert finish_label('success') == 'Tamamlandı'
    assert finish_label('stopped_partial') == 'Durduruldu (kısmi)'
    assert finish_label('stopped_empty') == 'Durduruldu (verisiz)'
