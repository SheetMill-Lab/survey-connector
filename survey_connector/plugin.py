import os

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QAction

NAME = 'Survey Connector'
WEBSITE = 'https://sheetmill-lab.com'


class SurveyConnector:
    def __init__(self, iface):
        self.iface, self.actions, self.dialog = iface, [], None

    def initGui(self):
        icon = QIcon(os.path.join(os.path.dirname(__file__), 'icon.svg'))
        main = QAction(icon, 'Convert NaviModel Project...', self.iface.mainWindow())
        main.triggered.connect(self.open)
        settings = QAction('Settings...', self.iface.mainWindow())
        settings.triggered.connect(self.settings)
        website = QAction('SheetMill Lab Website', self.iface.mainWindow())
        website.triggered.connect(lambda *_: QDesktopServices.openUrl(QUrl(WEBSITE)))
        self.actions = [main, settings, website]
        for a in self.actions:
            self.iface.addPluginToMenu(NAME, a)
        self.iface.addToolBarIcon(main)

    def unload(self):
        for a in self.actions:
            self.iface.removePluginMenu(NAME, a)
            self.iface.removeToolBarIcon(a)
        self.actions = []
        if self.dialog is not None:
            self.dialog.stop()
            self.dialog.deleteLater()
            self.dialog = None

    def open(self):
        if self.dialog is None:
            from .dialog import ConvertDialog
            self.dialog = ConvertDialog(self.iface, self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def settings(self):
        from .settings import SettingsDialog
        SettingsDialog(self.iface.mainWindow()).exec()
