"""Dialog 1: Profil-Quellen und Modus waehlen.

- .qgz-Dateien (Multi-Select) ODER Ordner (rekursiv nach *.qgz durchsucht)
- Zielordner fuer die Ausgabe
- Modus-Radio: Nebeneinander / Kreuzschnitt
"""

import os

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QRadioButton, QButtonGroup,
    QLabel, QLineEdit, QPushButton, QFileDialog, QGroupBox, QDialogButtonBox,
)
from qgis.PyQt.QtCore import Qt

MODUS_NEBENEINANDER = "nebeneinander"
MODUS_KREUZSCHNITT = "kreuzschnitt"


def qgz_in_ordner_rekursiv(ordner):
    treffer = []
    for wurzel, _verzeichnisse, dateien in os.walk(ordner):
        for datei in dateien:
            if datei.lower().endswith(".qgz"):
                treffer.append(os.path.join(wurzel, datei))
    return sorted(treffer)


class DialogEingabe(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ProfilTafellayout - Profile waehlen")
        self.resize(640, 360)

        layout = QVBoxLayout(self)

        quell_box = QGroupBox("Profil-Projekte (.qgz)")
        quell_layout = QVBoxLayout(quell_box)

        datei_zeile = QHBoxLayout()
        self.datei_edit = QLineEdit()
        self.datei_edit.setPlaceholderText("Ausgewählte .qgz-Dateien ...")
        self.datei_edit.setReadOnly(True)
        self.datei_button = QPushButton("Dateien ...")
        self.datei_button.clicked.connect(self.dateien_waehlen)
        self.datei_clear_button = QPushButton("Zuruecksetzen")
        self.datei_clear_button.setToolTip("Dateiauswahl leeren")
        self.datei_clear_button.clicked.connect(self.dateien_zuruecksetzen)
        datei_zeile.addWidget(self.datei_edit)
        datei_zeile.addWidget(self.datei_button)
        datei_zeile.addWidget(self.datei_clear_button)
        quell_layout.addLayout(datei_zeile)
        quell_layout.addWidget(QLabel(
            "Mehrere .qgz auch aus VERSCHIEDENEN Verzeichnissen: wiederholt "
            "'Dateien ...' klicken - die Auswahl wird jeweils ADDiert "
            "(innerhalb eines Ordners zusaetzlich Strg/Ctrl halten)."
        ))

        ordner_zeile = QHBoxLayout()
        self.ordner_edit = QLineEdit()
        self.ordner_edit.setPlaceholderText("Oder Ordner (rekursiv) ...")
        self.ordner_edit.setReadOnly(True)
        self.ordner_button = QPushButton("Ordner ...")
        self.ordner_button.clicked.connect(self.ordner_waehlen)
        ordner_zeile.addWidget(self.ordner_edit)
        ordner_zeile.addWidget(self.ordner_button)
        quell_layout.addLayout(ordner_zeile)

        self.info_label = QLabel("Noch keine Quelle gewaehlt.")
        quell_layout.addWidget(self.info_label)
        layout.addWidget(quell_box)

        ziel_zeile = QHBoxLayout()
        ziel_zeile.addWidget(QLabel("Zielordner (Ausgabe):"))
        self.ziel_edit = QLineEdit()
        self.ziel_edit.setPlaceholderText("Ordner fuer Tafel.qgz + *_layout.* ...")
        self.ziel_button = QPushButton("...")
        self.ziel_button.clicked.connect(self.ziel_waehlen)
        ziel_zeile.addWidget(self.ziel_edit)
        ziel_zeile.addWidget(self.ziel_button)
        layout.addLayout(ziel_zeile)

        modus_box = QGroupBox("Modus")
        modus_layout = QVBoxLayout(modus_box)
        self.radio_nebeneinander = QRadioButton("Nebeneinander (Grid aus Profilen)")
        self.radio_kreuzschnitt = QRadioButton("Kreuzschnitt (genau zwei Profile, Schnittpunkt E)")
        self.radio_nebeneinander.setChecked(True)
        modus_gruppe = QButtonGroup(self)
        modus_gruppe.addButton(self.radio_nebeneinander)
        modus_gruppe.addButton(self.radio_kreuzschnitt)
        modus_layout.addWidget(self.radio_nebeneinander)
        modus_layout.addWidget(self.radio_kreuzschnitt)
        layout.addWidget(modus_box)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.button_box.accepted.connect(self.pruefen_und_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self._dateien = []

    def dateien_waehlen(self):
        pfade, _ = QFileDialog.getOpenFileNames(
            self,
            "Profil-Projekte waehlen (mehrmals aufrufbar - Auswahl wird addiert)",
            "",
            "QGIS-Projekte (*.qgz)"
        )
        if pfade:
            vorhanden = set(self._dateien)
            for p in pfade:
                if p not in vorhanden:
                    self._dateien.append(p)
            self._dateien = sorted(self._dateien)
            self.ordner_edit.clear()
            self._aktualisieren()

    def dateien_zuruecksetzen(self):
        self._dateien = []
        self._aktualisieren()

    def ordner_waehlen(self):
        ordner = QFileDialog.getExistingDirectory(
            self, "Ordner mit Profil-Projekten waehlen", ""
        )
        if ordner:
            self._dateien = qgz_in_ordner_rekursiv(ordner)
            self.datei_edit.clear()
            self.ordner_edit.setText(ordner)
            self._aktualisieren()

    def ziel_waehlen(self):
        ordner = QFileDialog.getExistingDirectory(self, "Zielordner waehlen", "")
        if ordner:
            self.ziel_edit.setText(ordner)

    def _aktualisieren(self):
        anzahl = len(self._dateien)
        if anzahl == 0:
            self.datei_edit.clear()
            self.datei_edit.setToolTip("")
            self.info_label.setText("Noch keine .qgz-Dateien gefunden.")
        else:
            namen = [os.path.basename(p) for p in self._dateien]
            self.datei_edit.setText(f"{anzahl} Datei(en): " + "; ".join(namen))
            self.datei_edit.setToolTip("\n".join(self._dateien))
            self.info_label.setText(
                f"{anzahl} Profil-Projekt(e) gewaehlt "
                "(Tooltip der Zeile zeigt die vollstaendigen Pfade)."
            )

    def pruefen_und_accept(self):
        if not self._dateien:
            from qgis.PyQt.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "ProfilTafellayout",
                "Bitte zuerst .qgz-Dateien oder einen Ordner waehlen."
            )
            return
        if not self.ziel_edit.text().strip():
            from qgis.PyQt.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "ProfilTafellayout",
                "Bitte einen Zielordner fuer die Ausgabe waehlen."
            )
            return
        self.accept()

    def ergebnis(self):
        modus = (
            MODUS_KREUZSCHNITT
            if self.radio_kreuzschnitt.isChecked()
            else MODUS_NEBENEINANDER
        )
        return {
            "dateien": list(self._dateien),
            "zielordner": os.path.abspath(self.ziel_edit.text().strip()),
            "modus": modus,
        }
