from .beaverton import BeavertonCollector
from .bend import BendCollector
from .deschutes_county import DeschutesCountyCollector
from .eugene import EugeneCollector
from .gresham import GreshamCollector
from .hillsboro import HillsboroCollector
from .portland import PortlandCollector
from .hermiston import HermistonCollector
from .malheur import MalheurCollector
from .medford import MedfordCollector
from .ontario import BakerCityCollector, LaGrandeCollector, OntarioCollector
from .pendleton import PendletonCollector
from .redmond import RedmondCollector
from .salem import SalemCollector

COLLECTORS = [
    PortlandCollector(), EugeneCollector(), BendCollector(), HillsboroCollector(),
    GreshamCollector(), BeavertonCollector(), HermistonCollector(), MalheurCollector(), OntarioCollector(),
    LaGrandeCollector(), BakerCityCollector(), PendletonCollector(), RedmondCollector(), DeschutesCountyCollector(),
    SalemCollector(), MedfordCollector(),
]
