"""ProfilTafellayout-Plugin.

Menueeintrag unter Erweiterungen -> ProfilTafellayout -> "Tafel erstellen ...".
Startet Dialog 1 (Profil-.qgz-Dateien oder Ordner waehlen, Modus
"Nebeneinander"/"Kreuzschnitt") und dann den passenden Folge-Dialog.
"""

import os

from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.PyQt.QtGui import QIcon

from .ablauf import Ablauf


class ProfilTafellayoutPlugin:

    def __init__(self, iface):
        self.iface = iface
        self.aktion = None
        self.ablauf = Ablauf(iface)

    def initGui(self):
        icon_pfad = os.path.join(os.path.dirname(__file__), "icon.svg")
        self.aktion = QAction(
            QIcon(icon_pfad),
            "Tafel erstellen ...",
            self.iface.mainWindow()
        )
        self.aktion.setToolTip(
            "Mehrere Profile (.qgz) zu einer Auswertungs-Tafel kombinieren"
        )
        self.aktion.triggered.connect(self.starten)
        self.iface.addPluginToMenu("ProfilTafellayout", self.aktion)
        self.iface.addToolBarIcon(self.aktion)

    def unload(self):
        if self.aktion:
            self.iface.removePluginMenu("ProfilTafellayout", self.aktion)
            self.iface.removeToolBarIcon(self.aktion)
            self.aktion = None

    def starten(self):
        try:
            self.ablauf.starten()
        except Exception as fehler:
            from .protokoll import log
            log(f"FEHLER: {fehler}")
            QMessageBox.critical(
                self.iface.mainWindow(),
                "ProfilTafellayout",
                str(fehler)
            )
