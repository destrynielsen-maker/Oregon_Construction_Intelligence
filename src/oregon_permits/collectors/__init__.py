from .base import CollectionHold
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


def _access_hold(collector, route):
    return CollectionHold(
        collector.name, collector.source_url, collector.freshness_days,
        f"{route} returned HTTP 403. Collection is paused pending an approved source or recurring export.",
    )


COLLECTORS = [
    PortlandCollector(), EugeneCollector(), BendCollector(), HillsboroCollector(),
    _access_hold(GreshamCollector(), "Gresham's permit endpoint"),
    BeavertonCollector(), HermistonCollector(), MalheurCollector(),
    _access_hold(OntarioCollector(), "Ontario's public ePermitting detail route"),
    _access_hold(LaGrandeCollector(), "La Grande's public ePermitting detail route"),
    _access_hold(BakerCityCollector(), "Baker City's public ePermitting detail route"),
    _access_hold(PendletonCollector(), "Pendleton's public ePermitting detail route"),
    RedmondCollector(), DeschutesCountyCollector(),
    SalemCollector(), MedfordCollector(),
]
