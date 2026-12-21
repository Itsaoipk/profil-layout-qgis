# -*- coding: utf-8 -*-

"""
ProfilTafellayout-Plugin für QGIS 3.

Menü:
Erweiterungen -> ProfilTafellayout -> Tafel erstellen ...

Ablauf:
1. Auswahl von Profil-.qgz-Dateien oder einem Ordner.
2. Auswahl des Modus:
   - Nebeneinander
   - Kreuzschnitt
3. Öffnen des passenden Folgedialogs.
"""

import os
import traceback

from qgis.PyQt.QtWidgets import QToolBar
from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.PyQt.QtGui import QIcon

from .ablauf import Ablauf


class ProfilTafellayoutPlugin:
    """Hauptklasse des QGIS-Plugins."""

    def __init__(self, iface):
        self.iface = iface
        self.aktion = None
        self.ablauf = None

        self.plugin_verzeichnis = os.path.dirname(__file__)

    def initGui(self):
        """Registriert Menüeintrag und Toolbar-Symbol."""

        if self.aktion is not None:
            return

        icon_pfad = os.path.join(
            self.plugin_verzeichnis,
            "icon.svg"
        )

        if os.path.isfile(icon_pfad):
            icon = QIcon(icon_pfad)
        else:
            icon = QIcon()

        self.aktion = QAction(
            icon,
            "Tafel erstellen ...",
            self.iface.mainWindow()
        )

        self.aktion.setToolTip(
            "Mehrere Profile (.qgz) zu einer "
            "Auswertungs-Tafel kombinieren"
        )

        self.aktion.triggered.connect(self.starten)

        self.iface.addPluginToMenu(
            "ProfilTafellayout",
            self.aktion
        )

        # gemeinsame Profil-Workflow-Toolbar (alle Profil-Plugins in einer Reihe)
        tb = self.iface.mainWindow().findChild(QToolBar, "ProfilWorkflowToolBar")
        if tb is None:
            tb = self.iface.mainWindow().addToolBar("Profil-Workflow")
            tb.setObjectName("ProfilWorkflowToolBar")
        tb.addAction(self.aktion)

    def unload(self):
        """Entfernt Menüeintrag und Toolbar-Symbol."""

        if self.aktion is not None:

            self.iface.removePluginMenu(
                "ProfilTafellayout",
                self.aktion
            )

            tb = self.iface.mainWindow().findChild(QToolBar, "ProfilWorkflowToolBar")
            if tb is not None:
                tb.removeAction(self.aktion)

            try:
                self.aktion.triggered.disconnect(self.starten)
            except Exception:
                pass

            self.aktion.deleteLater()
            self.aktion = None

        self.ablauf = None

    def starten(self):
        """Startet den Dialogablauf des Plugins."""

        try:
            if self.ablauf is None:
                self.ablauf = Ablauf(self.iface)

            self.ablauf.starten()

        except Exception as fehler:

            fehlermeldung = traceback.format_exc()

            try:
                from .protokoll import log

                log(
                    "FEHLER beim Starten von "
                    "ProfilTafellayout:\n"
                    + fehlermeldung
                )

            except Exception:
                pass

            QMessageBox.critical(
                self.iface.mainWindow(),
                "ProfilTafellayout - Fehler",
                (
                    "Beim Starten des Plugins "
                    "ist ein Fehler aufgetreten.\n\n"
                    f"{fehler}\n\n"
                    "Weitere Informationen stehen "
                    "gegebenenfalls im Plugin-Protokoll."
                )
            )
