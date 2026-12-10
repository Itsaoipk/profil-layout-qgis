"""Ablauf-Steuerung: Dialog 1 -> Modus-Dialog -> Engine."""

from qgis.PyQt.QtWidgets import QMessageBox

from .dialog_eingabe import DialogEingabe, MODUS_NEBENEINANDER, MODUS_KREUZSCHNITT


class Ablauf:

    def __init__(self, iface):
        self.iface = iface
        self._dialog = None

    def starten(self):
        self._dialog = DialogEingabe(self.iface.mainWindow())
        if not self._dialog.exec():
            return
        daten = self._dialog.ergebnis()
        if daten["modus"] == MODUS_NEBENEINANDER:
            self._nebeneinander(daten)
        else:
            self._kreuzschnitt(daten)

    def _nebeneinander(self, daten):
        raise NotImplementedError(
            "Modus Nebeneinander wird in v0.2.0 umgesetzt. "
            f"{len(daten['dateien'])} Profile, Ziel: {daten['zielordner']}"
        )

    def _kreuzschnitt(self, daten):
        if len(daten["dateien"]) != 2:
            QMessageBox.warning(
                self.iface.mainWindow(),
                "ProfilTafellayout",
                "Kreuzschnitt braucht GENAU zwei .qgz-Dateien "
                f"(aktuell {len(daten['dateien'])} gewaehlt)."
            )
            return
        raise NotImplementedError("Modus Kreuzschnitt wird in v0.3.0 umgesetzt.")
