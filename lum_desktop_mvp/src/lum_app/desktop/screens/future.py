from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class FuturePage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        title = QLabel("5. Gelecek Modül")
        title.setObjectName("pageTitle")
        text = QLabel(
            "Bu ekran kasıtlı olarak boş bırakıldı. Yeni modül, mevcut ETL/katalog/sorgu "
            "katmanlarına dokunmadan ayrı bir ekran sınıfı olarak eklenebilir."
        )
        text.setWordWrap(True)
        text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(text)
        layout.addStretch(1)
