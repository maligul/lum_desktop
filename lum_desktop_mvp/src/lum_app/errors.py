class LumError(Exception):
    """Uygulamanın kullanıcıya gösterilebilen temel hata sınıfı."""


class ConfigurationError(LumError):
    """Eksik veya geçersiz yapılandırma."""


class ApiError(LumError):
    """HTTP veya servis-seviyesi hata."""


class DatasetNotFoundError(LumError):
    """İstenen döneme/veri türüne ait dosya bulunamadı."""


class DatasetLockedError(LumError):
    """Aynı veri seti üzerinde başka bir yenileme çalışıyor."""


class ExportTooLargeError(LumError):
    """Filtrelenmiş sonuç yapılandırılmış dışa aktarma sınırını aşıyor."""


class QueryCancelledError(LumError):
    """A user-cancelled (interrupted) read-only query; not a data error."""
