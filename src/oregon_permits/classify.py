from __future__ import annotations
import re
from .models import Permit

MULTI = re.compile(
    r"\b(multi[ -]?family|middle housing|apartment|apartments|condo|minium|townhome|townhouse|"
    r"duplex|triplex|fourplex|two[- ]family|three[- ]family|four[- ]family|"
    r"\d+\s*[- ]?unit(?:s)?|dwelling units?)\b", re.I
)
SINGLE = re.compile(r"\b(single[- ]family|one[- ]family|single family dwelling|detached dwelling)\b", re.I)
COMMERCIAL = re.compile(
    r"\b(commercial|business|mercantile|retail|office|warehouse|storage|factory|industrial|"
    r"institutional|hospital|school|hotel|motel|assembly|utility)\b", re.I
)
EXCLUDE_USE = re.compile(r"\b(garage/carport|accessory dwelling|adu\b|shed\b)", re.I)
DERIVATIVE = re.compile(r"-(?:DFS|REV)-", re.I)
PORTLAND_ACCESSORY_TYPES = {"accessory structure", "decks, fences, retaining walls"}

# Issued structural registers can label a sign, a change to an existing
# permission, or a separate fire-system permit as "New".
SIGN_ONLY = re.compile(r"(?:install )?(?:new )?(?:(?:monument|wall|freestanding) )?signs?\.?", re.I)
HARDSHIP_CONVERSION = re.compile(
    r"convert (?:an? )?(?:existing )?age permit(?: [\w#-]+)? to (?:a )?temporary hardship dwelling"
    r"(?: - (?!.*(?:\b(?:and|new|construct|plus|with)\b|[&+/])).*)?\.?", re.I,
)

# The City's commercial layer includes standalone site permits. Match what
# the permit opens with and retain any evidence of a primary building.
PORTLAND_PREAMBLE = r"^(?:single pdf|(?:full )?pdox(?: ps)?)?[\s*:-]*"
PORTLAND_SITE_SCOPE = re.compile(
    PORTLAND_PREAMBLE +
    r"(?:(?:installation of|install|construct|construction of|legalize|build)\s+)?"
    r"(?:(?:new|a|an|one|two|three|\(\d+\)|\d+)\s+){0,3}"
    r"(?:(?:outdoor|exterior|covered|cmu|detached|conex)\s+){0,2}"
    r"(?:(?:roof(?: cover)? (?:over|for) (?:existing )?)?(?:trash|garbage) enclosures?|"
    r"generator pads?|concrete pads?(?=.*\b(?:generators?|transformers?|equipment|tanks?|chillers?)\b)|"
    r"(?:shipping|cargo) containers? for storage|light poles?|retaining walls?|"
    r"(?:\d+ sf )?covered patio structure for seating for existing business|covered seating deck|"
    r"canopy roof structure on existing posts|chemical containment canopy|"
    r"(?:electric vehicle|ev) charging stations?)\b",
    re.I,
)
PORTLAND_UTILITY_SCOPE = re.compile(
    PORTLAND_PREAMBLE +
    r"(?:(?:install|construct|build) )?(?:new )?"
    r"(?:(?:\d+ (?:ft|foot|feet) (?:tall |high )?)?(?:(?:wrought iron|chain[- ]link) )?fences?|"
    r"trash encloso?ure|concrete slab(?: and anchorage)? (?:for|with) (?:a )?(?:new )?generator)\b",
    re.I,
)
PORTLAND_TOWNHOME_SITE = re.compile(
    r"(?:^| - )site infrastructure for \d+[- ]unit townhome development, including "
    r"(?=[^*]*\b(?:grading|utility installation)\b)"
    r"(?:(?:demolition|grading|utility installation|new private driveways|and)[, ]+)+"
    r"\*+ reviewed under \d{2}-\d{6}-RS(?: in pdox)?\s*\**$", re.I,
)
PORTLAND_BUILDING = re.compile(
    r"\b(?:buildings?|bldgs?|offices?|houses?|apartments?|residences?|sfd|warehouses?|"
    r"facility|stores?|retail|dwellings?|plant|shops?|shell|foundations?|restrooms?|"
    r"garage|shelter|clinic|school|classrooms?|hospital|hotel|restaurant|gym|church|daycare|library|"
    r"factory|labs?|hangars?|barns?|duplex|townhomes?|townhouses?|condos?|residential|commercial)\b",
    re.I,
)
PORTLAND_RELATED_SCOPE = re.compile(
    r"(?:^| - )(?:new|relocating) (?:\d+ sf )?(?:bike hub structure|trash enclosure) "
    r"to serve (?:new|existing) (?:residence hall|building)\s*\*{2,}[^*]*?\b(\d{2}-\d{6})-CO\b",
    re.I,
)

# Bend also calls independent homes built from shared plans "clones".
# Only an inspection instruction pointing to another permit is evidence.
BEND_INSPECTION_COPY = re.compile(
    r"\bthis is a cloned permit(?: for the purposes? of inspections? only|"
    r" - use this one for scheduling inspections?)\b.{0,100}\b"
    r"(?:original permit|refer to the permit) (PRNC\d+)\b", re.I,
)

# Match the work being permitted at the beginning of the description. A new
# primary building may mention the same features later in its project scope.
EUGENE_SECONDARY_WORK = re.compile(
    r"^(?:new\s+)?(?:(?:workshop |exterior )?accessory (?:structure|storage|open-sided cover)|"
    r"gazebo|outdoor patio expansion|circus performances|(?:\w+\s+){0,3}adu for middle housing)\b",
    re.I,
)
SITE_SUPPORT_WORK = re.compile(
    r"^(?:single pdf|(?:full )?pdox(?: ps)?)?[\s*:-]*"
    r"(?:(?:this permit is for|requesting permit for|construction of|construct|install|the)\s+)?"
    r"(?:(?:a |an )?new\s+)?(?:\(\d+\)\s+)?(?:\d+\s+(?:(?:sf|space)\s+)?)?"
    r"(?:(?:detached|covered|screened|engineered)\s+)?"
    r"(?:(?:trash|garbage|bike) enclosures?|bike shelters?|carports?|retaining walls?|"
    r"maintenance shed|mail kiosks?|accessory structures?)\b",
    re.I,
)
COMBINED_BUILDING = re.compile(
    r"(?:\b(?:and|plus|with)\b|[&/])\s+[^.;\n]{0,45}\b"
    r"(?:building|bldg|house|dwelling|residence|warehouse|store|office|apartments?)\b",
    re.I,
)

# The Portland BDS construction layers identify the permit family, not by
# themselves whether a specific record is new construction. Require affirmative
# evidence from the record's type/work/description before promoting a lead.
STRONG_NEW = re.compile(
    r"\b(new construction|new structure|new building|new residence|new home|"
    r"new single[- ]family|new multi[ -]?family|new apartment|new warehouse|"
    r"new office|new retail|new commercial|construct(?:ion)?\s+(?:a\s+|an\s+|the\s+)?new|"
    r"build(?:ing)?\s+(?:a\s+|an\s+|the\s+)?new)\b", re.I
)
GENERIC_NEW = re.compile(r"\bnew\b", re.I)
NON_NEW = re.compile(
    r"\b(alteration|remodel|renovation|tenant improvement|tenant finish|repair|"
    r"addition|change of occupancy|change of use|seismic|reroof|re-roof|replacement|replace)\b",
    re.I,
)

def _portland_site_only(scope: str, permit_number: str, use: str) -> bool:
    if use.strip().casefold() == "utility":
        if PORTLAND_UTILITY_SCOPE.match(scope) and not PORTLAND_BUILDING.search(scope):
            return True
        site = PORTLAND_TOWNHOME_SITE.search(scope)
        if site and not PORTLAND_BUILDING.search(scope[:site.start()]):
            return True
    if PORTLAND_SITE_SCOPE.match(scope) and not PORTLAND_BUILDING.search(scope):
        return True
    # A separate CO number in the linked-permit note identifies the building
    # served by this permit. Preserve a primary structure in the work itself.
    related = PORTLAND_RELATED_SCOPE.search(scope)
    if not related or PORTLAND_BUILDING.search(scope[:related.start()]):
        return False
    return not permit_number.startswith(("20" + related[1], related[1]))


def _bend_inspection_only(scope: str, permit_number: str) -> bool:
    inspection_copy = BEND_INSPECTION_COPY.search(scope)
    if inspection_copy and inspection_copy[1].upper() != permit_number.upper():
        return True
    return "for inspections only, created separate permit for trash enclosure" in scope.casefold()


def classify_permit(p: Permit) -> Permit:
    raw = p.raw or {}
    work = str(raw.get("work_proposed") or "")
    use = str(raw.get("type_of_use") or p.building_use or "")
    desc = str(raw.get("description") or p.project_name or "")
    report_kind = str(raw.get("report_kind") or "").lower()
    authoritative_construction = raw.get("source_construction_layer") is True
    authoritative_family = raw.get("source_building_family_authoritative") is True
    text = " ".join([p.permit_type or "", work, use, desc])
    evidence = " ".join([work, use, desc])

    if raw.get("requires_issued_validation") is True and raw.get("source_issued_validated") is not True:
        return _other(p)

    if raw.get("source_accessory_structure") is True or DERIVATIVE.search(p.permit_number) or EXCLUDE_USE.search(use):
        return _other(p)

    if p.state == "OR":
        if p.permit_number.strip().upper().endswith("-FIRE") or (p.permit_type or "").strip().casefold() == "fire":
            return _other(p)
        scope = " ".join(desc.split())
        if SIGN_ONLY.fullmatch(scope) or HARDSHIP_CONVERSION.fullmatch(scope):
            return _other(p)
        if (p.jurisdiction == "Portland" and authoritative_construction and report_kind == "commercial"
                and not p.units and _portland_site_only(scope, p.permit_number, use)):
            return _other(p)
        if (p.jurisdiction == "Bend" and use.casefold() == "commercial or industrial"
                and _bend_inspection_only(scope, p.permit_number)):
            return _other(p)

    # Eugene reports the actual work independently from the existing use.
    # "New" windows, signs, equipment and decks can all be alterations.
    if p.state == "OR" and p.jurisdiction == "Eugene":
        if work.strip().casefold() != "new building":
            return _other(p)
        if EUGENE_SECONDARY_WORK.match(desc.strip()) and not COMBINED_BUILDING.search(desc):
            return _other(p)

    portland_residential = p.jurisdiction == "Portland" and authoritative_construction and report_kind == "residential"
    if portland_residential and use.strip().casefold() in PORTLAND_ACCESSORY_TYPES:
        return _other(p)

    if p.jurisdiction in {"Portland", "Bend"} and not p.units:
        if SITE_SUPPORT_WORK.match(desc.strip()) and not COMBINED_BUILDING.search(desc):
            return _other(p)

    strong_new = bool(STRONG_NEW.search(evidence))
    generic_new = bool(GENERIC_NEW.search(evidence))
    non_new_signal = bool(NON_NEW.search(work) or NON_NEW.search(desc))
    is_new = raw.get("source_new_construction_subtype") is True or strong_new or (generic_new and not non_new_signal)
    if not is_new:
        return _other(p)

    units = int(p.units or 0)
    explicit_multi = bool(MULTI.search(use) or MULTI.search(desc))
    explicit_single = bool(SINGLE.search(use) or SINGLE.search(desc))

    if (authoritative_construction or authoritative_family) and report_kind == "residential":
        # Portland's TYPE and NUMNEWUNITS describe this individual permit.
        # A shared-lot description often gives the whole development's count.
        if portland_residential and use.strip().casefold() == "single family dwelling" and units == 1:
            p.classification = "SINGLE_FAMILY"
        elif explicit_multi:
            p.classification = "MULTIFAMILY"
        elif explicit_single:
            p.classification = "SINGLE_FAMILY"
        else:
            p.classification = "MULTIFAMILY" if units > 1 else "SINGLE_FAMILY"
    elif (authoritative_construction or authoritative_family) and report_kind == "commercial":
        p.classification = "MULTIFAMILY" if (explicit_multi or units > 1) else "COMMERCIAL"
    elif explicit_multi or units > 1:
        p.classification = "MULTIFAMILY"
    elif explicit_single:
        p.classification = "SINGLE_FAMILY"
    elif report_kind == "commercial" or COMMERCIAL.search(use):
        p.classification = "COMMERCIAL"
    else:
        return _other(p)

    p.qualifies = True
    p.new_construction_confidence = "HIGH"
    score = {"MULTIFAMILY":40, "COMMERCIAL":30, "SINGLE_FAMILY":15}[p.classification]
    value = float(p.valuation or 0)
    if value >= 20_000_000: score += 25
    elif value >= 10_000_000: score += 20
    elif value >= 5_000_000: score += 15
    elif value >= 1_000_000: score += 10
    elif value >= 500_000: score += 5
    if units >= 100: score += 20
    elif units >= 50: score += 15
    elif units >= 20: score += 10
    elif units >= 5: score += 5
    if p.contractor: score += 5
    if p.owner: score += 3
    p.score = min(score,100)
    return p

def _other(p: Permit) -> Permit:
    p.classification="OTHER"
    p.qualifies=False
    p.score=0
    p.new_construction_confidence="LOW"
    return p
