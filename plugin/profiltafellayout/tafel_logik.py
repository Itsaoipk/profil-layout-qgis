"""Kernlogik ProfilTafellayout.

Sicherheitsregeln (hart):
- Originale (.qgz/.shp/.vrt) werden NIEMALS veraendert.
- Jedes .qgz wird ueber ein EIGENES QgsProject gelesen; Vektorlayer werden
  geklont (neue UUID) und sofort setReadOnly(True).
- Vektor-Verschiebung/Spiegelung passiert nur auf frischen Memory-Kopien.
- Raster: nie bestehende VRTs patchen, nur NEUE VRT-XML schreiben
  (SourceFilename absolut, SRS hart EPSG:25832, GeoTransform direkt).
- Guard: Exception, wenn Exportziel == Original-Quelle.
"""

import math
import os
from xml.sax.saxutils import escape

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QTransform, QColor
from qgis.core import (
    QgsProject, QgsVectorLayer, QgsRasterLayer, QgsMemoryProviderUtils,
    QgsFeature, QgsGeometry, QgsCoordinateReferenceSystem, QgsRectangle,
    QgsVectorLayerExporter, QgsWkbTypes, QgsVectorFileWriter,
    QgsCoordinateTransformContext, QgsCoordinateTransform,
    QgsFields, QgsField, QgsPointXY, QgsPoint, QgsPalLayerSettings,
    QgsVectorLayerSimpleLabeling, QgsMapLayerStyle,
)

# API-Audit QGIS 3.44 (Qt6): Enums sind scoped.
# PyQt6: QVariant.String existiert nicht -> QVariant.Type.String.
# 3.44: QgsGeometry.type() liefert Qgis.GeometryType, wkbType() liefert Qgis.WkbType.
_QV_STRING = getattr(QVariant, "String", None)
if _QV_STRING is None:
    _QV_STRING = getattr(getattr(QVariant, "Type", None), "String", None)
if _QV_STRING is None:
    from qgis.PyQt.QtCore import QMetaType
    _QV_STRING = QMetaType.Type.QString
try:
    from qgis.core import Qgis
    _GEOMETRY_LINE = Qgis.GeometryType.Line
    _WKB_POINT = Qgis.WkbType.Point
    _WKB_LINESTRING = Qgis.WkbType.LineString
except (ImportError, AttributeError):
    _GEOMETRY_LINE = QgsWkbTypes.LineGeometry
    _WKB_POINT = QgsWkbTypes.Point
    _WKB_LINESTRING = getattr(QgsWkbTypes, "LineString", getattr(QgsWkbTypes, "Line", 2))

from .protokoll import log

EPSG = "EPSG:25832"
SHP_SIDECARS = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qml", ".qix")

# QGIS 3.44 (Qt6): Enum ist scoped (QgsVectorLayerExporter.ExportError.Success),
# der alte Direktzugriff QgsVectorLayerExporter.Success existiert nicht mehr.
_EXPORT_SUCCESS = getattr(
    getattr(QgsVectorLayerExporter, "ExportError", QgsVectorLayerExporter),
    "Success",
    0,
)
# QGIS 3.44: writeAsVectorFormatV3 liefert (WriterError, str); Enums scoped.
_WRITER_NO_ERROR = getattr(
    getattr(QgsVectorFileWriter, "WriterError", QgsVectorFileWriter),
    "NoError",
    0,
)
_CREATE_OR_OVERWRITE = getattr(
    getattr(QgsVectorFileWriter, "ActionOnExistingFile", None),
    "CreateOrOverwriteFile",
    getattr(QgsVectorFileWriter, "CreateOrOverwriteFile", None),
)


def _dateiname_sauber(name):
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, "_")
    return name.strip() or "layer"

try:
    from osgeo import gdal
except ImportError:
    gdal = None


def guard_ziel_vs_quelle(ziel_pfad, quell_pfade):
    ziel = os.path.realpath(ziel_pfad)
    for quelle in quell_pfade:
        if ziel == os.path.realpath(quelle):
            raise Exception(
                "SICHERHEIT: Exportziel darf nicht der Original-Quelle "
                f"entsprechen: {ziel}"
            )


def guard_zielordner_vs_quellen(zielordner, quell_pfade):
    """Dir-level Guard: Der Zielordner darf keinem Verzeichnis einer
    Originaldatei entsprechen (sonst droht Ueberschreiben von Originalen)."""
    ziel = os.path.realpath(zielordner)
    for quelle in quell_pfade:
        quell_dir = os.path.realpath(os.path.dirname(os.path.realpath(quelle)))
        if ziel == quell_dir:
            raise Exception(
                "SICHERHEIT: Zielordner enthaelt Originaldateien "
                f"({quelle}) - Export abgebrochen, Originale bleiben "
                f"unveraendert: {ziel}"
            )


def _finde_datei_smart(basename, start_dir, max_ebenen=2, max_eintraege=5000):
    """Sucht eine Datei per Basename: direkt im Startverzeichnis, dann rekursiv
    im Startverzeichnis und bis max_ebenen Eltern (auf max_eintraege begrenzt)."""
    if not basename:
        return None
    start_dir = os.path.abspath(start_dir)
    cand = os.path.join(start_dir, basename)
    if os.path.exists(cand):
        return cand
    zaehler = 0
    verzeichnis = start_dir
    for _ in range(max_ebenen + 1):
        for wurzel, _dirs, dateien in os.walk(verzeichnis):
            zaehler += len(dateien)
            if zaehler > max_eintraege:
                return None
            if basename in dateien:
                return os.path.join(wurzel, basename)
        parent = os.path.dirname(verzeichnis)
        if parent == verzeichnis:
            break
        verzeichnis = parent
    return None


def _finde_dateien_smart(basename, start_dir, max_ebenen=2, max_eintraege=5000, max_treffer=10):
    """ALLE Dateien mit diesem Basename (direkt, dann rekursiv hoch), capped."""
    if not basename:
        return []
    start_dir = os.path.abspath(start_dir)
    cand = os.path.join(start_dir, basename)
    treffer = [cand] if os.path.exists(cand) else []
    zaehler = 0
    verzeichnis = start_dir
    for _ in range(max_ebenen + 1):
        for wurzel, _dirs, dateien in os.walk(verzeichnis):
            zaehler += len(dateien)
            if zaehler > max_eintraege:
                return treffer
            if basename in dateien:
                treffer.append(os.path.join(wurzel, basename))
                if len(treffer) >= max_treffer:
                    return treffer
        parent = os.path.dirname(verzeichnis)
        if parent == verzeichnis:
            break
        verzeichnis = parent
    return treffer


def _qgz_gespeicherte_extents(qgz_pfad):
    """Im .qgz gespeicherte Layer-Extents (zip -> .qgs XML), Key = Layername."""
    import zipfile
    import xml.etree.ElementTree as ET
    ext = {}
    try:
        with zipfile.ZipFile(qgz_pfad) as z:
            qgs = [n for n in z.namelist() if n.endswith(".qgs")][0]
            root = ET.fromstring(z.read(qgs))
        for ml in root.iter("maplayer"):
            if (ml.get("type") or "") != "raster":
                continue
            name = ml.findtext("layername") or ""
            e = ml.find("extent")
            if e is not None:
                try:
                    ext[name] = (
                        float(e.findtext("xmin")), float(e.findtext("ymin")),
                        float(e.findtext("xmax")), float(e.findtext("ymax")),
                    )
                except (TypeError, ValueError):
                    pass
    except Exception as fehler:
        log(f"  .qgz-Extents nicht lesbar: {fehler}")
    return ext


def _gt_bbox(gt, breite, hoehe):
    """Bounding Box einer (ggf. rotierten) GeoTransform."""
    ulx, pw, rx, uly, ry, ph = gt
    pts = [
        (ulx, uly),
        (ulx + breite * pw, uly + breite * ry),
        (ulx + hoehe * rx, uly + hoehe * ph),
        (ulx + breite * pw + hoehe * rx, uly + breite * ry + hoehe * ph),
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def raster_quelle_abs(qgz_pfad, layer, home=None):
    """Rasterquelle absolut aufloesen.

    WICHTIG fuer Vektor/Raster-Konsistenz: bevorzugt wird die EIGENE Quelldatei
    des Layers (exakt die Pixel, die QGIS im Projekt anzeigt). Relative Pfade
    werden wie QGIS aufgeloest: erst Projekt-Home (homePath), dann .qgz-Ordner,
    dann dessen Eltern. <basis>_profil.vrt wird nur als Fallback genutzt, wenn die
    Layer-Quelle nicht existiert \u2014 eine abweichende Georeferenz des
    _profil.vrt wuerde Punkte/Koordinatenraster gegen das Orthobild verschieben.
    """
    roh = layer.source().split("|")[0].replace("/", os.sep).replace("\\", os.sep)
    bases = []
    if home:
        bases.append(os.path.abspath(home))
    qgz_dir = os.path.dirname(os.path.abspath(qgz_pfad))
    bases.append(qgz_dir)
    bases.append(os.path.dirname(qgz_dir))
    quelle = roh
    if not os.path.isabs(quelle):
        for basis in bases:
            cand = os.path.normpath(os.path.join(basis, quelle))
            if os.path.exists(cand):
                quelle = cand
                break
        else:
            quelle = os.path.normpath(os.path.join(qgz_dir, quelle))
    quelle = os.path.abspath(quelle)
    if os.path.exists(quelle):
        log(f"  Raster-Quelle (Layer selbst): {quelle}")
        return quelle
    log(f"  Raster-Quelle fehlt, suche Fallback: {quelle}")
    start = os.path.abspath(home) if home else os.path.dirname(os.path.abspath(qgz_pfad))
    kandidaten = _finde_dateien_smart(
        os.path.basename(quelle), start
    )
    if kandidaten:
        # Kandidaten mit abweichender Georeferenz ausschliessen: gespeicherten
        # Layer-Extent aus der .qgz mit Datei-GT-BBox vergleichen.
        gespeichert = _qgz_gespeicherte_extents(qgz_pfad).get(layer.name())
        beste = None
        beste_diff = None
        for cand in kandidaten:
            try:
                info = gdal_raster_info(cand)
                bbox = _gt_bbox(info["geotransform"], info["breite"], info["hoehe"])
            except Exception as fehler:
                log(f"  Kandidat nicht lesbar ({cand}): {fehler}")
                continue
            diff = None
            if gespeichert:
                sx0, sy0, sx1, sy1 = gespeichert
                diff = max(
                    abs(bbox[0] - sx0), abs(bbox[1] - sy0),
                    abs(bbox[2] - sx1), abs(bbox[3] - sy1),
                )
            log(
                f"  Fallback-Kandidat: {cand} bbox=({bbox[0]:.4f}, {bbox[1]:.4f}, "
                f"{bbox[2]:.4f}, {bbox[3]:.4f}) diff_zum_qgz_extent="
                + (f"{diff:.4f} m" if diff is not None else "n/a")
            )
            if gespeichert is None:
                if beste is None:
                    beste, beste_diff = cand, None
            elif diff is not None and (beste_diff is None or diff < beste_diff):
                beste, beste_diff = cand, diff
        if beste is None and kandidaten:
            beste = kandidaten[0]
        if beste is not None:
            if gespeichert is not None and beste_diff is not None and beste_diff > 0.5:
                log(f"  WARNUNG: bester Fallback weicht {beste_diff:.3f} m vom gespeicherten Extent ab!")
            log(f"  Raster per Basename-Suche gefunden: {quelle} -> {beste}")
            return beste
    basis, ext = os.path.splitext(quelle)
    if ext.lower() in (".tif", ".tiff"):
        vrt_gefunden = _finde_datei_smart(
            os.path.basename(basis) + "_profil.vrt", os.path.dirname(qgz_pfad)
        )
        if vrt_gefunden:
            log(f"  _profil.vrt als Fallback gefunden: {vrt_gefunden}")
            return os.path.abspath(vrt_gefunden)
    return quelle


def gdal_raster_info(raster_pfad):
    if gdal is None:
        raise Exception("osgeo.gdal nicht verfuegbar - Raster-Info unmoeglich.")
    ds = gdal.Open(raster_pfad)
    if ds is None:
        raise Exception(f"Raster nicht lesbar: {raster_pfad}")
    info = {
        "pfad": os.path.abspath(raster_pfad),
        "geotransform": ds.GetGeoTransform(),
        "breite": ds.RasterXSize,
        "hoehe": ds.RasterYSize,
        "baender": [],
    }
    for i in range(1, ds.RasterCount + 1):
        band = ds.GetRasterBand(i)
        info["baender"].append({
            "datentyp": gdal.GetDataTypeName(band.DataType),
            "farbinterp": band.GetColorInterpretation(),
        })
    info["sichtbar"] = _sichtbarer_bereich(ds)
    ds = None
    return info


def _sichtbarer_bereich(ds):
    """Bounding Box der nicht-transparenten Pixel (Alpha-Band bzw. Mask-Band).

    Ortho-VRTs haben oft einen transparenten nodata-Rand — der sichtbare
    Bildumriss liegt dann innerhalb der Datei-Geotransform. Rueckgabe:
    (xOff, yOff, breite, hoehe) oder None.
    """
    try:
        import numpy as np
    except ImportError:
        return None
    arr = None
    for i in range(1, ds.RasterCount + 1):
        band = ds.GetRasterBand(i)
        if band.GetColorInterpretation() == 6:  # Alpha
            arr = band.ReadAsArray()
            break
    if arr is None:
        arr = ds.GetRasterBand(1).GetMaskBand().ReadAsArray()
    if arr is None:
        return None
    mask = arr > 0
    if not mask.any():
        return None
    ys, xs = np.nonzero(mask)
    x0, y0 = int(xs.min()), int(ys.min())
    w = int(xs.max()) - x0 + 1
    h = int(ys.max()) - y0 + 1
    log(f"  sichtbarer Bereich (Alpha/Maske): xOff={x0} yOff={y0} {w}x{h} von {ds.RasterXSize}x{ds.RasterYSize}")
    return (x0, y0, w, h)


def _kombiniere(a, b):
    """Kombiniert zwei Rechtecke per min/max.

    WICHTIG: QgsRectangle.combineExtentWith() liefert in den QGIS-3.44-Bindings
    None zurueck - der Rueckgabewert darf nicht verwendet werden.
    """
    return QgsRectangle(
        min(a.xMinimum(), b.xMinimum()),
        min(a.yMinimum(), b.yMinimum()),
        max(a.xMaximum(), b.xMaximum()),
        max(a.yMaximum(), b.yMaximum()),
    )


def _rect_gueltig(e):
    """Robuste Pruefung: Ausdehnung nutzbar, wenn alle Koordinaten endlich sind
    UND sie Ausdehnung hat ODER nicht null ist (isNull-Semantik hat sich zwischen
    QGIS-Versionen geaendert)."""
    if e is None:
        return False
    try:
        vals = (e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum())
        if not all(math.isfinite(v) for v in vals):
            return False
        if e.width() > 0.0 or e.height() > 0.0:
            return True
    except AttributeError:
        pass
    try:
        return not e.isNull()
    except AttributeError:
        return True


def _layer_extent(layer):
    """Extent des Layers; Fallback: Ausdehnung aus den Feature-Geometrien."""
    e = layer.extent()
    if _rect_gueltig(e):
        return e
    rect = None
    for f in layer.getFeatures():
        g = f.geometry()
        if g is not None and not g.isNull():
            b = g.boundingBox()
            rect = b if rect is None else _kombiniere(rect, b)
    return rect


class ProfilQuelle:
    """Ein .qgz, ueber eigenes QgsProject geladen; Layer nur geklont/gelesen."""

    def __init__(self, pfad):
        self.pfad = os.path.abspath(pfad)
        self.name = os.path.splitext(os.path.basename(self.pfad))[0]
        self.projekt = QgsProject()
        if not self.projekt.read(self.pfad):
            raise Exception(f"Projekt nicht lesbar: {self.pfad}")
        self.projekt.setCrs(QgsCoordinateReferenceSystem(EPSG))
        self.raster_gruppen_namen = self._raster_gruppen_namen()
        self.vektor_layer = []
        self.raster = None
        self.raster_layer = None
        self.alle_quellen = [self.pfad]  # qgz + alle Layer-Quelldateien ( fuer Guard )
        self._laden()

    def _raster_gruppen_namen(self):
        """Namen aller Layer, die in einer Gruppe 'Koordinatenraster ...' liegen."""
        namen = set()
        try:
            root = self.projekt.layerTreeRoot()

            def walk(node, in_raster):
                n = (node.name() or "").lower()
                in_raster = in_raster or n.startswith("koordinatenraster")
                layer = node.layer() if hasattr(node, "layer") else None
                if layer is not None and in_raster:
                    namen.add(layer.name())
                for ch in node.children():
                    walk(ch, in_raster)

            walk(root, False)
        except Exception as fehler:
            log(f"  Raster-Gruppen nicht ermittelbar: {fehler}")
        return namen

    def _crs_pruefen(self, layer):
        """Variante A (Pruefbericht): kontrollierter Abbruch, wenn ein Layer ein
        anderes gueltiges CRS als EPSG:25832 hat - nie still vermischen."""
        crs = layer.crs()
        if crs is not None and crs.isValid():
            if (crs.authid() or "").upper() != EPSG:
                raise Exception(
                    f"CRS-Fehler: Layer '{layer.name()}' im Profil '{self.name}' hat "
                    f"{crs.authid()}, erwartet {EPSG}. Kontrollierter Abbruch - keine "
                    "Vermischung unterschiedlicher Koordinatensysteme."
                )
        else:
            log(f"  WARNUNG: CRS von Layer '{layer.name()}' nicht gueltig/ermittelbar - bitte manuell pruefen.")

    def _laden(self):
        home = None
        try:
            home = self.projekt.homePath() or None
        except Exception:
            home = None
        raster_kandidaten = []  # (clone, pfad, info oder None)
        for layer in self.projekt.mapLayers().values():
            src = layer.source().split("|")[0]
            if src:
                ap = os.path.abspath(src)
                if ap not in self.alle_quellen:
                    self.alle_quellen.append(ap)
            self._crs_pruefen(layer)
            if isinstance(layer, QgsVectorLayer):
                clone = layer.clone()
                clone.setReadOnly(True)
                self.vektor_layer.append(clone)
                log(
                    f"  Vektorlayer '{layer.name()}': valid={layer.isValid()} "
                    f"extent_null={clone.extent().isNull()} quelle={src}"
                )
            elif isinstance(layer, QgsRasterLayer):
                clone = layer.clone()
                pfad = raster_quelle_abs(self.pfad, layer, home=home)
                ap = os.path.abspath(pfad)
                if ap not in self.alle_quellen:
                    self.alle_quellen.append(ap)
                rcrs = layer.crs()
                log(
                    f"  Rasterlayer '{layer.name()}': valid={layer.isValid()} "
                    f"crs={rcrs.authid() if rcrs and rcrs.isValid() else '?'} "
                    f"quelle={pfad} exists={os.path.exists(pfad)}"
                )
                info = None
                if os.path.exists(pfad):
                    info = gdal_raster_info(pfad)
                    gt0 = info["geotransform"]
                    log(f"  DIAG2 Datei-GT '{os.path.basename(pfad)}': ulx={gt0[0]:.4f} pw={gt0[1]:.6f} uly={gt0[3]:.4f} ph={gt0[5]:.6f} size={info['breite']}x{info['hoehe']}")
                    # MASGEBLICH FUER DEN EXPORT ist die ORIGINAL Datei-GT (v1.0.25,
                    # vom Nutzer bestaetigt). gt_render (Provider-Extent) dient nur
                    # der DIAG-Ausgabe - wird niemals exportiert.
                    gt_render = gt0
                    try:
                        prov = clone.dataProvider()
                        px, py = prov.xSize(), prov.ySize()
                        pe = prov.extent()
                        le = clone.extent()
                        lw = clone.width()
                        lh = clone.height()
                        log(
                            f"  DIAG3 '{os.path.basename(pfad)}': provider {px}x{py}px "
                            f"extent=({pe.xMinimum():.4f}, {pe.yMinimum():.4f}, {pe.xMaximum():.4f}, {pe.yMaximum():.4f}) | "
                            f"layer {lw}x{lh}px extent=({le.xMinimum():.4f}, {le.yMinimum():.4f}, {le.xMaximum():.4f}, {le.yMaximum():.4f}) | "
                            f"datei {info['breite']}x{info['hoehe']} GT=({gt0[0]:.4f}, {gt0[1]:.6f}, 0, {gt0[3]:.4f}, 0, {gt0[5]:.6f})"
                        )
                        if _rect_gueltig(pe) and px > 0 and py > 0:
                            gt_render = (
                                pe.xMinimum(), pe.width() / px, 0.0,
                                pe.yMaximum(), 0.0, -pe.height() / py,
                            )
                        elif any(v != v for v in gt0):  # NaN in Datei-GT
                            if _rect_gueltig(le) and lw > 0 and lh > 0:
                                gt_render = (
                                    le.xMinimum(), le.width() / lw, 0.0,
                                    le.yMaximum(), 0.0, -le.height() / lh,
                                )
                    except Exception as diag_fehler:
                        log(f"  DIAG3 fehlgeschlagen: {diag_fehler}")
                    info["gt_render"] = gt_render
                    info["pfad"] = ap
                    if pfad.lower().endswith(".vrt"):
                        try:
                            with open(pfad, "r", encoding="utf-8", errors="replace") as fh:
                                kopf = fh.read(800).replace("\n", " ")
                            log(f"  DIAG3 VRT-XML-Kopf: {kopf}")
                        except Exception as diag_fehler:
                            log(f"  DIAG3 VRT-Kopf nicht lesbar: {diag_fehler}")
                    log(
                        f"  Raster-Georeferenz EXPORT = Datei-GT: ulx={gt0[0]:.4f} pw={gt0[1]:.6f} uly={gt0[3]:.4f} ph={gt0[5]:.6f} "
                        f"(gt_render nur DIAG: ulx={gt_render[0]:.4f} pw={gt_render[1]:.6f} uly={gt_render[3]:.4f} ph={gt_render[5]:.6f})"
                    )
                raster_kandidaten.append((clone, ap, info))
        # Mehrere Rasterlayer: deterministische Auswahl - bevorzugt Layer
        # AUSSERHALB der 'Koordinatenraster'-Gruppe, dann groesste Flaeche.
        if raster_kandidaten:
            for clone, ap, info in raster_kandidaten:
                log(f"  Raster-Kandidat: '{clone.name()}' quelle={ap} lesbar={info is not None}")
            gueltig = [k for k in raster_kandidaten if k[2] is not None]
            if gueltig:
                def _prio(k):
                    clone, ap, info = k
                    in_gruppe = 1 if clone.name() in self.raster_gruppen_namen else 0
                    bbox = _gt_bbox(info["geotransform"], info["breite"], info["hoehe"])
                    flaeche = max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])
                    return (in_gruppe, -flaeche)
                beste = sorted(gueltig, key=_prio)[0]
                self.raster_layer, self.raster = beste[0], beste[2]
                log(f"  Raster gewaehlt: '{self.raster_layer.name()}' ({self.raster['pfad']}) von {len(raster_kandidaten)} Kandidat(en)")
            else:
                self.raster_layer = raster_kandidaten[-1][0]
                self.raster = None
                log(f"  WARNUNG: kein Raster lesbar ({len(raster_kandidaten)} Kandidat(en)); Referenz: '{self.raster_layer.name()}'")
        log(
            f"Profil geladen: {self.name} ({len(self.vektor_layer)} Vektorlayer, "
            f"Raster: {self.raster['pfad'] if self.raster else 'nicht gefunden/lesbar'})"
        )

    def quell_pfade(self):
        """ALLE Originaldateien dieses Profils: .qgz + Vektor-Quelldateien +
        Raster-Quelldatei (fuer den Guard gegen Ueberschreiben)."""
        return list(self.alle_quellen)

    def ausdehnung(self):
        log(f"ausdehnung '{self.name}':")
        rect = None
        rect_vektor = None
        for layer in self.vektor_layer:
            e0 = layer.extent()
            e = _layer_extent(layer)
            log(
                f"  Vektor '{layer.name()}': extent="
                f"({e0.xMinimum():.3f}, {e0.yMinimum():.3f}, {e0.xMaximum():.3f}, {e0.yMaximum():.3f}) "
                f"isNull={e0.isNull()} gueltig={_rect_gueltig(e)}"
            )
            if _rect_gueltig(e):
                rect = e if rect is None else _kombiniere(rect, e)
                rect_vektor = e if rect_vektor is None else _kombiniere(rect_vektor, e)
        if rect_vektor is not None and self.raster_layer is not None:
            re_ = self.raster_layer.extent()
            if _rect_gueltig(re_):
                log(
                    f"  DIAG Quelle '{self.name}': Vektor-Extent "
                    f"({rect_vektor.xMinimum():.3f}, {rect_vektor.yMinimum():.3f}, "
                    f"{rect_vektor.xMaximum():.3f}, {rect_vektor.yMaximum():.3f}) vs Raster-Extent "
                    f"({re_.xMinimum():.3f}, {re_.yMinimum():.3f}, {re_.xMaximum():.3f}, {re_.yMaximum():.3f}) "
                    f"-> Offset dx={re_.xMinimum() - rect_vektor.xMinimum():.3f} "
                    f"dy={re_.yMaximum() - rect_vektor.yMaximum():.3f}"
                )
        if self.raster_layer is not None:
            e = self.raster_layer.extent()
            log(
                f"  Raster '{self.raster_layer.name()}': extent="
                f"({e.xMinimum():.3f}, {e.yMinimum():.3f}, {e.xMaximum():.3f}, {e.yMaximum():.3f}) "
                f"isNull={e.isNull()}"
            )
            if _rect_gueltig(e):
                rect = e if rect is None else _kombiniere(rect, e)
        if self.raster:
            ulx, pw, _rx, uly, _ry, ph = self.raster["geotransform"]
            w, h = self.raster["breite"], self.raster["hoehe"]
            r = QgsRectangle(ulx, uly + h * ph, ulx + w * pw, uly)
            rect = r if rect is None else _kombiniere(rect, r)
        if rect is not None:
            log(f"  -> Ausdehnung: ({rect.xMinimum():.3f}, {rect.yMinimum():.3f}, "
                f"{rect.xMaximum():.3f}, {rect.yMaximum():.3f})")
        if rect is None:
            details = "; ".join(
                f"'{l.name()}' (valid={l.isValid()}, extent_null={l.extent().isNull()})"
                for l in self.vektor_layer
            ) or "keine"
            raster_info = (
                f"'{self.raster_layer.name()}' (valid={self.raster_layer.isValid()}, "
                f"extent_null={self.raster_layer.extent().isNull()})"
                if self.raster_layer is not None else "keiner"
            )
            raise Exception(
                f"Profil hat keine Ausdehnung: {self.name} - keine Vektor- oder "
                f"Rasterdaten gefunden. Vektorlayer: {details}; Raster: {raster_info}. "
                f"Bitte .qgz und verknuepfte Dateien pruefen: {self.pfad}"
            )
        return rect

    def referenz_ausdehnung(self):
        """Referenz fuer die Hoehen-Ausrichtung (NHN-Ebene) je Profil:
        bevorzugt das Profil-Vektorlayer (Aufmass/Koordinatenraster), dann das
        Raster (Orthobild) per Layer-Extent, sonst Gesamtausdehnung.
        Achsenbeschriftungen duerfen die Ausrichtung nicht verziehen."""
        for layer in self.vektor_layer:
            n = layer.name().lower().replace("ß", "ss")
            if "aufmass" in n or "koordinatenraster" in n:
                e = _layer_extent(layer)
                if _rect_gueltig(e):
                    return e
        if self.raster_layer is not None:
            e = self.raster_layer.extent()
            if _rect_gueltig(e):
                return e
        return self.ausdehnung()

    def profil_linie(self):
        """Erste verfuegbare Linien-Geometrie aller Vektorlayer (fuer E-Auto)."""
        for layer in self.vektor_layer:
            for f in layer.getFeatures():
                g = f.geometry()
                if g is not None and not g.isNull() and g.type() == _GEOMETRY_LINE:
                    return g
        return None

    def memory_kopien(self, dx=0.0, dy=0.0, spiegeln_x=None):
        """Frische Memory-Kopien aller Vektorlayer, transformiert.

        Reihenfolge: erst Spiegelung x' = 2*x_E - x, dann Verschiebung.
        """
        for clone in self.vektor_layer:
            felder = clone.fields()
            mem = QgsMemoryProviderUtils.createMemoryLayer(
                clone.name(), felder, clone.wkbType(), clone.crs()
            )
            if not mem.isValid():
                raise Exception(f"Memory-Layer ungueltig: {clone.name()}")
            feats = []
            for f in clone.getFeatures():
                nf = QgsFeature(felder)
                nf.setAttributes(f.attributes())
                g = QgsGeometry(f.geometry())
                if not g.isNull():
                    if spiegeln_x is not None:
                        t = QTransform()
                        t.translate(2.0 * spiegeln_x, 0.0)
                        t.scale(-1.0, 1.0)
                        g.transform(t)
                    if dx != 0.0 or dy != 0.0:
                        g.translate(dx, dy)
                nf.setGeometry(g)
                feats.append(nf)
            res = mem.dataProvider().addFeatures(feats)
            ok = res[0] if isinstance(res, tuple) else bool(res)
            if not ok or mem.featureCount() != len(feats):
                raise Exception(
                    f"addFeatures/Featurezahl fehlerhaft bei Memory-Layer "
                    f"'{clone.name()}': {mem.featureCount()} statt {len(feats)}"
                )
            mem.updateExtents()
            yield mem


def _style_uebernehmen(clone, export_basis):
    """ Uebernimmt den Layer-Style (.qml) in die exportierte Datei.

    Reihenfolge:
    1) .qml-Sidecar neben der Quelldatei (egal welcher Typ, meist .shp) kopieren.
    2) QgsMapLayerStyle.readFromLayer + xmlData() - das ist die stabile
       QGIS-3.44-API (exportNamedStyle erwartet seit 3.44 ein QDomDocument,
       nicht mehr einen Pfad-String!).
    3) Fallbacks saveNamedStyle/exportNamedStyle, jeweils geloggt.
    """
    import shutil
    qml_ziel = export_basis + ".qml"
    src = clone.source().split("|")[0]
    qml_src = os.path.splitext(src)[0] + ".qml"
    if os.path.exists(qml_src):
        shutil.copyfile(qml_src, qml_ziel)
        log(f"  Style kopiert: {qml_src} -> {qml_ziel}")
        return
    try:
        from qgis.core import QgsMapLayerStyle
        style = QgsMapLayerStyle()
        style.readFromLayer(clone)
        xml = style.xmlData()
        if xml:
            with open(qml_ziel, "w", encoding="utf-8") as fh:
                fh.write(xml)
            log(f"  Style exportiert (QgsMapLayerStyle.xmlData): {qml_ziel}")
            return
    except Exception as fehler:
        log(f"  QgsMapLayerStyle fehlgeschlagen ({clone.name()}): {fehler}")
    for methode in ("saveNamedStyle", "exportNamedStyle"):
        try:
            getattr(clone, methode)(qml_ziel)
            if os.path.exists(qml_ziel):
                log(f"  Style exportiert ({methode}): {qml_ziel}")
                return
        except Exception as fehler:
            log(f"  {methode} fehlgeschlagen ({clone.name()}): {fehler}")
    log(f"  Style NICHT uebernommen ({clone.name()}): kein .qml-Sidecar und Export fehlgeschlagen")


def shp_exportieren(mem, pfad, crs):
    basis = os.path.splitext(pfad)[0]
    for ext in SHP_SIDECARS:
        sidecar = basis + ext
        if os.path.exists(sidecar):
            os.remove(sidecar)
    log(
        f"  Export SHP: {pfad} (mem valid={mem.isValid()} "
        f"features={mem.featureCount()} wkb={mem.wkbType()} crs={mem.crs().authid() if mem.crs() else '?'})"
    )
    # QGIS 3.44: dokumentierter Weg mit echtem SaveVectorOptions-Objekt.
    # WICHTIG: destCRS = Layer-eigenes CRS, damit NICHT reprojiziert wird
    # ("harte Gruppe": nur dx/dy-Verschiebung, keine Koordinatenveraenderung).
    dest_crs = mem.crs() if (mem.crs() and mem.crs().isValid()) else crs
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    options.fileEncoding = "UTF-8"
    options.destCRS = dest_crs
    if _CREATE_OR_OVERWRITE is not None:
        options.actionOnExistingFile = _CREATE_OR_OVERWRITE
    fehler, meldung = QgsVectorFileWriter.writeAsVectorFormatV3(
        mem, pfad, QgsCoordinateTransformContext(), options
    )[:2]
    if fehler != _WRITER_NO_ERROR:
        raise Exception(f"Shapefile-Export fehlgeschlagen ({fehler}): {meldung}")
    with open(basis + ".cpg", "w", encoding="utf-8") as fh:
        fh.write("UTF-8")
    return pfad


_FARBINTERP = {
    1: "Gray", 2: "Palette", 3: "Red", 4: "Green", 5: "Blue", 6: "Alpha",
}


def _source_filename_xml(ziel_vrt, quelle_abs):
    """<SourceFilename> mit relativem Pfad, wenn moeglich.

    relativeToVRT="1" + os.path.relpath, damit die VRT beim Verschieben des
    ganzen Ordnerbaums weiter funktioniert. Fallback auf absolut
    (relativeToVRT="0"), wenn relpath nicht moeglich ist (z. B. anderes
    Laufwerk unter Windows -> ValueError).
    """
    quelle_abs = os.path.abspath(quelle_abs)
    ziel_dir = os.path.dirname(os.path.abspath(ziel_vrt))
    try:
        rel = os.path.relpath(quelle_abs, ziel_dir)
        return f'<SourceFilename relativeToVRT="1">{escape(rel)}</SourceFilename>'
    except ValueError:
        return f'<SourceFilename relativeToVRT="0">{escape(quelle_abs)}</SourceFilename>'


def vrt_schreiben(ziel_vrt, raster_info, gt_neu, src_rect=None):
    """Schreibt NEUE VRT-XML (nur fuer Nicht-VRT-Quellen). gt_neu = vollstaendige
    6-Werte-GeoTransform (bereits vom Aufrufer verschoben/gespiegelt, inkl.
    Rotationstermen). src_rect = (xOff, yOff, w, h) im Quellbild."""
    if src_rect is not None:
        xoff, yoff, w, h = src_rect
    else:
        xoff = yoff = 0
        w = raster_info["breite"]
        h = raster_info["hoehe"]
    gt = ", ".join(repr(float(v)) for v in gt_neu)
    teile = [
        f'<VRTDataset rasterXSize="{w}" rasterYSize="{h}">',
        f"  <SRS>{EPSG}</SRS>",
        f"  <GeoTransform>{gt}</GeoTransform>",
    ]
    quelle = _source_filename_xml(ziel_vrt, raster_info["pfad"])
    for i, band in enumerate(raster_info["baender"], start=1):
        interp = _FARBINTERP.get(band["farbinterp"], "Undefined")
        teile.append(
            f'  <VRTRasterBand dataType="{band["datentyp"]}" band="{i}">'
        )
        teile.append(f"    <ColorInterp>{interp}</ColorInterp>")
        teile.append("    <SimpleSource>")
        teile.append(f"      {quelle}")
        teile.append(f"      <SourceBand>{i}</SourceBand>")
        teile.append(
            f'      <SrcRect xOff="{xoff}" yOff="{yoff}" xSize="{w}" ySize="{h}"/>'
        )
        teile.append(
            f'      <DstRect xOff="0" yOff="0" xSize="{w}" ySize="{h}"/>'
        )
        teile.append("    </SimpleSource>")
        teile.append("  </VRTRasterBand>")
    teile.append("</VRTDataset>")
    with open(ziel_vrt, "w", encoding="utf-8") as fh:
        fh.write("\n".join(teile) + "\n")
    return ziel_vrt


def _gt_shift(gt, dx, dy, spiegeln_x=None):
    """GeoTransform um (dx, dy) verschieben, optional vorher spiegeln x' = 2*xE - x.
    ALLE sechs Werte bleiben erhalten (inkl. Rotationsterme gt[2]/gt[4]);
    nur gt[0] und gt[3] werden geaendert - reine Translation, nie Drehung/Verzerrung."""
    g = [float(v) for v in gt]
    if spiegeln_x is not None:
        g[0] = 2.0 * spiegeln_x - g[0]
        g[1] = -g[1]
        g[2] = -g[2]
    g[0] += dx
    g[3] += dy
    return tuple(g)


def vrt_aus_roh_schreiben(ziel_vrt, roh_vrt, gt_neu):
    """Kopiert die ORIGINAL-VRT-XML und ersetzt NUR die <GeoTransform>
    (gt_neu = vollstaendige 6-Werte-GT, bereits verschoben/gespiegelt vom Aufrufer).
    Pixelmatrix, Baender, SrcRect/DstRect, Rotation bleiben byte-identisch zur
    Quelldatei - exakt das, was QGIS im Ausgangsprojekt rendert, nur um dx/dy
    verschoben. Relative SourceFilename werden gegen die Quell-VRT aufgeloest
    (damit die Kopie im Zielordner weiter funktioniert). Niemals bestehende
    VRTs patchen: nur NEUE Datei schreiben."""
    import re
    with open(roh_vrt, "r", encoding="utf-8", errors="replace") as fh:
        xml = fh.read()
    gt_str = ", ".join(repr(float(v)) for v in gt_neu)
    xml_neu, n = re.subn(
        r"<GeoTransform>[^<]*</GeoTransform>",
        "<GeoTransform>" + gt_str + "</GeoTransform>",
        xml, count=1,
    )
    if n == 0:
        raise Exception(f"keine <GeoTransform> in Quell-VRT gefunden: {roh_vrt}")
    roh_dir = os.path.dirname(os.path.abspath(roh_vrt))

    def _absolut(m):
        rel = m.group(2)
        if m.group(1) == "1" or m.group(1) == "":
            quelle_abs = os.path.abspath(os.path.join(roh_dir, rel))
        else:
            quelle_abs = rel
        return _source_filename_xml(ziel_vrt, quelle_abs)

    xml_neu = re.sub(
        r'<SourceFilename relativeToVRT="([01])">([^<]+)</SourceFilename>', _absolut, xml_neu
    )
    with open(ziel_vrt, "w", encoding="utf-8") as fh:
        fh.write(xml_neu)
    return ziel_vrt


def berechne_layout_nebeneinander(profile, zellen, reihen, spalten, luecke_m=None):
    """Zellen: Liste (zeilenweise) mit Profil-Index oder None.

    Rueckgabe: Liste (profil, dx, dy) in Zellen-Reihenfolge.
    Regel (Nutzer-Vorgabe): ERSTES Profil bleibt 1:1 (dx=0, dy=0), alle anderen
    werden NUR in X verschoben (nebeneinander mit Luecke), dy bleibt IMMER 0 —
    Y ist in den Quelldaten bereits die Hoehe m NHN. Nur Verschiebung, nie Drehung.
    """
    ausdehnungen = [p.ausdehnung() for p in profile]
    breite = [e.width() for e in ausdehnungen]
    mittel_breite = sum(breite) / len(breite)
    if luecke_m is None:
        luecke = max(0.5, 0.10 * mittel_breite)  # horizontal: 10 % mittlere Breite, mind. 0,5 m
        luecke_y = 0.1
    else:
        luecke = float(luecke_m)
        luecke_y = float(luecke_m)
    log(f"Layout-Regeln: luecke_x={luecke:.3f} m, luecke_y={luecke_y:.3f} m, dy=0 (Y=NHN bleibt)")

    ergebnis = []
    erstes = True
    for r in range(reihen):
        cursor_x = None
        for c in range(spalten):
            idx = zellen[r * spalten + c]
            if idx is None:
                ergebnis.append(None)
                continue
            e = ausdehnungen[idx]
            if erstes:
                dx, dy = 0.0, 0.0  # erstes Profil 1:1 uebernehmen
                erstes = False
                # Cursor an der TATSaeCHLICHEN rechten Kante des 1:1-Profils
                # fortsetzen (nicht an 0 + breite - wichtig falls xmin != 0)
                cursor_x = e.xMaximum() + luecke
            else:
                if cursor_x is None:
                    dx = 0.0
                    cursor_x = e.xMaximum() + luecke
                else:
                    dx = cursor_x - e.xMinimum()  # nur X-Verschiebung
                    cursor_x += e.width() + luecke
                dy = 0.0                      # Y bleibt gleich
            ergebnis.append((profile[idx], dx, dy))
    return ergebnis


def _gruppen_einfuege_order(punkt_layer, raster_layer, shape_layer):
    """Reihenfolge fuer addLayer (append = unten im Panel). Gewuenscht oben->unten:
    Punkt-Layer (Passpunkte/Aufmass/...), dann Ortho-Raster, dann alle Shapes."""
    reihenfolge = []
    reihenfolge.extend(punkt_layer or [])
    if raster_layer is not None:
        reihenfolge.append(raster_layer)
    reihenfolge.extend(shape_layer or [])
    return reihenfolge


def _geplante_pfade(profil_zuordnungen, zielordner, spiegeln, x_null,
                    raster_ueberspringen, koordinatenraster, tafel_name):
    """Sammelt ALLE Dateipfade, die tafel_exportieren schreiben wird -
    fuer die Vorab-Sicherheitspruefung (Kollision/Guard) vor dem ersten Schreiben."""
    pfade = []
    for eintrag in profil_zuordnungen:
        if eintrag is None:
            continue
        profil, dx, dy = eintrag
        skip_namen = getattr(profil, "raster_gruppen_namen", set()) or set()
        for clone in profil.vektor_layer:
            if (raster_ueberspringen or koordinatenraster) and (
                clone.name() in skip_namen or "koordinatenraster" in clone.name().lower()
            ):
                continue
            pfade.append(os.path.join(
                zielordner, f"{profil.name}_{_dateiname_sauber(clone.name())}_layout.shp"
            ))
        if profil.raster:
            pfade.append(os.path.join(zielordner, f"{profil.name}_layout.vrt"))
    if koordinatenraster:
        pfade.append(os.path.join(zielordner, "Koordinatenraster_layout.shp"))
        pfade.append(os.path.join(zielordner, "Koordinatenraster_Beschriftung_layout.shp"))
    name = (tafel_name or "Tafel.qgz").strip() or "Tafel.qgz"
    if not name.lower().endswith(".qgz"):
        name += ".qgz"
    pfade.append(os.path.join(zielordner, _dateiname_sauber(name)))
    return pfade


def tafel_exportieren(profil_zuordnungen, zielordner, spiegeln=None, x_null=None,
                     koordinatenraster=False, raster_ueberspringen=False,
                     tafel_name="Tafel.qgz"):
    """Exportiert alle Profile als *_layout.shp / *_layout.vrt + Tafel.qgz.

    profil_zuordnungen: Liste (ProfilQuelle, dx, dy) oder None.
    spiegeln: None oder dict {profil_name: x_E}; x_null: None oder x_E
    (X = 0 in E nach der Spiegelung).
    koordinatenraster: True -> zusaetzlich Achsen/Ticks/Beschriftungen als
    NEUE Layer (Koordinatenraster_layout.shp + Koordinatenraster_Beschriftung_layout.shp).
    """
    os.makedirs(zielordner, exist_ok=True)
    zielordner = os.path.abspath(zielordner)
    # SICHERHEIT: alle geplanten Exportpfade VOR dem ersten Schreiben sammeln,
    # auf Kollisionen (doppelte Namen) und gegen saemtliche Originaldateien pruefen.
    alle_quellen = []
    for eintrag in profil_zuordnungen:
        if eintrag is not None:
            alle_quellen.extend(eintrag[0].quell_pfade())
    guard_zielordner_vs_quellen(zielordner, alle_quellen)
    geplante = _geplante_pfade(profil_zuordnungen, zielordner, spiegeln, x_null,
                               raster_ueberspringen, koordinatenraster, tafel_name)
    seen = set()
    for p in geplante:
        if p in seen:
            raise Exception(f"SICHERHEIT: doppelte Export-Datei geplant (Namenskollision): {p}")
        seen.add(p)
        guard_ziel_vs_quelle(p, alle_quellen)
    log(f"Sicherheitspruefung OK: {len(geplante)} Export-Datei(en) geplant, Zielordner enthaelt keine Originale")
    crs = QgsCoordinateReferenceSystem(EPSG)
    out = QgsProject()
    out.setCrs(crs)
    gruppe = out.layerTreeRoot().addGroup("Tafel")

    for eintrag in profil_zuordnungen:
        if eintrag is None:
            continue
        profil, dx, dy = eintrag
        spiegeln_x = None
        if spiegeln and profil.name in spiegeln:
            spiegeln_x = spiegeln[profil.name]
        if x_null is not None:
            dx = dx - x_null
        log(
            f"Export Profil '{profil.name}': dx={dx:.3f} dy={dy:.3f} "
            f"spiegeln_x={spiegeln_x} x_null={x_null}"
        )

        # Untergruppe je Profil (Name = Profilbezeichnung)
        sub = gruppe.addGroup(profil.name)
        punkte_layer, shape_layer = [], []
        for clone, mem in zip(
            profil.vektor_layer, profil.memory_kopien(dx=dx, dy=dy, spiegeln_x=spiegeln_x)
        ):
            skip_namen = getattr(profil, "raster_gruppen_namen", set()) or set()
            if (raster_ueberspringen or koordinatenraster) and (mem.name() in skip_namen or "koordinatenraster" in mem.name().lower()):
                log(f"  uebersprungen (automatisches Koordinatenraster aktiv, Quell-Gruppe 'Koordinatenraster'): {mem.name()}")
                continue
            shp_pfad = os.path.join(
                zielordner,
                f"{profil.name}_{_dateiname_sauber(mem.name())}_layout.shp",
            )
            guard_ziel_vs_quelle(shp_pfad, profil.quell_pfade())
            shp_exportieren(mem, shp_pfad, crs)
            _style_uebernehmen(clone, os.path.splitext(shp_pfad)[0])
            log(f"  geschrieben: {shp_pfad}")
            vl = QgsVectorLayer(shp_pfad, mem.name(), "ogr")
            if vl.isValid():
                ev = vl.extent()
                log(f"    Vektor-Extent nach dx/dy: ({ev.xMinimum():.3f}, {ev.yMinimum():.3f}, {ev.xMaximum():.3f}, {ev.yMaximum():.3f})")
                out.addMapLayer(vl, False)
                qml_pfad = os.path.splitext(shp_pfad)[0] + ".qml"
                if os.path.exists(qml_pfad):
                    try:
                        res = vl.loadNamedStyle(qml_pfad)
                        ok_style = res[0] if isinstance(res, tuple) else bool(res)
                        log(f"    loadNamedStyle auf exportierten Layer: {'OK' if ok_style else 'FEHLER ' + str(res)} ({os.path.basename(qml_pfad)})")
                    except Exception as style_fehler:
                        log(f"    loadNamedStyle fehlgeschlagen: {style_fehler}")
                if mem.wkbType() == _WKB_POINT:
                    punkte_layer.append(vl)
                else:
                    shape_layer.append(vl)

        if profil.raster:
            # MASGEBLICH: ORIGINAL Datei-GT der Layer-eigenen Quelldatei (alle 6
            # Werte inkl. Rotation), nur um dx/dy verschoben / gespiegelt.
            gt_neu = _gt_shift(profil.raster["geotransform"], dx, dy, spiegeln_x)
            vrt_pfad = os.path.join(
                zielordner, f"{profil.name}_layout.vrt"
            )
            guard_ziel_vs_quelle(vrt_pfad, profil.quell_pfade())
            roh = profil.raster["pfad"]
            if roh.lower().endswith(".vrt") and os.path.exists(roh):
                vrt_aus_roh_schreiben(vrt_pfad, roh, gt_neu)
                log(f"  geschrieben (Roh-VRT kopiert, nur GeoTransform um dx={dx:.3f}/dy={dy:.3f} verschoben): {vrt_pfad} (GT: {gt_neu[0]:.4f}, {gt_neu[1]:.6f}, {gt_neu[2]:.2e}, {gt_neu[3]:.4f}, {gt_neu[4]:.2e}, {gt_neu[5]:.6f})")
            else:
                vrt_schreiben(vrt_pfad, profil.raster, gt_neu, src_rect=None)
                log(f"  geschrieben: {vrt_pfad} (GT: {gt_neu[0]:.4f}, {gt_neu[1]:.6f}, {gt_neu[2]:.2e}, {gt_neu[3]:.4f}, {gt_neu[4]:.2e}, {gt_neu[5]:.6f})")
            rl = QgsRasterLayer(vrt_pfad, profil.name, "gdal")
            if rl.isValid():
                out.addMapLayer(rl, False)
            # oben->unten in der Profilgruppe: Punkte, Ortho-Raster, Shapes
            for layer in _gruppen_einfuege_order(punkte_layer, rl if rl.isValid() else None, shape_layer):
                sub.addLayer(layer)

    alle_quellen = []
    for eintrag in profil_zuordnungen:
        if eintrag is not None:
            alle_quellen.extend(eintrag[0].quell_pfade())

    if koordinatenraster:
        xs, ys = [], []
        for eintrag in profil_zuordnungen:
            if eintrag is None:
                continue
            profil, dx, dy = eintrag
            sx = spiegeln.get(profil.name) if spiegeln else None
            if x_null is not None:
                dx = dx - x_null
            e = profil.ausdehnung()
            xs.extend([transf_punkt(e.xMinimum(), sx, dx), transf_punkt(e.xMaximum(), sx, dx)])
            ys.extend([e.yMinimum() + dy, e.yMaximum() + dy])
        if xs and ys:
            lin_pfad, lab_pfad = koordinatenraster_exportieren(
                zielordner, min(xs), max(xs), min(ys), max(ys), alle_quellen
            )
            rg = gruppe.addGroup("Koordinatenraster")
            for pfad, name in ((lin_pfad, "Koordinatenraster"), (lab_pfad, "Koordinatenraster_Beschriftung")):
                vl = QgsVectorLayer(pfad, name, "ogr")
                if vl.isValid():
                    out.addMapLayer(vl, False)
                    rg.addLayer(vl)

    tafel_name = (tafel_name or "Tafel.qgz").strip() or "Tafel.qgz"
    if not tafel_name.lower().endswith(".qgz"):
        tafel_name += ".qgz"
    tafel_pfad = os.path.join(zielordner, _dateiname_sauber(tafel_name))
    guard_ziel_vs_quelle(tafel_pfad, alle_quellen)
    if not out.write(tafel_pfad):
        raise Exception(f"Tafel.qgz konnte nicht geschrieben werden: {tafel_pfad}")
    log(f"Tafel geschrieben: {tafel_pfad}")
    return tafel_pfad


def transf_punkt(x, spiegeln_x, dx):
    if spiegeln_x is not None:
        x = 2.0 * spiegeln_x - x
    return x + dx


def _punkt_layer_exportieren(name, feld_name, punkte, zielordner, quell_pfade):
    felder = QgsFields()
    felder.append(QgsField(feld_name, _QV_STRING, len=64))
    crs = QgsCoordinateReferenceSystem(EPSG)
    mem = QgsMemoryProviderUtils.createMemoryLayer(
        name, felder, _WKB_POINT, crs
    )
    if not mem.isValid():
        raise Exception(f"Memory-Layer ungueltig: {name}")
    feats = []
    for x, y, wert in punkte:
        f = QgsFeature(felder)
        f.setAttribute(feld_name, wert)
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        feats.append(f)
    res = mem.dataProvider().addFeatures(feats)
    ok = res[0] if isinstance(res, tuple) else bool(res)
    if not ok or mem.featureCount() != len(feats):
        raise Exception(f"addFeatures/Featurezahl fehlerhaft bei '{name}'")
    mem.updateExtents()
    pfad = os.path.join(zielordner, f"{name}_layout.shp")
    guard_ziel_vs_quelle(pfad, quell_pfade)
    shp_exportieren(mem, pfad, crs)
    return pfad


def naegel_exportieren(punkte, zielordner, quell_pfade):
    return _punkt_layer_exportieren(
        "Profilnaegel", "name", punkte, zielordner, quell_pfade
    )


def hinweis_exportieren(text, x, y, zielordner, quell_pfade):
    return _punkt_layer_exportieren(
        "Spiegelhinweis", "text", [(x, y, text)], zielordner, quell_pfade
    )


def _raster_rechts(profil):
    """Rechter Rand des Orthobilds (Raster) eines Profils, sonst None.
    Fallback ueber _gt_bbox (beruecksichtigt auch Rotationsterme gt[2]/gt[4])."""
    if profil.raster_layer is not None:
        e = profil.raster_layer.extent()
        if _rect_gueltig(e):
            return e.xMaximum()
    if profil.raster:
        bbox = _gt_bbox(profil.raster["geotransform"], profil.raster["breite"], profil.raster["hoehe"])
        return bbox[2]
    return None


def _raster_links(profil):
    """Linker Rand des Orthobilds (Raster) eines Profils, sonst None.
    Fallback ueber _gt_bbox (beruecksichtigt auch Rotationsterme gt[2]/gt[4])."""
    if profil.raster_layer is not None:
        e = profil.raster_layer.extent()
        if _rect_gueltig(e):
            return e.xMinimum()
    if profil.raster:
        bbox = _gt_bbox(profil.raster["geotransform"], profil.raster["breite"], profil.raster["hoehe"])
        return bbox[0]
    return None


def _rand(profil, rechts=True):
    """Ortho-/Raster-Rand eines Profils (sichtbar), Fallback Ausdehnung."""
    if rechts:
        v = _raster_rechts(profil)
        return v if v is not None else profil.ausdehnung().xMaximum()
    v = _raster_links(profil)
    return v if v is not None else profil.ausdehnung().xMinimum()


def naegel_anker(profil):
    """Anker eines Profils aus seinem 'Profilnägel'-Layer: Mittelwert der
    Original-Koordinaten (OrgX/OrgY), der lokalen Layout-x-Position und des
    Nagel-Buchstabens. Rueckgabe (org_x, org_y, local_x, buchstabe) oder
    None, wenn kein Nagel mit OrgX/OrgY gefunden."""
    for layer in profil.vektor_layer:
        # auch umbenannte Layer: "PR_3_AB_Profilnägel", "MickyMaus__Profilnägel",
        # "ProfilnägelxyzHURZ" - einfach "enthält Profilnägel"
        name_klein = layer.name().lower()
        if "profilnägel" not in name_klein and "profilnaegel" not in name_klein:
            continue
        idx_orgx = -1
        idx_orgy = -1
        idx_nagel = -1
        for f in layer.fields():
            klein = f.name().lower()
            if klein == "orgx":
                idx_orgx = layer.fields().indexOf(f.name())
            elif klein == "orgy":
                idx_orgy = layer.fields().indexOf(f.name())
            elif klein == "nagel":
                idx_nagel = layer.fields().indexOf(f.name())
        if idx_orgx < 0 or idx_orgy < 0:
            continue
        org_xs = []
        org_ys = []
        local_xs = []
        buchstaben = []
        for feat in layer.getFeatures():
            try:
                org_xs.append(float(feat[idx_orgx]))
                org_ys.append(float(feat[idx_orgy]))
            except (TypeError, ValueError):
                continue
            geom = feat.geometry()
            if geom is not None and not geom.isEmpty():
                local_xs.append(geom.asPoint().x())
            if idx_nagel >= 0 and feat[idx_nagel]:
                buchstaben.append(str(feat[idx_nagel]))
        if not org_xs or not local_xs:
            continue
        buchstabe = min(buchstaben) if buchstaben else None
        return (
            sum(org_xs) / len(org_xs),
            sum(org_ys) / len(org_ys),
            sum(local_xs) / len(local_xs),
            buchstabe
        )
    return None


def spiegelachse_standard(profil_links, profil_rechts=None, spiegeln_seite="rechts", abstand_m=0.10):
    """Standard-Spiegelachse im Kreuzschnitt. Rueckgabe x_E oder None (keins).

    - spiegeln_seite="rechts": linkes Profil 1:1, rechtes gespiegelt.
      x_E = (rechterRand(links) + rechterRand(rechts)) / 2 + abstand_m
      -> Luecke = exakt 2*abstand_m (20 cm).
    - spiegeln_seite="links": linkes Profil gespiegelt, rechtes 1:1.
      x_E = (linkerRand(links) + linkerRand(rechts)) / 2 - abstand_m
      -> Luecke = exakt 2*abstand_m (20 cm).
    - spiegeln_seite="keins": None (kein Spiegeln; Luecke regelt der Aufrufer).
    Basis: Orthobild-/Raster-Raender (sichtbar), nicht Beschriftungs-Ausdehnung.
    Wirft ValueError bei ungueltigen Parametern oder wenn die errechnete
    Luecke nicht exakt 2*abstand_m ist (Plausibilitaets-Guard).
    """
    if spiegeln_seite == "keins" or profil_rechts is None:
        return None
    if abstand_m < 0:
        raise ValueError("abstand_m darf nicht negativ sein.")
    if spiegeln_seite == "rechts":
        rl = _rand(profil_links, rechts=True)
        rr = _rand(profil_rechts, rechts=True)
        xE = (rl + rr) / 2.0 + abstand_m
        neuer_linker_rand = 2.0 * xE - rr  # gespiegelter rechter Rand des rechten Profils
        luecke = neuer_linker_rand - rl
    elif spiegeln_seite == "links":
        ll = _rand(profil_links, rechts=False)
        lr = _rand(profil_rechts, rechts=False)
        xE = (ll + lr) / 2.0 - abstand_m
        neuer_rechter_rand = 2.0 * xE - ll  # gespiegelter linker Rand des linken Profils
        luecke = lr - neuer_rechter_rand
    else:
        raise ValueError(f"Ungueltige Spiegelseite: {spiegeln_seite!r} (erwartet: rechts/links/keins)")
    if abs(luecke - 2.0 * abstand_m) > 1e-8:
        raise ValueError(f"Profilabstand fehlerhaft: {luecke:.4f} m (erwartet {2.0 * abstand_m:.4f} m)")
    log(f"Spiegelachse ({spiegeln_seite} gespiegelt): x_E = {xE:.4f} m, Luecke = {luecke:.4f} m (Soll {2.0 * abstand_m:.2f} m)")
    return xE


def _raster_grenzen(xmin, xmax, ymin, ymax, rand_m=0.10):
    """Achsen-Grenzen auf 10-cm-Werte runden; X-Achse geht rand_m (10 cm)
    ueber den Extent hinaus und endet auf einem 10-cm-Wert."""
    import math
    x0 = math.floor(round(xmin, 6) * 10.0) / 10.0
    x1 = math.ceil(round(xmax + rand_m, 6) * 10.0) / 10.0
    y0 = math.floor(round(ymin, 6) * 10.0) / 10.0
    y1 = math.ceil(round(ymax, 6) * 10.0) / 10.0
    return x0, x1, y0, y1


def _koordinatenraster_geometrie(x0, x1, y0, y1, tick_m=0.10, label_m=0.50,
                                 subtick_len=0.04, tick_len=0.08, label_abstand=0.08):
    """Nur X- und Y-Achse mit Sub-Ticks (alle tick_m = 0,10 m, kurz) und
    Haupt-Ticks + Beschriftung (alle label_m = 0,50 m, laenger) - wie das
    Original-Koordinatenraster. Rueckgabe: (linien, beschriftungen)."""
    linien = [((x0, y0), (x1, y0)), ((x0, y0), (x0, y1))]
    beschriftungen = []
    n = int(round((x1 - x0) / tick_m))
    for i in range(n + 1):
        x = round(x0 + i * tick_m, 6)
        haupt = abs(x / label_m - round(x / label_m)) < 1e-9
        laenge = tick_len if haupt else subtick_len
        linien.append(((x, y0), (x, y0 - laenge)))
        if haupt:
            beschriftungen.append((x, y0 - label_abstand, f"{x:.2f}"))
    m = int(round((y1 - y0) / tick_m))
    for j in range(m + 1):
        y = round(y0 + j * tick_m, 6)
        haupt = abs(y / label_m - round(y / label_m)) < 1e-9
        laenge = tick_len if haupt else subtick_len
        linien.append(((x0, y), (x0 - laenge, y)))
        if haupt:
            beschriftungen.append((x0 - label_abstand, y, f"{y:.2f}"))
    return linien, beschriftungen


def _style_schreiben(layer, qml_pfad):
    """Aktuellen Style des Layers als .qml schreiben.

    Primaer: QgsMapLayerStyle (stabile QGIS-3.44-API, siehe v1.0.23-Fix).
    Fallback: saveNamedStyle - tupel-sicher auswerten, denn der Rueckgabetyp
    variiert je nach QGIS-Version/Overload (bool ODER (bool, meldung));
    zusaetzlich Datei-Existenz pruefen.
    """
    try:
        style = QgsMapLayerStyle()
        style.readFromLayer(layer)
        xml = style.xmlData()
        if xml:
            with open(qml_pfad, "w", encoding="utf-8") as fh:
                fh.write(xml)
            log(f"QML-Stil gespeichert (QgsMapLayerStyle): {qml_pfad}")
            return True
    except Exception as fehler:
        log(f"  QgsMapLayerStyle fehlgeschlagen: {fehler}")
    try:
        res = layer.saveNamedStyle(qml_pfad)
        erfolg = res[0] if isinstance(res, tuple) else bool(res)
        if erfolg and os.path.exists(qml_pfad):
            log(f"QML-Stil gespeichert (saveNamedStyle): {qml_pfad}")
            return True
        log(f"  saveNamedStyle meldet Fehler: {res}")
    except Exception as fehler:
        log(f"  FEHLER beim Speichern des Layerstils: {fehler}")
    log(f"  QML-Stil NICHT gespeichert: {qml_pfad}")
    return False


def koordinatenraster_exportieren(zielordner, xmin, xmax, ymin, ymax, quell_pfade,
                                   tick_m=0.10, label_m=0.50):
    """Automatisches Koordinatenraster (nur X-/Y-Achse mit Ticks + Beschriftung,
    wie das Originalraster von Profil A) als NEUE Dateien im Zielordner.
    X-Achse geht 10 cm ueber den Extent hinaus und endet auf einem 10-cm-Wert."""
    if not (math.isfinite(tick_m) and tick_m > 0) or not (math.isfinite(label_m) and label_m > 0):
        raise ValueError("tick_m und label_m muessen endlich und > 0 sein")
    for alt in os.listdir(zielordner):
        if alt.lower().startswith("koordinatenraster") and "_layout." in alt.lower():
            try:
                os.remove(os.path.join(zielordner, alt))
                log(f"  altes Koordinatenraster geloescht: {alt}")
            except OSError as fehler:
                log(f"  altes Koordinatenraster nicht loeschbar ({alt}): {fehler}")
    x0, x1, y0, y1 = _raster_grenzen(xmin, xmax, ymin, ymax)
    linien, labels = _koordinatenraster_geometrie(x0, x1, y0, y1, tick_m, label_m)
    log(
        f"Koordinatenraster: X {x0:.2f}..{x1:.2f} m (endet auf 10-cm-Wert, +10 cm ueber Extent), "
        f"Y {y0:.2f}..{y1:.2f} m, Ticks alle {tick_m:.2f} m, Beschriftung alle {label_m:.2f} m, "
        f"{len(linien)} Linien, {len(labels)} Beschriftungen"
    )
    crs = QgsCoordinateReferenceSystem(EPSG)

    mem_lin = QgsMemoryProviderUtils.createMemoryLayer(
        "Koordinatenraster", QgsFields(), _WKB_LINESTRING, crs
    )
    if not mem_lin.isValid():
        raise Exception("Memory-Layer ungueltig: Koordinatenraster")
    feats = []
    for (a, b) in linien:
        f = QgsFeature(mem_lin.fields())
        f.setGeometry(QgsGeometry.fromPolyline([QgsPoint(a[0], a[1]), QgsPoint(b[0], b[1])]))
        feats.append(f)
    res = mem_lin.dataProvider().addFeatures(feats)
    ok = res[0] if isinstance(res, tuple) else bool(res)
    if not ok or mem_lin.featureCount() != len(feats):
        raise Exception("addFeatures/Featurezahl fehlerhaft bei 'Koordinatenraster'")
    mem_lin.updateExtents()
    try:
        sym = mem_lin.renderer().symbol()
        sym.setColor(QColor(0, 0, 0))
        sym.setWidth(0.30)
    except Exception as fehler:
        log(f"  Linien-Style nicht setzbar: {fehler}")
    lin_pfad = os.path.join(zielordner, "Koordinatenraster_layout.shp")
    guard_ziel_vs_quelle(lin_pfad, quell_pfade)
    shp_exportieren(mem_lin, lin_pfad, crs)
    _style_schreiben(mem_lin, os.path.splitext(lin_pfad)[0] + ".qml")
    log(f"  geschrieben: {lin_pfad}")

    felder = QgsFields()
    felder.append(QgsField("text", _QV_STRING, len=32))
    mem_lab = QgsMemoryProviderUtils.createMemoryLayer(
        "Koordinatenraster_Beschriftung", felder, _WKB_POINT, crs
    )
    if not mem_lab.isValid():
        raise Exception("Memory-Layer ungueltig: Koordinatenraster_Beschriftung")
    feats = []
    for x, y, text in labels:
        f = QgsFeature(felder)
        f.setAttribute("text", text)
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        feats.append(f)
    res = mem_lab.dataProvider().addFeatures(feats)
    ok = res[0] if isinstance(res, tuple) else bool(res)
    if not ok or mem_lab.featureCount() != len(feats):
        raise Exception("addFeatures/Featurezahl fehlerhaft bei 'Koordinatenraster_Beschriftung'")
    mem_lab.updateExtents()
    try:
        s = QgsPalLayerSettings()
        s.fieldName = "text"
        s.isExpression = False
        s.placement = QgsPalLayerSettings.Placement.AbovePoint if hasattr(QgsPalLayerSettings, "Placement") else 0
        mem_lab.setLabeling(QgsVectorLayerSimpleLabeling(s))
        mem_lab.setLabelsEnabled(True)
    except Exception as fehler:
        log(f"  Labeling nicht setzbar: {fehler}")
    lab_pfad = os.path.join(zielordner, "Koordinatenraster_Beschriftung_layout.shp")
    guard_ziel_vs_quelle(lab_pfad, quell_pfade)
    shp_exportieren(mem_lab, lab_pfad, crs)
    _style_schreiben(mem_lab, os.path.splitext(lab_pfad)[0] + ".qml")
    log(f"  geschrieben: {lab_pfad}")
    return lin_pfad, lab_pfad
