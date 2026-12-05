"""City of Redmond new dwellings issued under agency 711."""

from .deschutes_cdd import DeschutesCddDwellingCollector


class RedmondCollector(DeschutesCddDwellingCollector):
    name = "Redmond"
    issuing_agency_code = "711"
    source_name = "Deschutes County Building Permits, City of Redmond"
    issuer_scope = "City of Redmond issuer 711 only."
    exclusions = "Deschutes County issuances, commercial work and accessory units fall outside this coverage."
