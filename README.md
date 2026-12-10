# ProfilTafellayout (QGIS-Plugin)

QGIS-Plugin (Python/PyQGIS, Ziel-QGIS 3.44.12, Windows, Qt6/PyQt6), das mehrere
Profil-Projekte (.qgz, EPSG:25832; X = Meter ab Profilanfang, Y = Hoehe m NHN)
zu einer Auswertungs-Tafel kombiniert.

## Modi

- **Nebeneinander**: frei waehlbares Grid (Zeilen/Spalten), jede Zelle = ein Profil
  oder "Leer"; Profile werden nur verschoben (nie gedreht), gleiche Hoehe pro Zeile.
- **Kreuzschnitt**: genau zwei Profile A/B, Schnittpunkt E (auto/Klick/X-Y),
  Plausi-Check, optionale Spiegelung um x = x_E, X = 0 in E.

## Sicherheit

Originale (.qgz/.shp/.vrt) werden nie veraendert. Ausgabe nur als NEUE Dateien
(`<Name>_layout.shp` / `<Name>_layout.vrt` + `Tafel.qgz`) im gewaehlten Zielordner.

## Installation

Ordner `plugin/profiltafellayout` zippen und in das QGIS-Plugin-Verzeichnis kopieren
(Windows: `C:\Users\<NUTZER>\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\`),
QGIS neu starten, Plugin im Plugin-Manager aktivieren. Aufruf:
**Erweiterungen -> ProfilTafellayout -> "Tafel erstellen ..."**.
