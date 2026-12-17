# KONTEXT.md — profil-layout-qgis

## SESSION-HANDOVER (Dez 2026)

**Kreuzschnitt mit wahren Nagel-Abständen (PR #48-#52, #50 gemerged):**
- `naegel_anker(profil)` (tafel_logik.py) liest aus dem „Profilnägel“-Layer der Einzelprofil-.qgz: Mittelwert OrgX **und** OrgY, lokale x-Position, Nagel-Buchstabe (min = alphabetisch früher). Symbolik/Beschriftung kommen unverändert aus der .qgz.
- Kreuzschnitt (ablauf.py): Spiegelung **um den eigenen Nagel** (`spiegeln={name: loc}` — Nagel bleibt stehen, Ortho spiegelt via `_gt_shift` um dieselbe Achse), dann Translation: Nagel A links auf x=0, Nagel B rechts auf x=`math.hypot(ΔOrgX, ΔOrgY)`. 20-cm-Regel nur als Fallback, wenn ein Profil keine Nägel mit OrgX hat. „Alphabetisch früherer Buchstabe = linker Nagel“ wird als ACHTUNG geloggt.
- PR #52 (2D-hypot statt nur OrgX) zuletzt offen — vor Push PR-Status checken!
- PR #51 (veralteter Lücke-Ansatz) wurde geschlossen (Konflikt, überholt durch #50).

**Prozess-Regel:** Vor jedem Push `gh pr list --state open` prüfen — PRs wurden mehrfach vor dem letzten Fix-Commit gemerged; dann neuen Branch von `main` + Cherry-Pick + neuer PR.

**Nächster Schritt:** Variante testen: gespiegeltes Profil 4BA rechts, AB mit nur A-Nagel (Fallback 20 cm bei nägellosem Profil).

**QGIS-Pitfalls:** Label-Enums versionssicher (`Qgis.LabelMultiLineAlignment` vs `QgsPalLayerSettings.MultilineLeft`), Label-Offset-y negativ = nach oben (Bildschirmkoordinaten), `round()` statt `format_number` (Punkt statt Komma), HTML-Labels nicht rendern.
