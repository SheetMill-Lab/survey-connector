import os
from pathlib import Path

from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsProviderRegistry, QgsSettings, QgsTask
from qgis.gui import QgsFileWidget, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressBar,
                                 QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import layers, settings
from .core import convert
from .core.common import Cancelled, ReadError
from .core.project import KIND_NAMES, scan

KEY = settings.KEY


class ConvertTask(QgsTask):
    now = pyqtSignal(str)

    def __init__(self, *what):
        super().__init__('Survey Connector', QgsTask.CanCancel)
        self.what, self.result, self.error = what, None, None

    def _progress(self, percent, text):
        self.setProgress(percent)
        self.now.emit(text)

    def run(self):
        try:
            self.result = convert.run(*self.what, progress=self._progress, cancelled=self.isCanceled)
            return True
        except Cancelled:
            return False
        except ReadError as ex:
            self.error = str(ex)
        except Exception as ex:         # shown to the user instead of being lost in the other thread
            self.error = '%s: %s' % (type(ex).__name__, ex)
        return False


class ConvertDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface, self.project, self.task = iface, None, None
        self.setWindowTitle('Survey Connector')
        self.resize(720, 560)
        self.nmp = QgsFileWidget()
        self.nmp.setFilter('NaviModel project (*.nmp)')
        self.nmp.setDialogTitle('Choose a NaviModel Project')
        self.nmp.fileChanged.connect(self.read)
        self.crs = QgsProjectionSelectionWidget()
        self.out = QgsFileWidget()
        self.out.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.out.setDialogTitle('Choose the Folder for the Results')
        self.out.setFilePath(QgsSettings().value(KEY + 'folder', '', type=str))
        form = QFormLayout()
        form.addRow('Project', self.nmp)
        form.addRow('Coordinate system', self.crs)
        form.addRow('Results go to', self.out)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['File', 'In the project'])
        self.tree.setAlternatingRowColors(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.hide()
        self.what = QLabel('')
        self.bar = QProgressBar()
        self.bar.hide()
        self.set = QPushButton('Settings...')
        self.set.clicked.connect(self.settings)
        self.go = QPushButton('Convert')
        self.go.setDefault(True)
        self.go.clicked.connect(self.convert)
        self.close_ = QPushButton('Close')
        self.close_.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.set)
        row.addStretch()
        link = QLabel('Free plugin by SheetMill Lab: <a href="https://sheetmill-lab.com">sheetmill-lab.com</a>')
        link.setOpenExternalLinks(True)
        row.addWidget(link)
        row.addStretch()
        row.addWidget(self.go)
        row.addWidget(self.close_)
        box = QVBoxLayout(self)
        box.addLayout(form)
        box.addWidget(self.tree, 1)
        box.addWidget(self.log)
        box.addWidget(self.what)
        box.addWidget(self.bar)
        box.addLayout(row)
        self.show_state()

    def show_state(self):
        busy = self.task is not None
        for w in (self.nmp, self.crs, self.out, self.tree, self.set):
            w.setEnabled(not busy)
        self.go.setEnabled(not busy and self.project is not None and bool(self.project.items))
        self.close_.setText('Stop' if busy else 'Close')
        self.bar.setVisible(busy)
        if not busy:
            o = settings.load()
            self.what.setText('Depths: %s. The original project is only read.'
                              % ('negative' if o.depths_negative else 'positive down'))

    def tell(self, lines):
        self.log.setPlainText('\n'.join(lines))
        self.log.setVisible(bool(lines))

    def read(self, path):
        self.project = None
        self.tree.clear()
        self.tell([])
        if path and os.path.isfile(path):
            QgsApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.project = scan(path)
            except (ReadError, OSError) as ex:
                self.tell([str(ex)])
            finally:
                QgsApplication.restoreOverrideCursor()
        if self.project is not None:
            self.fill()
        self.show_state()

    def fill(self):
        p = self.project
        self.crs.setCrs(QgsCoordinateReferenceSystem('EPSG:%d' % p.epsg) if p.epsg else QgsCoordinateReferenceSystem())
        groups = {}
        for n, i in enumerate(p.items):
            if i.kind not in groups:
                g = groups[i.kind] = QTreeWidgetItem(self.tree, [KIND_NAMES[i.kind], ''])
                g.setFlags(g.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                g.setExpanded(True)
            t = QTreeWidgetItem(groups[i.kind], [i.label, 'used' if i.used else 'export' if i.kind == 'five_point' else 'not used'])
            t.setFlags(t.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            t.setCheckState(0, Qt.CheckState.Checked if i.ticked else Qt.CheckState.Unchecked)
            t.setData(0, Qt.ItemDataRole.UserRole, n)
            t.setToolTip(0, str(i.path))
        self.tree.setColumnWidth(0, 560)
        self.tell(p.messages)

    def chosen(self):
        out = []
        for g in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(g)
            for k in range(top.childCount()):
                if top.child(k).checkState(0) == Qt.CheckState.Checked:
                    out.append(self.project.items[top.child(k).data(0, Qt.ItemDataRole.UserRole)])
        return out

    def settings(self):
        settings.SettingsDialog(self).exec()
        self.show_state()

    def convert(self):
        items, folder = self.chosen(), self.out.filePath().strip()
        problem = None
        if not items:
            problem = 'Tick at least one file.'
        elif not folder:
            problem = 'Choose a folder for the results.'
        elif not self.crs.crs().isValid():
            problem = 'Choose the coordinate system of the project.'
        if problem:
            QMessageBox.information(self, 'Survey Connector', problem)
            return
        gpkg, tifs = convert.targets(folder, self.project, items)
        there = [p for p in [gpkg] + list(tifs.values()) if p.exists()]
        if there:
            question = QMessageBox(QMessageBox.Icon.Question, 'Survey Connector',
                                   'These results exist already:\n\n%s\n\nReplace them?' % '\n'.join(p.name for p in there), parent=self)
            replace = question.addButton('Replace', QMessageBox.ButtonRole.AcceptRole)
            question.addButton(QMessageBox.StandardButton.Cancel)
            question.exec()
            if question.clickedButton() is not replace:
                return
            in_use = [p.name for p in there if not self.free(p)]
            if in_use:
                QMessageBox.warning(self, 'Survey Connector', 'Open in QGIS or another program:\n\n%s\n\nRemove these layers first, '
                                    'or choose another folder.' % '\n'.join(in_use))
                return
        QgsSettings().setValue(KEY + 'folder', folder)
        self.tell([])
        crs = self.crs.crs()
        name = crs.authid() if crs.authid().startswith('EPSG:') else crs.toWkt()
        self.task = ConvertTask(self.project, items, folder, name, settings.load())
        self.task.now.connect(self.what.setText)
        self.task.progressChanged.connect(lambda v: self.bar.setValue(int(v)))
        self.task.taskCompleted.connect(self.finished)
        self.task.taskTerminated.connect(self.finished)
        self.bar.setValue(0)
        self.show_state()
        QgsApplication.taskManager().addTask(self.task)

    @staticmethod
    def free(path):
        """Whether the file can be replaced. A file QGIS shows is never touched, not even for a moment."""
        for layer in QgsProject.instance().mapLayers().values():
            source = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()).get('path')
            if source and os.path.normcase(os.path.abspath(source)) == os.path.normcase(os.path.abspath(path)):
                return False
        other = Path(str(path) + '.test')
        try:
            os.rename(path, other)
            os.rename(other, path)
            return True
        except OSError:
            return False

    def finished(self):
        task, self.task = self.task, None
        if task is None:
            return
        if task.result is None:
            self.tell([task.error or 'Stopped. Nothing was written.'])
        else:
            made, bad = layers.add(task.result, self.project.name)
            lines = ['Finished: %d layers in %s' % (len(made), self.out.filePath())]
            self.tell(lines + ['Could not be opened: %s' % b for b in bad] + task.result.messages)
            terrain = [m for m in made if m.type() == Qgis.LayerType.Raster]
            if self.iface is not None and made:
                canvas = self.iface.mapCanvas()
                self.iface.setActiveLayer(made[0])
                canvas.setExtent(canvas.mapSettings().layerExtentToOutputExtent((terrain or made)[0], (terrain or made)[0].extent()))
                canvas.refresh()
        self.show_state()

    def stop(self):
        if self.task is not None:
            self.task.cancel()

    def reject(self):
        if self.task is not None:       # the button says Stop
            self.stop()
        else:
            super().reject()
