"""Ablauf-Steuerung: Dialog 1 -> Modus-Dialog -> Engine."""

from qgis.PyQt.QtWidgets import QMessageBox

from .dialog_eingabe import DialogEingabe, MODUS_NEBENEINANDER, MODUS_KREUZSCHNITT
from .protokoll import protokoll_einrichten, log


class Ablauf:

    def __init__(self, iface):
        self.iface = iface
        self._dialog = None

    def _raster_addon(self):
        """Sucht das Koordinatenraster-Addon 'profilkoordinatensystem' robust:
        erst geladene Plugins (Key/Name), dann loadPlugin-Versuch. Rueckgabe
        Addon-Objekt oder None; loggt die vorhandenen Plugin-Keys."""
        try:
            import qgis.utils
            pl = qgis.utils.plugins
            for key in ("profilkoordinatensystem", "profil_raster", "koordinatenraster"):
                if key in pl:
                    return pl[key]
            for key, addon in pl.items():
                if "raster" in key.lower() or "koordinat" in key.lower():
                    log(f"Koordinatenraster-Addon als Plugin-Key '{key}' erkannt.")
                    return addon
            try:
                if qgis.utils.loadPlugin("profilkoordinatensystem"):
                    addon = qgis.utils.plugins.get("profilkoordinatensystem")
                    if addon is not None:
                        return addon
            except Exception as lade_fehler:
                log(f"loadPlugin('profilkoordinatensystem') fehlgeschlagen: {lade_fehler}")
            log(f"Addon 'profilkoordinatensystem' nicht gefunden. Geladene Plugins: {sorted(pl.keys())}")
        except Exception as fehler:
            log(f"Addon-Erkennung fehlgeschlagen: {fehler}")
        return None

    def _raster_addon_vorhanden(self):
        return self._raster_addon() is not None

    def _raster_addon_starten(self):
        """Startet das Koordinatenraster-Addon (sein Dialog; Nutzer klickt selbst)."""
        addon = self._raster_addon()
        if addon is None:
            return False
        try:
            addon.run()
            log("Koordinatenraster-Addon 'profilkoordinatensystem' gestartet (Dialog vom Nutzer bedient).")
            return True
        except Exception as fehler:
            log(f"Addon-Start fehlgeschlagen: {fehler} -> Fallback auf eingebautes Raster.")
            return False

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
        log(f"Modus: {daten['modus']} | {len(daten['dateien'])} Profil(e) | Zielordner: {daten['zielordner']}")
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
        tafel_pfad = tafel_exportieren(layout, daten["zielordner"])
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
            ProfilQuelle, tafel_exportieren, naegel_exportieren,
            hinweis_exportieren, transf_punkt, spiegelachse_standard, _rand,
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

        # STANDARD: Luecke immer exakt 20 cm; X=0 am linkesten Punkt des linken Profils.
        xE = spiegelachse_standard(links, rechts, spiegeln_seite=seite)
        yE = links.ausdehnung().yMaximum()
        if seite == "keins":
            spiegeln = {}
            # rechts so verschieben, dass Luecke 20 cm: rechts.left_t = links.right_t + 0.2
            dx_links = 0.0
            dx_rechts = (links.ausdehnung().xMaximum() - rechts.ausdehnung().xMinimum()) + 0.20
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
            f"raster={erg['koordinatenraster']} naegel={erg['naegel']} hinweis={erg['hinweis']}"
        )

        zuordnungen = [(links, dx_links, 0.0), (rechts, dx_rechts, 0.0)]
        # Kreuzschnitt: NIEMALS ein Quell-Koordinatenraster mitimportieren.
        # Raster kommt vom Addon 'profilkoordinatensystem' (Nutzer klickt durch);
        # Fallback nur wenn Addon fehlt: eingebautes Raster.
        addon = self._raster_addon() if erg["koordinatenraster"] else None
        tafel_pfad = tafel_exportieren(
            zuordnungen, daten["zielordner"], spiegeln=spiegeln, x_null=None,
            koordinatenraster=erg["koordinatenraster"] and addon is None,
            raster_ueberspringen=True,
        )
        self._tafel_oeffnen(tafel_pfad)
        if erg["koordinatenraster"]:
            if addon is not None:
                if not self._raster_addon_starten():
                    log("Koordinatenraster: Addon-Start fehlgeschlagen -> eingebautes Raster als Fallback.")
            else:
                log("Koordinatenraster: Addon nicht gefunden -> eingebautes Raster verwendet.")

        quell_pfade = links.quell_pfade() + rechts.quell_pfade()

        if erg["naegel"]:
            naegel = []
            for prof, dx_p, label_start, label_end in ((links, dx_links, "A", "B"), (rechts, dx_rechts, "C", "D")):
                g = prof.profil_linie()
                if g is None:
                    continue
                pl = g.asMultiPolyline()[0] if g.isMultipart() else g.asPolyline()
                sx = spiegeln.get(prof.name)
                for punkt, label in ((pl[0], label_start), (pl[-1], label_end)):
                    naegel.append((
                        transf_punkt(punkt.x(), sx, dx_p),
                        punkt.y(),
                        label,
                    ))
            if xE is not None:
                naegel.append((transf_punkt(xE, None, dx_total), yE, "E"))
            naegel_exportieren(naegel, daten["zielordner"], quell_pfade)

        if erg["hinweis"] and spiegeln:
            gespiegelt = next(iter(spiegeln))
            e = links.ausdehnung()
            hinweis_exportieren(
                f"Profil {gespiegelt} gespiegelt um x = {xE:.3f} m",
                transf_punkt(e.xMinimum(), spiegeln.get(gespiegelt), dx_links),
                e.yMaximum(),
                daten["zielordner"],
                quell_pfade,
            )

        QMessageBox.information(
            self.iface.mainWindow(),
            "ProfilTafellayout",
            f"Kreuzschnitt erstellt:\n{tafel_pfad}\n\n"
            + (f"Spiegelachse x_E = {xE:.3f}, Luecke = 20 cm.\n" if xE is not None else "Kein Profil gespiegelt, Luecke = 20 cm.\n")
            + f"X = 0 am linken Profil ({daten['dateien'][erg['links']]})."
            + (f"\nGespegelt: {', '.join(spiegeln)}" if spiegeln else "")
        )
