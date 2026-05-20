import os
from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .simulate_alg import SimulateAlgorithm
from .fetch_usgs_alg import FetchUsgsSitesAlgorithm, FetchUsgsLevelsAlgorithm
from .compare_alg import CompareHeadsAtWellsAlgorithm
from .sensitivity_alg import SensitivityAlgorithm


class GroundwaterProvider(QgsProcessingProvider):
    def id(self):
        return "groundwater_sim"

    def name(self):
        return "Groundwater Simulator"

    def longName(self):
        return "Groundwater Simulator"

    def icon(self):
        plugin_dir = os.path.dirname(os.path.dirname(__file__))
        icon_path = os.path.join(plugin_dir, "icon.png")
        if os.path.exists(icon_path):
            return QIcon(icon_path)
        return super().icon()

    def loadAlgorithms(self):
        self.addAlgorithm(SimulateAlgorithm())
        self.addAlgorithm(FetchUsgsSitesAlgorithm())
        self.addAlgorithm(FetchUsgsLevelsAlgorithm())
        self.addAlgorithm(CompareHeadsAtWellsAlgorithm())
        self.addAlgorithm(SensitivityAlgorithm())
