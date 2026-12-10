"""Dialog 2b/3/4: Modus Kreuzschnitt.

- Genau zwei Profile A/B
- Schnittpunkt E: auto (Schnittpunkt der Profillinien), Klick im Plan
  (QgsMapToolEmitPoint, QEventLoop, Tool-Referenz gegen GC) oder X/Y-Eingabe
- Plausi-Check Abstand E zu beiden Profillinien: gruen < 5 cm, gelb < 20 cm,
  rot nur mit ausdruecklicher Bestaetigung
- Optionen: spiegeln (A/B/keins), Achse x = x_E (eigene Achse nur mit Warnung),
  X = 0 in E, gemeinsame Y-Achse m NHN, Profilnaegel A-E, Spiegelhinweis
"""

import os

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QComboBox,
    QRadioButton, QButtonGroup, QGroupBox, QDoubleSpinBox, QCheckBox,
    QDialogButtonBox, QMessageBox, QPushButton,
)
from qgis.PyQt.QtCore import QEventLoop
from qgis.core import QgsPointXY, QgsGeometry

from .kartenwerkzeug import PunktKlickWerkzeug
from .tafel_logik import ProfilQuelle

GRUEN = "background-color: #c8e6c9;"
GELB = "background-color: #fff9c4;"
ROT = "background-color: #ffcdd2;"


def _polylines(geom):
    if geom.isMultipart():
        return geom.asMultiPolyline()
    return [geom.asPolyline()]


def schnittpunkt_linien(g1, g2):
    """Erster Schnittpunkt der Segmente zweier Linien-Geometrien."""
    for p1 in _polylines(g1):
        for p2 in _polylines(g2):
            for i in range(len(p1) - 1):
                for j in range(len(p2) - 1):
                    a, b = p1[i], p1[i + 1]
                    c, d = p2[j], p2[j + 1]
                    rx, ry = b.x() - a.x(), b.y() - a.y()
                    sx, sy = d.x() - c.x(), d.y() - c.y()
                    den = rx * sy - ry * sx
                    if abs(den) < 1e-12:
                        continue
                    t = ((c.x() - a.x()) * sy - (c.y() - a.y()) * sx) / den
                    u = ((c.x() - a.x()) * ry - (c.y() - a.y()) * rx) / den
                    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
                        return QgsPointXY(a.x() + t * rx, a.y() + t * ry)
    return None


def abstand_punkt_linie(punkt, geom):
    return geom.distance(QgsGeometry.fromPointXY(punkt))


class DialogKreuzschnitt(QDialog):

    def __init__(self, dateien, iface, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ProfilTafellayout - Kreuzschnitt")
        self.resize(640, 560)
        self.iface = iface
        self.dateien = dateien
        self.namen = [os.path.splitext(os.path.basename(p))[0] for p in dateien]
        self._profile = None
        self._werkzeug = None
        self._loop = None

        layout = QVBoxLayout(self)

        profil_box = QGroupBox("Profile")
        profil_layout = QGridLayout(profil_box)
        profil_layout.addWidget(QLabel("Profil A:"), 0, 0)
        self.combo_a = QComboBox()
        self.combo_a.addItems(self.namen)
        profil_layout.addWidget(self.combo_a, 0, 1)
        profil_layout.addWidget(QLabel("Profil B:"), 1, 0)
        self.combo_b = QComboBox()
        self.combo_b.addItems(self.namen)
        self.combo_b.setCurrentIndex(1 if len(self.namen) > 1 else 0)
        profil_layout.addWidget(self.combo_b, 1, 1)
        layout.addWidget(profil_box)

        e_box = QGroupBox("Schnittpunkt E")
        e_layout = QVBoxLayout(e_box)
        self.radio_auto = QRadioButton("Automatisch (Schnittpunkt der Profillinien)")
        self.radio_klick = QRadioButton("Klick im Plan")
        self.radio_xy = QRadioButton("X/Y-Eingabe")
        self.radio_auto.setChecked(True)
        gruppe = QButtonGroup(self)
        for r in (self.radio_auto, self.radio_klick, self.radio_xy):
            gruppe.addButton(r)
        e_layout.addWidget(self.radio_auto)
        e_layout.addWidget(self.radio_klick)
        e_layout.addWidget(self.radio_xy)
        xy_zeile = QHBoxLayout()
        xy_zeile.addWidget(QLabel("X [m]:"))
        self.x_spin = QDoubleSpinBox()
        self.x_spin.setRange(-100000.0, 1000000.0)
        self.x_spin.setDecimals(3)
        xy_zeile.addWidget(self.x_spin)
        xy_zeile.addWidget(QLabel("Y [m]:"))
        self.y_spin = QDoubleSpinBox()
        self.y_spin.setRange(-100000.0, 1000000.0)
        self.y_spin.setDecimals(3)
        xy_zeile.addWidget(self.y_spin)
        self.klick_button = QPushButton("Jetzt im Plan klicken ...")
        self.klick_button.clicked.connect(self._klick_starten)
        xy_zeile.addWidget(self.klick_button)
        e_layout.addLayout(xy_zeile)
        self.plausi_label = QLabel("Plausi: -")
        self.plausi_label.setStyleSheet(GRUEN)
        e_layout.addWidget(self.plausi_label)
        self.bestaetigen_check = QCheckBox("Rote Warnung ausdruecklich bestaetigen")
        self.bestaetigen_check.setEnabled(False)
        e_layout.addWidget(self.bestaetigen_check)
        layout.addWidget(e_box)

        opt_box = QGroupBox("Optionen")
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.addWidget(QLabel("Spiegeln:"))
        self.radio_spiegeln_keins = QRadioButton("keins")
        self.radio_spiegeln_a = QRadioButton("Profil A")
        self.radio_spiegeln_b = QRadioButton("Profil B")
        self.radio_spiegeln_keins.setChecked(True)
        spiegeln_gruppe = QButtonGroup(self)
        for r in (self.radio_spiegeln_keins, self.radio_spiegeln_a, self.radio_spiegeln_b):
            spiegeln_gruppe.addButton(r)
        for r in (self.radio_spiegeln_keins, self.radio_spiegeln_a, self.radio_spiegeln_b):
            opt_layout.addWidget(r)
        self.achse_e = QCheckBox("Spiegelachse immer x = x_E (Standard)")
        self.achse_e.setChecked(True)
        opt_layout.addWidget(self.achse_e)
        self.eigene_achse = QCheckBox("Eigene Spiegelachse (nur mit Warnung)")
        self.eigene_achse.toggled.connect(self._eigene_achse_warnung)
        opt_layout.addWidget(self.eigene_achse)
        self.x_null_check = QCheckBox("X = 0 in E (Standard)")
        self.x_null_check.setChecked(True)
        opt_layout.addWidget(self.x_null_check)
        opt_layout.addWidget(QLabel("Gemeinsame Y-Achse m NHN: immer aktiv (keine Y-Verschiebung)."))
        self.naegel_check = QCheckBox("Profilnaegel A-E erzeugen (A-D aussen, E am Schnittpunkt)")
        opt_layout.addWidget(self.naegel_check)
        self.hinweis_check = QCheckBox("Spiegelhinweis als Text-Layer")
        opt_layout.addWidget(self.hinweis_check)
        layout.addWidget(opt_box)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.button_box.accepted.connect(self._pruefen_und_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.radio_auto.toggled.connect(self._plausi_aktualisieren)
        self.radio_xy.toggled.connect(self._plausi_aktualisieren)
        self.x_spin.valueChanged.connect(self._plausi_aktualisieren)
        self.y_spin.valueChanged.connect(self._plausi_aktualisieren)
        self.combo_a.currentIndexChanged.connect(self._plausi_aktualisieren)
        self.combo_b.currentIndexChanged.connect(self._plausi_aktualisieren)

    def _lade_profile(self):
        if self._profile is None:
            self._profile = [ProfilQuelle(p) for p in self.dateien]

    def _punkt_e(self):
        self._lade_profile()
        if self.radio_auto.isChecked():
            a = self._profile[self.combo_a.currentIndex()]
            b = self._profile[self.combo_b.currentIndex()]
            g1, g2 = a.profil_linie(), b.profil_linie()
            if g1 is None or g2 is None:
                raise Exception("Mindestens ein Profil hat keine Profillinie fuer E-Auto.")
            punkt = schnittpunkt_linien(g1, g2)
            if punkt is None:
                raise Exception("Profillinien schneiden sich nicht - bitte E per Klick oder X/Y waehlen.")
            return punkt
        return QgsPointXY(self.x_spin.value(), self.y_spin.value())

    def _plausi_aktualisieren(self, *_args):
        try:
            punkt = self._punkt_e()
            self.x_spin.blockSignals(True)
            self.y_spin.blockSignals(True)
            self.x_spin.setValue(punkt.x())
            self.y_spin.setValue(punkt.y())
            self.x_spin.blockSignals(False)
            self.y_spin.blockSignals(False)
            self._lade_profile()
            a = self._profile[self.combo_a.currentIndex()]
            b = self._profile[self.combo_b.currentIndex()]
            d1 = abstand_punkt_linie(punkt, a.profil_linie()) if a.profil_linie() else 1e9
            d2 = abstand_punkt_linie(punkt, b.profil_linie()) if b.profil_linie() else 1e9
            d = max(d1, d2)
            if d < 0.05:
                self.plausi_label.setText(f"Plausi GRÜN: Abstand E zu beiden Profillinien < 5 cm (max {d * 100:.1f} cm)")
                self.plausi_label.setStyleSheet(GRUEN)
                self.bestaetigen_check.setEnabled(False)
            elif d < 0.20:
                self.plausi_label.setText(f"Plausi GELB: Abstand < 20 cm (max {d * 100:.1f} cm)")
                self.plausi_label.setStyleSheet(GELB)
                self.bestaetigen_check.setEnabled(False)
            else:
                self.plausi_label.setText(f"Plausi ROT: Abstand >= 20 cm (max {d * 100:.1f} cm) - Bestaetigung noetig!")
                self.plausi_label.setStyleSheet(ROT)
                self.bestaetigen_check.setEnabled(True)
        except Exception as fehler:
            self.plausi_label.setText(f"Plausi: - ({fehler})")
            self.plausi_label.setStyleSheet(GELB)
            self.bestaetigen_check.setEnabled(False)

    def _klick_starten(self):
        self.radio_klick.setChecked(True)
        canvas = self.iface.mapCanvas()
        self._werkzeug = PunktKlickWerkzeug(canvas)
        self._werkzeug.canvasClicked.connect(self._punkt_uebernehmen)
        canvas.setMapTool(self._werkzeug)
        self._loop = QEventLoop(self)
        self._loop.exec()

    def _punkt_uebernehmen(self, punkt, _button):
        self.x_spin.setValue(punkt.x())
        self.y_spin.setValue(punkt.y())
        canvas = self.iface.mapCanvas()
        if self._werkzeug is not None:
            canvas.unsetMapTool(self._werkzeug)
        if self._loop is not None and self._loop.isRunning():
            self._loop.quit()

    def _eigene_achse_warnung(self, checked):
        if checked:
            QMessageBox.warning(
                self, "ProfilTafellayout",
                "ACHTUNG: Eigene Spiegelachse statt x = x_E. "
                "Standard ist immer die Achse x = x_E am Schnittpunkt!"
            )

    def _pruefen_und_accept(self):
        if self.combo_a.currentIndex() == self.combo_b.currentIndex():
            QMessageBox.warning(self, "ProfilTafellayout", "Profil A und B muessen verschieden sein.")
            return
        try:
            self._punkt_e()
        except Exception as fehler:
            QMessageBox.warning(self, "ProfilTafellayout", str(fehler))
            return
        if self.plausi_label.styleSheet() == ROT and not self.bestaetigen_check.isChecked():
            QMessageBox.warning(
                self, "ProfilTafellayout",
                "Rote Plausi-Warnung: Bitte 'Rote Warnung ausdruecklich bestaetigen' aktivieren."
            )
            return
        self.accept()

    def ergebnis(self):
        if self.radio_spiegeln_a.isChecked():
            spiegeln = "A"
        elif self.radio_spiegeln_b.isChecked():
            spiegeln = "B"
        else:
            spiegeln = "keins"
        punkt = self._punkt_e()
        return {
            "a": self.combo_a.currentIndex(),
            "b": self.combo_b.currentIndex(),
            "punkt_e": (punkt.x(), punkt.y()),
            "spiegeln": spiegeln,
            "eigene_achse": self.eigene_achse.isChecked(),
            "x_null": self.x_null_check.isChecked(),
            "naegel": self.naegel_check.isChecked(),
            "hinweis": self.hinweis_check.isChecked(),
        }
