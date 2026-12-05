"""Deschutes County new dwellings issued under agency 247."""

from .deschutes_cdd import DeschutesCddDwellingCollector


class DeschutesCountyCollector(DeschutesCddDwellingCollector):
    name = "Deschutes County"
    issuing_agency_code = "247"
    source_name = "Deschutes County Building Permits"
    issuer_scope = (
        "Deschutes County issuer 247 only, including unincorporated areas and County-issued building permits "
        "in Sisters and La Pine. Issuer follows the official permit record and ID, independent of postal city."
    )
    exclusions = (
        "Bend and Redmond city-issued permits, commercial work and accessory units fall outside this coverage."
    )
