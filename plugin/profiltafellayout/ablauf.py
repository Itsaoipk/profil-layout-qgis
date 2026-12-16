"""Ablauf-Steuerung: Dialog 1 -> Modus-Dialog -> Engine."""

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

        # STANDARD: Luecke = wahre Schnittbreite aus den Original-Koordinaten (OrgX)
        # der Profilnägel beider Profile; Fallback 20 cm, wenn keine Nägel mit OrgX.
        anker_links = naegel_anker(links)
        anker_rechts = naegel_anker(rechts)
        if anker_links and anker_rechts:
            luecke_m = abs(anker_rechts[0] - anker_links[0])
            log(f"Wahre Schnittbreite aus Profilnaegeln (OrgX): {luecke_m:.3f} m")
        else:
            luecke_m = 0.20
            log("Keine Profilnaegel mit OrgX in beiden Profilen - Fallback: Luecke 20 cm.")
        # X=0 am linkesten Punkt des linken Profils.
        xE = spiegelachse_standard(links, rechts, spiegeln_seite=seite, abstand_m=luecke_m / 2.0)
        yE = links.ausdehnung().yMaximum()
        if seite == "keins":
            spiegeln = {}
            # rechts so verschieben, dass Luecke = luecke_m: rechts.left_t = links.right_t + luecke_m
            dx_links = 0.0
            dx_rechts = (links.ausdehnung().xMaximum() - rechts.ausdehnung().xMinimum()) + luecke_m
            dx_total = 0.0
        elif seite == "rechts":
            spiegeln = {rechts.name: xE}
            dx_links = dx_rechts = 0.0  # links 1:1 (X=0 am Profilanfang)
            dx_total = 0.0
        else:  # "links"
            spiegeln = {links.name: xE}
            # gespiegeltes links: X=0 an seiner linken Kante -> dx = rasterRechts(links) - 2*xE
            dx_links = dx_rechts = _rand(links, rechts=True) - 2.0 * xE
            dx_total = dx_links
        log(
            f"Kreuzschnitt: links={daten['dateien'][erg['links']]} rechts={daten['dateien'][erg['rechts']]} "
            f"spiegeln={seite} x_E={xE} dx_links={dx_links:.3f} dx_rechts={dx_rechts:.3f} "
            f"luecke={luecke_m:.3f} m raster_ueberspringen=True (kein eigenes Raster)"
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
            + (f"Spiegelachse x_E = {xE:.3f}, Luecke = {luecke_m * 100:.0f} cm.\n" if xE is not None else f"Kein Profil gespiegelt, Luecke = {luecke_m * 100:.0f} cm.\n")
            + f"X = 0 am linken Profil ({daten['dateien'][erg['links']]})."
            + (f"\nGespegelt: {', '.join(spiegeln)}" if spiegeln else "")
        )
