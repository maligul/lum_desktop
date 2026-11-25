from lum_app.desktop.screens.hourly_detail import HourlyDetailPage


class ApprovedMeterHourlyPage(HourlyDetailPage):
    GROUP = "approved_meter_hourly_other"
    TITLE = "5- Onaylı Sayaç Verileri- Saatlik"


class ApprovedMeterPhaseHourlyPage(HourlyDetailPage):
    GROUP = "approved_meter_phase_hourly"
    TITLE = "6- Tek/Üç Zamanlı Sayaç Detay"
