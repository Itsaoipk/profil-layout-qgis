"""Ablauf-Steuerung: Dialog 1 -> Modus-Dialog -> Engine."""

import math

from qgis.PyQt.QtWidgets import QMessageBox

from .dialog_eingabe import DialogEingabe, MODUS_NEBENEINANDER, MODUS_KREUZSCHNITT
from .protokoll import protokoll_einrichten, log


class Ablauf:

    def __init__(self, iface):
        self.iface = iface
        self._dialog = None

    def _tafel_oeffnen(self, tafel_pfad):
        """Neu erstellte Tafel.qgz in QGIS oeffnen und auf alle Layer zoomen."""
        try:
            from qgis.core import QgsProject
            projekt = QgsProject.instance()
            if not projekt.read(tafel_pfad):
                log(f"Tafel konnte nicht gelesen werden: {tafel_pfad}")
                return
            canvas = self.iface.mapCanvas()
            canvas.zoomToFullExtent()
            canvas.refresh()
            log(f"Tafel geoeffnet und auf Ausdehnung gezoomt: {tafel_pfad}")
        except Exception as fehler:
            log(f"Tafel oeffnen/zoomen fehlgeschlagen (Tafel-Datei existiert aber): {fehler}")

    def starten(self):
        self._dialog = DialogEingabe(self.iface.mainWindow())
        if not self._dialog.exec():
            return
        daten = self._dialog.ergebnis()
        protokoll_einrichten(daten["zielordner"])
        log(f"Modus: {daten['modus']} | {len(daten['dateien'])} Profil(e) | Zielordner: {daten['zielordner']} | Tafel-Datei: {daten.get('dateiname', 'Tafel.qgz')}")
        for p in daten["dateien"]:
            log(f"  Quelle: {p}")
        if daten["modus"] == MODUS_NEBENEINANDER:
            self._nebeneinander(daten)
        else:
            self._kreuzschnitt(daten)

    def _nebeneinander(self, daten):
        from .dialog_nebeneinander import DialogNebeneinander
        from .tafel_logik import ProfilQuelle, berechne_layout_nebeneinander, tafel_exportieren

        dialog = DialogNebeneinander(daten["dateien"], self.iface.mainWindow())
        if not dialog.exec():
            return
        erg = dialog.ergebnis()
        log(
            f"Grid: {erg['reihen']}x{erg['spalten']}, Versatz: "
            f"{'auto' if erg['versatz'] is None else str(erg['versatz']) + ' m'}, "
            f"Massstab: {erg['massstab']}"
        )

        profile = [ProfilQuelle(p) for p in daten["dateien"]]
        layout = berechne_layout_nebeneinander(
            profile, erg["zellen"], erg["reihen"], erg["spalten"], erg["versatz"]
        )
        for eintrag in layout:
            if eintrag is not None:
                log(f"  Layout '{eintrag[0].name}': dx={eintrag[1]:.3f} dy={eintrag[2]:.3f}")
        tafel_pfad = tafel_exportieren(layout, daten["zielordner"], tafel_name=daten.get("dateiname", "Tafel.qgz"))
        log(f"FERTIG Nebeneinander: {tafel_pfad}")
        self._tafel_oeffnen(tafel_pfad)
        QMessageBox.information(
            self.iface.mainWindow(),
            "ProfilTafellayout",
            f"Tafel erstellt:\n{tafel_pfad}\n\n"
            f"Massstab-Info: {erg['massstab']} (gespeichert)."
        )

    def _kreuzschnitt(self, daten):
        from .dialog_kreuzschnitt import DialogKreuzschnitt
        from .tafel_logik import (
            ProfilQuelle, tafel_exportieren, spiegelachse_standard, _rand,
            naegel_anker,
        )

        if len(daten["dateien"]) != 2:
            QMessageBox.warning(
                self.iface.mainWindow(),
                "ProfilTafellayout",
                "Kreuzschnitt braucht GENAU zwei .qgz-Dateien "
                f"(aktuell {len(daten['dateien'])} gewaehlt)."
            )
            return

        dialog = DialogKreuzschnitt(daten["dateien"], self.iface, self.iface.mainWindow())
        if not dialog.exec():
            return
        erg = dialog.ergebnis()

        profile = [ProfilQuelle(p) for p in daten["dateien"]]
        links = profile[erg["links"]]
        rechts = profile[erg["rechts"]]
        seite = erg["spiegeln"]  # "rechts" | "links" | "keins"

        # Wahre Gesamtbreite des montierten Profils = Abstand der Nägel A (links)
        # und B (rechts) aus den Original-Koordinaten (OrgX). Jeder Nagel wird um
        # sich selbst gespiegelt (Spiegelachse = eigene Nagel-Position), danach
        # per Translation Nagel A auf x=0 und Nagel B auf x=breite_wahr gelegt.
        # Fallback ohne Nagel-OrgX: bisherige 20-cm-Luecke.
        anker_links = naegel_anker(links)
        anker_rechts = naegel_anker(rechts)
        breite_wahr = None
        if anker_links and anker_rechts:
            org_l_x, org_l_y, loc_l, buchstabe_l = anker_links
            org_r_x, org_r_y, loc_r, buchstabe_r = anker_rechts
            # wahre Breite = 2D-Abstand der Nagel-Anker aus den Original-Koordinaten
            breite_wahr = math.hypot(org_r_x - org_l_x, org_r_y - org_l_y)
            if buchstabe_l and buchstabe_r and buchstabe_l > buchstabe_r:
                log(f"ACHTUNG: Nagel {buchstabe_l} links und {buchstabe_r} rechts - "
                    f"Regel 'alphabetisch frueherer Buchstabe = linker Nagel' verletzt.")
            spiegeln = {}
            if seite == "rechts":
                spiegeln = {rechts.name: loc_r}
            elif seite == "links":
                spiegeln = {links.name: loc_l}
            dx_links = -loc_l
            dx_rechts = breite_wahr - loc_r
            xE = None
            log(
                f"Wahre Gesamtbreite aus Profilnaegeln (OrgX/OrgY, 2D): {breite_wahr:.3f} m; "
                f"Nagel A (links) auf x=0, Nagel B (rechts) auf x={breite_wahr:.3f}; "
                f"dx_links={dx_links:.3f} dx_rechts={dx_rechts:.3f}"
            )
        else:
            log("Keine Profilnaegel mit OrgX in beiden Profilen - Fallback: Luecke 20 cm.")
            xE = spiegelachse_standard(links, rechts, spiegeln_seite=seite, abstand_m=0.10)
            if seite == "keins":
                spiegeln = {}
                dx_links = 0.0
                dx_rechts = (links.ausdehnung().xMaximum() - rechts.ausdehnung().xMinimum()) + 0.20
            elif seite == "rechts":
                spiegeln = {rechts.name: xE}
                dx_links = dx_rechts = 0.0
            else:  # "links"
                spiegeln = {links.name: xE}
                dx_links = dx_rechts = _rand(links, rechts=True) - 2.0 * xE
        yE = links.ausdehnung().yMaximum()

        log(
            f"Kreuzschnitt: links={daten['dateien'][erg['links']]} rechts={daten['dateien'][erg['rechts']]} "
            f"spiegeln={seite} x_E={xE} dx_links={dx_links:.3f} dx_rechts={dx_rechts:.3f} "
            f"raster_ueberspringen=True (kein eigenes Raster)"
        )

        zuordnungen = [(links, dx_links, 0.0), (rechts, dx_rechts, 0.0)]
        # Kreuzschnitt: NIEMALS ein Quell-Koordinatenraster mitimportieren und
        # kein eigenes Raster zeichnen (Achsen macht der Nutzer selbst mit dem
        # Koordinatenraster-Addon). Naegel/Spiegelhinweis wurden entfernt.
        tafel_pfad = tafel_exportieren(
            zuordnungen, daten["zielordner"], spiegeln=spiegeln, x_null=None,
            koordinatenraster=False,
            raster_ueberspringen=True,
            tafel_name=daten.get("dateiname", "Tafel.qgz"),
        )
        self._tafel_oeffnen(tafel_pfad)

        QMessageBox.information(
            self.iface.mainWindow(),
            "ProfilTafellayout",
            f"Kreuzschnitt erstellt:\n{tafel_pfad}\n\n"
            + (f"Nagel-Abstand (A links, B rechts) = wahre Breite {breite_wahr:.3f} m.\n" if breite_wahr is not None else "Kein Nagel-Anker - Fallback 20-cm-Luecke.\n")
            + f"X = 0 am linken Nagel ({daten['dateien'][erg['links']]})."
            + (f"\nGespegelt: {', '.join(spiegeln)}" if spiegeln else "")
        )
