"""Dialog 2a: Modus Nebeneinander - Grid mit frei waehlbarer Zeilen-/Spaltenzahl."""

import os

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QSpinBox,
    QComboBox, QCheckBox, QDoubleSpinBox, QGroupBox, QDialogButtonBox,
    QPushButton, QMessageBox,
)
from qgis.PyQt.QtCore import QSettings

LEER = "Leer"
MASSTAEBE = [f"1:{n}" for n in (10, 15, 20, 25, 30, 40, 50, 60)]


class DialogNebeneinander(QDialog):

    def __init__(self, dateien, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ProfilTafellayout - Nebeneinander (Grid)")
        self.resize(720, 520)
        self.dateien = dateien
        self.namen = [os.path.splitext(os.path.basename(p))[0] for p in dateien]
        self._zellen = []

        layout = QVBoxLayout(self)

        dim_box = QGroupBox("Grid")
        dim_layout = QHBoxLayout(dim_box)
        dim_layout.addWidget(QLabel("Zeilen:"))
        self.zeilen_spin = QSpinBox()
        self.zeilen_spin.setRange(1, 10)
        self.zeilen_spin.setValue(1)
        self.zeilen_spin.valueChanged.connect(self._grid_neu_aufbauen)
        dim_layout.addWidget(self.zeilen_spin)
        dim_layout.addWidget(QLabel("Spalten:"))
        self.spalten_spin = QSpinBox()
        self.spalten_spin.setRange(1, 10)
        self.spalten_spin.setValue(min(4, len(dateien)))
        self.spalten_spin.valueChanged.connect(self._grid_neu_aufbauen)
        dim_layout.addWidget(self.spalten_spin)
        self.fuellung_button = QPushButton("Zeilenweise fuellen (links -> rechts)")
        self.fuellung_button.clicked.connect(self._fuellen)
        dim_layout.addWidget(self.fuellung_button)
        dim_layout.addStretch(1)
        layout.addWidget(dim_box)

        self.grid_widget = QGroupBox("Zellen-Zuordnung (jede Zelle = ein Profil oder Leer)")
        self.grid_layout = QGridLayout(self.grid_widget)
        layout.addWidget(self.grid_widget)

        versatz_box = QGroupBox("Versatz zwischen Profilen")
        versatz_layout = QHBoxLayout(versatz_box)
        self.auto_versatz = QCheckBox("Automatisch (10 % der mittleren Profilbreite, mind. 0,5 m)")
        self.auto_versatz.setChecked(True)
        self.auto_versatz.toggled.connect(self._versatz_manuell_umschalten)
        versatz_layout.addWidget(self.auto_versatz)
        versatz_layout.addWidget(QLabel("manuell [m]:"))
        self.versatz_spin = QDoubleSpinBox()
        self.versatz_spin.setRange(0.0, 1000.0)
        self.versatz_spin.setDecimals(2)
        self.versatz_spin.setSingleStep(0.5)
        self.versatz_spin.setValue(1.0)
        self.versatz_spin.setEnabled(False)
        versatz_layout.addWidget(self.versatz_spin)
        layout.addWidget(versatz_box)

        massstab_layout = QHBoxLayout()
        massstab_layout.addWidget(QLabel("Massstab-Info Tafel:"))
        self.massstab_combo = QComboBox()
        self.massstab_combo.addItems(MASSTAEBE)
        settings = QSettings("Itsaoipk", "ProfilTafellayout")
        gespeicherter = settings.value("massstab", "1:20")
        idx = self.massstab_combo.findText(gespeicherter)
        self.massstab_combo.setCurrentIndex(idx if idx >= 0 else 2)
        massstab_layout.addWidget(self.massstab_combo)
        massstab_layout.addStretch(1)
        layout.addLayout(massstab_layout)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.button_box.accepted.connect(self._pruefen_und_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self._grid_neu_aufbauen()

    def _versatz_manuell_umschalten(self, checked):
        self.versatz_spin.setEnabled(not checked)

    def _grid_neu_aufbauen(self):
        for i in reversed(range(self.grid_layout.count())):
            item = self.grid_layout.itemAt(i)
            if item.widget():
                item.widget().setParent(None)
        self._zellen = []
        reihen = self.zeilen_spin.value()
        spalten = self.spalten_spin.value()
        for r in range(reihen):
            for c in range(spalten):
                combo = QComboBox()
                combo.addItem(LEER)
                combo.addItems(self.namen)
                self.grid_layout.addWidget(QLabel(f"Z{r + 1}S{c + 1}"), r, 2 * c)
                self.grid_layout.addWidget(combo, r, 2 * c + 1)
                self._zellen.append(combo)
        self._fuellen()

    def _fuellen(self):
        for i, combo in enumerate(self._zellen):
            if i < len(self.namen):
                combo.setCurrentIndex(1 + i)
            else:
                combo.setCurrentIndex(0)

    def _pruefen_und_accept(self):
        if len(self.dateien) < 1:
            QMessageBox.warning(self, "ProfilTafellayout", "Keine Profile gewaehlt.")
            return
        self.accept()

    def ergebnis(self):
        settings = QSettings("Itsaoipk", "ProfilTafellayout")
        settings.setValue("massstab", self.massstab_combo.currentText())
        reihen = self.zeilen_spin.value()
        spalten = self.spalten_spin.value()
        zellen = []
        for combo in self._zellen:
            text = combo.currentText()
            if text == LEER:
                zellen.append(None)
            else:
                zellen.append(self.namen.index(text))
        versatz = None if self.auto_versatz.isChecked() else self.versatz_spin.value()
        return {
            "reihen": reihen,
            "spalten": spalten,
            "zellen": zellen,
            "versatz": versatz,
            "massstab": self.massstab_combo.currentText(),
        }
