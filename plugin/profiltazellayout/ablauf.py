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
        from .dialog_nebeneinander import DialogNebeneinander
        from .tafel_logik import ProfilQuelle, berechne_layout_nebeneinander, tafel_exportieren

        dialog = DialogNebeneinander(daten["dateien"], self.iface.mainWindow())
        if not dialog.exec():
            return
        erg = dialog.ergebnis()

        profile = [ProfilQuelle(p) for p in daten["dateien"]]
        layout = berechne_layout_nebeneinander(
            profile, erg["zellen"], erg["reihen"], erg["spalten"], erg["versatz"]
        )
        tafel_pfad = tafel_exportieren(layout, daten["zielordner"])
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
            hinweis_exportieren, transf_punkt,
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
        xE, yE = erg["punkt_e"]

        spiegeln = {}
        if erg["spiegeln"] == "A":
            spiegeln[a.name] = xE
        elif erg["spiegeln"] == "B":
            spiegeln[b.name] = xE
        x_null = xE if erg["x_null"] else None

        zuordnungen = [(a, 0.0, 0.0), (b, 0.0, 0.0)]
        tafel_pfad = tafel_exportieren(
            zuordnungen, daten["zielordner"], spiegeln=spiegeln, x_null=x_null
        )

        dx_total = -x_null if x_null is not None else 0.0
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
            + ("\nX = 0 in E." if x_null is not None else "")
            + (f"\nGespegelt: {', '.join(spiegeln)}" if spiegeln else "")
        )
