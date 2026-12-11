"""City of Redmond new dwellings and primary commercial buildings under agency 711."""

from .deschutes_cdd import DeschutesCddBuildingCollector


class RedmondCollector(DeschutesCddBuildingCollector):
    name = "Redmond"
    issuing_agency_code = "711"
    include_commercial = True
    source_name = "Deschutes County Building Permits, City of Redmond"
    issuer_scope = "City of Redmond issuer 711 only."
    exclusions = "Deschutes County issuances, accessory units, trades and commercial components fall outside this coverage."
