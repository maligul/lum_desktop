"""A compact, accessible Qt section with a real collapsing content area."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QSizePolicy, QToolButton, QVBoxLayout, QWidget


class CollapsibleSection(QFrame):
    def __init__(self, heading: str, *, expanded: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName('managementSection')
        self.toggle_button = QToolButton(self)
        self.toggle_button.setText(heading)
        self.toggle_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle_button.setCheckable(True)
        self.toggle_button.setChecked(expanded)
        self.toggle_button.setAutoRaise(True)
        self.toggle_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.content_widget = QWidget(self)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(12, 6, 12, 12)
        self.content_layout.setSpacing(8)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.addWidget(self.toggle_button)
        box.addWidget(self.content_widget)
        self.toggle_button.toggled.connect(self.set_expanded)
        self.set_expanded(expanded)
        self.setStyleSheet('''
            QFrame#managementSection {
                border: 1px solid #d8e2ed; border-radius: 8px; background: #fff;
            }
            QToolButton {
                border: none; font-size: 15px; font-weight: 700;
                color: #1a496b; padding: 7px; text-align: left;
            }
        ''')

    def is_expanded(self) -> bool:
        return self.toggle_button.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        self.toggle_button.setChecked(bool(expanded))
        self.toggle_button.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.content_widget.setVisible(bool(expanded))
