# Kontext.md — ProfilTafellayout (Stand: v1.0.43)

QGIS-Plugin **ProfilTafellayout** (Python/PyQGIS, QGIS 3.44.12, Windows, Qt6/PyQt6) im privaten Repo `Itsaoipk/profil-layout-qgis`.
Kombiniert Profil-Projekte (.qgz, EPSG:25832; X = Meter ab Profilanfang, Y = Höhe m NHN) zu einer Auswertetafel ("Tafel").

## Aktueller Stand

- **Version:** 1.0.43 (Branch `vibe/profil-tafellayout-v1.0.43`)
- **Offene PRs (bitte in dieser Reihenfolge mergen):** #42 (v1.0.38), #43 (v1.0.39), #44 (v1.0.40), #45 (v1.0.41), #46 (v1.0.42), #47 (v1.0.43)
- **Danach installieren:** ZIP `releases/profiltafellayout-1.0.43.zip` → QGIS schließen → Plugin-Ordner inkl. `__pycache__` ersetzen → Neustart → Version 1.0.43 im Plugin-Manager prüfen
- **Letzte Nutzer-Tests:** Nebeneinander und Kreuzschnitt funktionieren („Hat alles geklappt“)

## Funktionsumfang

### Dialog 1 (Datei-Auswahl)
- Multi-Select .qgz-Dateien + Zielordner + **Dateiname** (Feld leer = Default `Tafel.qgz`, `.qgz` wird automatisch angehängt)
- Modus-Radio: **„Nebeneinander“** / **„Kreuzschnitt“**

### Nebeneinander
- Eine Reihe, pro Zelle ein Profil, automatischer Versatz (erstes Profil 1:1 mit dx=0, dy=0; weitere nur X-Verschiebung, **dy immer 0**)
- Jedes Profil behält sein **eigenes Koordinatenraster** aus der Quell-.qgz
- Nach dem Export: Tafel.qgz wird **automatisch geöffnet und auf volle Ausdehnung gezoomt**

### Kreuzschnitt
- Genau zwei Profile über Dropdowns: **„Profil links“ / „Profil rechts“ / „Profil spiegeln“** (das rechte = Standard / das linke / keins)
- **Lücke immer exakt 20 cm** (Spiegelachse 10 cm rechts des äußersten rechten Punktes des linken Profils)
- **X = 0 am äußersten linken Punkt des linken Profils** (linkes Profil bleibt 1:1)
- **Kein Koordinatenraster importieren** (`raster_ueberspringen=True`), kein eigenes Raster zeichnen — Achsen zeichnet der Nutzer manuell mit dem Addon `profilkoordinatensystem`
- Layerbaum gruppiert pro Profil (Gruppenname = Profilname), innerhalb von oben nach unten: **Punkt-Layer → Ortho-Raster → Shapes**
- Optionen „Koordinatenraster zeichnen“, „Profilnägel“, „Spiegelhinweis“ wurden entfernt (v1.0.38)

## Harte Sicherheitsregeln (nie verletzen)

- Original-.qgz werden **niemals verändert**; eigenes `QgsProject` pro .qgz; Vektoren werden geklont + `readOnly`
- Nur **neue Dateien** im Zielordner; Guard wenn Zielordner == Quellordner
- VRT-Export = **byte-identische Kopie des originalen VRT-XML**, nur `<GeoTransform>` wird gepatcht
  (Shift: `gt[0]+=dx`, `gt[3]+=dy`; Rotationsterme gt[2]/gt[4] bleiben; Spiegeln: `gt[0]=2·xE−gt[0]`, `gt[1]`/`gt[2]` negiert)
- Relative `SourceFilename` im VRT werden absolutiert; **nie** `gdal.Translate`/`outputBounds`

## Wichtige technische Entscheidungen / Pitfalls (QGIS 3.44 / Qt6)

- Scoped Enums: `Qgis.WkbType.LineString`, `Qgis.GeometryType.Line`, `QVariant.Type.String` (mit Fallbacks im Code)
- `QgsRectangle.combineExtentWith()` liefert None → `_kombiniere()`
- `exportNamedStyle(str)` geht in 3.44 nicht → `QgsMapLayerStyle.readFromLayer` + `xmlData()`
- `QgsVectorLayerExporter` unzuverlässig → `QgsVectorFileWriter.writeAsVectorFormatV3`
- `QgsAffineTransform` → `QTransform`; `fromPolyline` braucht `QgsPoint`; `createMemoryLayer` arg3 = `Qgis.WkbType.LineString`
- **Raster-Wahrheit:** Die eigene Quelldatei des Layers gewinnt; Datei-GeoTransform (alle 6 Werte inkl. Rotation, via gdal) ist maßgeblich für den Export. Pfadauflösung: Projekt-Home (`projekt.homePath()`) zuerst, dann qgz-Verzeichnis, dann Parents; Kandidaten per gespeichertem Layer-Extent im .qgz verifiziert (`_qgz_gespeicherte_extents`, `_gt_bbox`)
- VRT-Export (v1.0.25, „Halleluja“-Fix): byte-identische Kopie des eigenen Source-VRT mit nur gepatchtem GeoTransform → Orthobild und Passpunkte liegen exakt deckungsgleich
- Namenskonvention: `_AB`/`_BA` richtungsabhängig; zusammengesetztes Profil = **`_gesamt`** (z. B. `Pr_3_AB_BA_gesamt`)

## Test-Harness (Sandbox)

- `/tmp/rt/` — stub-qgis-Module + Geometrie-Tests (`t13x.py`), `python3 /tmp/rt/tNNN.py`
- ZIP-Bau: `releases/profiltafellayout-<ver>.zip` (Plugin-Ordner an ZIP-Wurzel, ohne `__pycache__`)
- `python3 -m py_compile plugin/profiltafellayout/*.py`
- Nutzer-Logs/Screenshots unter `/mnt/vibefs/uploads/<msg-id>/...` sind aus der Sandbox lesbar

## Dateien (plugin/profiltafellayout/)

- `__init__.py`, `metadata.txt` (version=1.0.43), `profil_tafellayout_plugin.py` (Menü + Toolbar-Icon), `icon.svg`
- `ablauf.py` — Flow; `_tafel_oeffnen()` (Auto-Open + zoomToFullExtent in beiden Modi); `_kreuzschnitt` mit Dropdowns + `spiegelachse_standard`
- `dialog_eingabe.py` — Dateien/Zielordner/Dateiname/Modus
- `dialog_nebeneinander.py`, `dialog_kreuzschnitt.py`
- `tafel_logik.py` — Kern (ProfilQuelle, VRT-Schreiben, SHP-Export, Styles, Gruppen, Spiegelachse, Guards)
- `protokoll.py` — QgsMessageLog + Logdatei `profiltafellayout_<timestamp>.log` im Zielordner
- `kartenwerkzeug.py`

## Offene Fragen / nicht umgesetzt

- **Manueller Zusatz-Versatz im Kreuzschnitt (AE+EB-Workflow)** — vom Nutzer zurückgestellt („wir stellen das zurück“). Idee war ein Spinbox „zusätzlich verschieben um [m]“; unklar war, welches Profil verschoben wird und wie der Wert interpretiert wird. **Zurzeit nicht geplant.** Manuelle Alternative in QGIS: QAD/Move-Feature für Vektoren, GeoTransform-Edit fürs VRT.
- Automatisches Voreinstellen des „Spiegeln“-Dropdowns anhand des Dateinamens (`_BA`/`_gesamt`) — nur Idee, nicht gewünscht/requested.
- Auto-Start des Addons `profilkoordinatensystem` nach Kreuzschnitt — versucht (v1.0.34), auf Nutzerwunsch wieder entfernt (v1.0.35), da unzuverlässig.

## Abschluss dieser Arbeitsrunde (15.12.2026)

- Dieser Thread wird geschlossen. **Nächster Schritt des Nutzers:** PRs in Reihenfolge mergen **#42 → #43 → #44 → #45 → #46 → #47**, dann ZIP `releases/profiltafellayout-1.0.43.zip` installieren (QGIS zu → Ordner inkl. `__pycache__` ersetzen → Neustart → Version 1.0.43 prüfen). Danach im Log/Screenshot verifizieren, dass Nebeneinander + Kreuzschnitt weiterhin sauber laufen.
- **Zurückgestellte Themen für einen neuen Arbeitskreis:**
  1. **profilkoordinatensystem** (Repo `Itsaoipk/profil-koordinatenraster-qgis`): Im Dialog „Koordinatenraster anpassen“ den oberen **Pfeil-Block** (↑↓←→, „1 Klick = 1 cm“) entfernen, nur die unteren **Zahlenfelder** (Rahmen links/rechts/unten/oben) behalten. Hinweis: Repo ist von der Sandbox aus nicht erreichbar (API 404) — Code wird im neuen Thread per Paste geliefert.
  2. Manueller Kreuzschnitt-Versatz (siehe oben) — zurückgestellt.
  3. Prüfbericht Phase 4–5 (Darstellung/Stabilität: Labeling, Speicher, Lebenszyklus-Tests) — noch offen, niedrige Priorität.

