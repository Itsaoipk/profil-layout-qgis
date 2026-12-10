"""Run-Protokoll ProfilTafellayout.

Jede Aktion wird geloggt:
- QGIS-Log (Log Messages Panel / Python-Konsole, Tag "ProfilTafellayout")
- UND in eine Log-Datei im Zielordner: profiltafellayout_<zeitstempel>.log
"""

import datetime
import os

from qgis.core import QgsMessageLog

try:
    from qgis.core import Qgis
    _INFO = getattr(getattr(Qgis, "MessageLevel", None), "Info", 0)
except ImportError:
    _INFO = 0

_TAG = "ProfilTafellayout"
_LOG_DATEI = None


def protokoll_einrichten(zielordner=None):
    global _LOG_DATEI
    _LOG_DATEI = None
    if zielordner:
        os.makedirs(zielordner, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        _LOG_DATEI = os.path.join(zielordner, f"profiltafellayout_{stamp}.log")
        log(f"Protokoll-Datei: {_LOG_DATEI}")


def log(nachricht):
    zeile = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {nachricht}"
    QgsMessageLog.logMessage(zeile, _TAG, _INFO)
    if _LOG_DATEI:
        with open(_LOG_DATEI, "a", encoding="utf-8") as fh:
            fh.write(zeile + "\n")
    return zeile


def log_pfad():
    return _LOG_DATEI
