from qgis.core import QgsSettings
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel,
                                 QVBoxLayout)

from .core.convert import Options

KEY = 'survey_connector/'


def load():
    s = QgsSettings()
    return Options(s.value(KEY + 'depths_negative', True, type=bool), s.value(KEY + 'utc_offset', 0.0, type=float),
                   s.value(KEY + 'keep_settings', False, type=bool))


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Survey Connector Settings')
        o = load()
        self.depths = QComboBox()
        self.depths.addItem('Negative (usual in GIS)', True)
        self.depths.addItem('Positive down (as in NaviModel)', False)
        self.depths.setCurrentIndex(0 if o.depths_negative else 1)
        self.offset = QDoubleSpinBox()
        self.offset.setRange(-12, 14)
        self.offset.setSingleStep(0.5)
        self.offset.setSuffix(' h')
        self.offset.setValue(o.utc_offset)
        self.offset.setToolTip('0 if the survey was logged in UTC, 1 for Central European Time. Times are stored in UTC.')
        self.keep = QCheckBox('Store the project settings (may name client and vessel)')
        self.keep.setChecked(o.keep_settings)
        form = QFormLayout()
        form.addRow('Depths', self.depths)
        form.addRow('Survey times ahead of UTC by', self.offset)
        form.addRow(self.keep)
        note = QLabel('Used for all files at the next conversion.')
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        all_ = QVBoxLayout(self)
        all_.addLayout(form)
        all_.addWidget(note)
        all_.addWidget(box)

    def accept(self):
        s = QgsSettings()
        s.setValue(KEY + 'depths_negative', self.depths.currentData())
        s.setValue(KEY + 'utc_offset', self.offset.value())
        s.setValue(KEY + 'keep_settings', self.keep.isChecked())
        super().accept()
