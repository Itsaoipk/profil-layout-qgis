"""Ablauf-Steuerung: Dialog 1 -> Modus-Dialog -> Engine."""

from qgis.PyQt.QtWidgets import QMessageBox

from .dialog_eingabe import DialogEingabe, MODUS_NEBENEINANDER, MODUS_KREUZSCHNITT
from .protokoll import protokoll_einrichten, log


class Ablauf:

    def __init__(self, iface):
        self.iface = iface
        self._dialog = None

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
            hinweis_exportieren, transf_punkt, spiegelachse_standard,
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
        a = profile[erg["a"]]
        b = profile[erg["b"]]
        # STANDARD-Regel: Profil B wird immer gespiegelt; Luecke = exakt 20 cm.
        # X = 0 am linkesten Punkt des LINKEN Profils (wie beim Orthobild-Import:
        # linkes Profil bleibt 1:1, dx=0). Reihenfolge je ausgehobenem Feld waehlbar.
        ba_links = erg.get("ba_links", False)
        xE = spiegelachse_standard(a, b, ba_links=ba_links)
        yE = a.ausdehnung().yMaximum()
        spiegeln = {b.name: xE}
        if ba_links:
            # gespiegeltes B links: X=0 an seiner linken Kante -> dx = rechtsB - 2*xE
            rb = b.ausdehnung().xMaximum()
            dx = rb - 2.0 * xE
        else:
            dx = 0.0  # A links 1:1 (X=0 am Profilanfang wie im Quellprojekt)
        x_null = None
        log(
            f"Kreuzschnitt: A={daten['dateien'][erg['a']]} B={daten['dateien'][erg['b']]} "
            f"ba_links={ba_links} x_E={xE:.3f} dx={dx:.3f} spiegeln=B "
            f"raster={erg['koordinatenraster']} naegel={erg['naegel']} hinweis={erg['hinweis']}"
        )

        zuordnungen = [(a, dx, 0.0), (b, dx, 0.0)]
        tafel_pfad = tafel_exportieren(
            zuordnungen, daten["zielordner"], spiegeln=spiegeln, x_null=x_null,
            koordinatenraster=erg["koordinatenraster"],
        )

        dx_total = dx
        quell_pfade = a.quell_pfade() + b.quell_pfade()

        if erg["naegel"]:
            naegel = []
            for prof, label_start, label_end in ((a, "A", "B"), (b, "C", "D")):
                g = prof.profil_linie()
                if g is None:
                    continue
                pl = g.asMultiPolyline()[0] if g.isMultipart() else g.asPolyline()
                sx = spiegeln.get(prof.name)
                for punkt, label in ((pl[0], label_start), (pl[-1], label_end)):
                    naegel.append((
                        transf_punkt(punkt.x(), sx, dx_total),
                        punkt.y(),
                        label,
                    ))
            naegel.append((transf_punkt(xE, None, dx_total), yE, "E"))
            naegel_exportieren(naegel, daten["zielordner"], quell_pfade)

        if erg["hinweis"] and spiegeln:
            gespiegelt = next(iter(spiegeln))
            e = a.ausdehnung()
            hinweis_exportieren(
                f"Profil {gespiegelt} gespiegelt um x = {xE:.3f} m",
                transf_punkt(e.xMinimum(), spiegeln.get(gespiegelt), dx_total),
                e.yMaximum(),
                daten["zielordner"],
                quell_pfade,
            )

        QMessageBox.information(
            self.iface.mainWindow(),
            "ProfilTafellayout",
            f"Kreuzschnitt erstellt:\n{tafel_pfad}\n\nSchnittpunkt E: "
            f"X = {xE:.3f}, Y = {yE:.3f}"
            + f"\nX = 0 am linken Profil ({'BA gespiegelt links' if ba_links else 'A'})."
            + (f"\nGespegelt: {', '.join(spiegeln)}" if spiegeln else "")
        )
