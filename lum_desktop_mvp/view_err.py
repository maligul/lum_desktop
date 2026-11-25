from pathlib import Path
import pandas as pd

COMMON_ROOT_DIR = Path(r"\\epias.intra\exist\Piyasa_Operasyonlari_Direktorlugu\4-Uzlastirma_Teminat_Md\3-Lisansiz_Ureticiler_Yn\LUM_DB")
PERIOD = "2026-08"
RUN_ID = "r-20260924T150650-f72b9bf2"  # ekrandaki run_id

error_dir = (
    COMMON_ROOT_DIR
    / "data"
    / "approved_meter_hourly"
    / f"period={PERIOD}"
    / f"run_id={RUN_ID}"
    / "errors"
)

error_files = list(error_dir.glob("batch=*/part-*.parquet"))

if error_files:
    df_errors = pd.concat(
        [pd.read_parquet(file) for file in error_files],
        ignore_index=True,
    )

    df_errors[['_lum_source_id', 'request_name', 'error', 'traceback']].to_excel("hatalar.xlsx")
else:
    print("Hata dosyası bulunamadı.")