"""Map-Tool zum Klicken eines Punktes E im Plan (QgsMapToolEmitPoint)."""

from qgis.gui import QgsMapToolEmitPoint


class PunktKlickWerkzeug(QgsMapToolEmitPoint):
    """Signalisiert canvasClicked(QgsPointXY, Qt.MouseButton) - von QgsMapToolEmitPoint geerbt."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
