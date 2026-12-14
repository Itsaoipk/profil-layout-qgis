"""Dialog 2b/3/4: Modus Kreuzschnitt (Standard-Regel, v1.0.26).

- Genau zwei Profile A/B
- STANDARD-Regel: Profil A bleibt 1:1 (dx=0, dy=0). Profil B wird IMMER
  gespiegelt. Die Spiegelachse liegt immer 0,10 m rechts des aeusserst rechten
  Punktes von Profil A (x_E = xmax(A) + 0,10 m) -> ca. 20 cm Luecke zwischen
  A und gespiegeltem B. X = 0 in E. Gemeinsame Y-Achse m NHN (dy=0).
  (Die manuelle Verschiebung von B anhand der Schnittbreite aus den
  Feld-Rohdaten erfolgt spaeter von Hand im Plan.)
- Option: automatisches Koordinatenraster (nur X-/Y-Achse mit Ticks und
  Beschriftung; X-Achse 10 cm ueber den Extent hinaus, endend auf 10-cm-Wert)
- Optionen: Profilnaegel A-E, Spiegelhinweis als Text-Layer
"""

import os

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QGridLayout, QLabel, QComboBox,
    QGroupBox, QCheckBox, QDialogButtonBox, QMessageBox, QRadioButton, QButtonGroup,
)
from qgis.core import QgsPointXY, QgsGeometry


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
        self.resize(560, 360)
        self.iface = iface
        self.dateien = dateien
        self.namen = [os.path.splitext(os.path.basename(p))[0] for p in dateien]

        layout = QVBoxLayout(self)

        profil_box = QGroupBox("Profile")
        profil_layout = QGridLayout(profil_box)
        profil_layout.addWidget(QLabel("Profil A (bleibt 1:1):"), 0, 0)
        self.combo_a = QComboBox()
        self.combo_a.addItems(self.namen)
        profil_layout.addWidget(self.combo_a, 0, 1)
        profil_layout.addWidget(QLabel("Profil B (wird immer gespiegelt):"), 1, 0)
        self.combo_b = QComboBox()
        self.combo_b.addItems(self.namen)
        self.combo_b.setCurrentIndex(1 if len(self.namen) > 1 else 0)
        profil_layout.addWidget(self.combo_b, 1, 1)
        layout.addWidget(profil_box)

        regel_box = QGroupBox("Standard-Regel (fest)")
        regel_layout = QVBoxLayout(regel_box)
        regel_layout.addWidget(QLabel(
            "Spiegelachse immer x_E = rechte Kante von Profil A + 0,10 m\n"
            "(ca. 20 cm Luecke zwischen A und gespiegeltem B).\n"
            "X = 0 in E; gemeinsame Y-Achse m NHN (keine Y-Verschiebung)."
        ))
        layout.addWidget(regel_box)

        opt_box = QGroupBox("Optionen")
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.addWidget(QLabel("Reihenfolge (abhaengig vom ausgehobenen Feld):"))
        self.radio_ab_links = QRadioButton("Profil A links, Profil B gespiegelt rechts (Standard)")
        self.radio_ba_links = QRadioButton("Profil B gespiegelt links, Profil A rechts")
        self.radio_ab_links.setChecked(True)
        rg = QButtonGroup(self)
        rg.addButton(self.radio_ab_links)
        rg.addButton(self.radio_ba_links)
        opt_layout.addWidget(self.radio_ab_links)
        opt_layout.addWidget(self.radio_ba_links)
        opt_layout.addWidget(QLabel("X = 0 am linkesten Punkt des linken Profils (immer)."))
        self.raster_check = QCheckBox(
            "Koordinatenraster zeichnen (X-/Y-Achse mit Ticks + Beschriftung; "
            "X-Achse +10 cm ueber Extent, endend auf 10-cm-Wert)"
        )
        self.raster_check.setChecked(True)
        opt_layout.addWidget(self.raster_check)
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

    def _pruefen_und_accept(self):
        if self.combo_a.currentIndex() == self.combo_b.currentIndex():
            QMessageBox.warning(self, "ProfilTafellayout", "Profil A und B muessen verschieden sein.")
            return
        self.accept()

    def ergebnis(self):
        return {
            "a": self.combo_a.currentIndex(),
            "b": self.combo_b.currentIndex(),
            "spiegeln": "B",
            "ba_links": self.radio_ba_links.isChecked(),
            "koordinatenraster": self.raster_check.isChecked(),
            "naegel": self.naegel_check.isChecked(),
            "hinweis": self.hinweis_check.isChecked(),
        }
