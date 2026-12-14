"""Dialog 2b/3/4: Modus Kreuzschnitt (v1.0.32, Dropdown-Modell).

- Profil links / Profil rechts: je ein .qgz auswaehlen (abhaengig vom
  ausgehobenen 2x2-Feld kann BA gespiegelt links oder rechts stehen).
- Spiegeln: Dropdown "das rechte" (Standard, meist BA) / "das linke" / "keins".
- STANDARD-Regel: Luecke zwischen den Profilen immer exakt 20 cm;
  X = 0 am linkesten Punkt des linken Profils (linkes Profil 1:1 wie beim
  Orthobild-Import); gemeinsame Y-Achse m NHN (dy=0).
- Optionen: automatisches Koordinatenraster (X-/Y-Achse, Sub-Ticks 10 cm,
  Haupt-Ticks + Beschriftung 50 cm, X-Achse +10 cm ueber Extent auf 10-cm-Wert),
  Profilnaegel A-E, Spiegelhinweis.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QGridLayout, QLabel, QComboBox,
    QGroupBox, QCheckBox, QDialogButtonBox, QMessageBox,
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
        self.resize(600, 420)
        self.iface = iface
        self.dateien = dateien
        self.namen = [os.path.splitext(os.path.basename(p))[0] for p in dateien]

        layout = QVBoxLayout(self)

        profil_box = QGroupBox("Profile (je nach ausgehobenem Feld)")
        profil_layout = QGridLayout(profil_box)
        profil_layout.addWidget(QLabel("Profil links:"), 0, 0)
        self.combo_links = QComboBox()
        self.combo_links.addItems(self.namen)
        profil_layout.addWidget(self.combo_links, 0, 1)
        profil_layout.addWidget(QLabel("Profil rechts:"), 1, 0)
        self.combo_rechts = QComboBox()
        self.combo_rechts.addItems(self.namen)
        self.combo_rechts.setCurrentIndex(1 if len(self.namen) > 1 else 0)
        profil_layout.addWidget(self.combo_rechts, 1, 1)
        profil_layout.addWidget(QLabel("Profil spiegeln:"), 2, 0)
        self.combo_spiegeln = QComboBox()
        self.combo_spiegeln.addItems(["das rechte (Standard)", "das linke", "keins"])
        profil_layout.addWidget(self.combo_spiegeln, 2, 1)
        layout.addWidget(profil_box)

        regel_box = QGroupBox("Standard-Regeln (fest)")
        regel_layout = QVBoxLayout(regel_box)
        regel_layout.addWidget(QLabel(
            "Luecke zwischen den Profilen immer 20 cm.\n"
            "X = 0 am linkesten Punkt des linken Profils (linkes Profil 1:1).\n"
            "Gemeinsame Y-Achse m NHN (keine Y-Verschiebung)."
        ))
        layout.addWidget(regel_box)

        opt_box = QGroupBox("Optionen")
        opt_layout = QVBoxLayout(opt_box)
        self.raster_check = QCheckBox(
            "Koordinatenraster zeichnen (kein Quell-Raster wird mitimportiert; X-/Y-Achse mit "
            "Sub-Ticks 10 cm + Beschriftung 50 cm; X-Achse +10 cm ueber Extent, endend auf 10-cm-Wert)"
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
        if self.combo_links.currentIndex() == self.combo_rechts.currentIndex():
            QMessageBox.warning(self, "ProfilTafellayout", "Profil links und rechts muessen verschieden sein.")
            return
        self.accept()

    def ergebnis(self):
        s = self.combo_spiegeln.currentIndex()
        return {
            "links": self.combo_links.currentIndex(),
            "rechts": self.combo_rechts.currentIndex(),
            "spiegeln": ["rechts", "links", "keins"][s],
            "koordinatenraster": self.raster_check.isChecked(),
            "naegel": self.naegel_check.isChecked(),
            "hinweis": self.hinweis_check.isChecked(),
        }
