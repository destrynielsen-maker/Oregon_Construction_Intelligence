import unittest
from oregon_permits.models import Permit
from oregon_permits.classify import classify_permit

def p(number="26-012345-000-00-CO", work="New Construction", use="Business", desc="Construct new office", units=None, value=1000000, kind="commercial", authoritative=False):
    return Permit(state="OR",jurisdiction="Portland",permit_number=number,issued_date="2026-08-20",
        permit_type=f"{kind} / {work}",building_use=use,project_name=desc,units=units,valuation=value,
        contractor="Example GC",owner="Example Owner",raw={"report_kind":kind,"work_proposed":work,"type_of_use":use,"description":desc,"source_construction_layer":authoritative})

class Tests(unittest.TestCase):
    def test_commercial_new(self):
        x=p(); classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"COMMERCIAL"); self.assertGreaterEqual(x.score,40)

    def test_multifamily_new(self):
        x=p(use="Apartments/Condos (3 or more units)",desc="Construct new 48 unit apartment",units=48); classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"MULTIFAMILY")

    def test_single_family_new(self):
        x=p(number="26-111111-000-00-RS",use="Single Family Dwelling",desc="Construct new one-family dwelling",kind="residential",value=650000); classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"SINGLE_FAMILY")

    def test_single_family_with_adu_stays_single_family(self):
        x=p(number="22-104491-000-00-RS",use="Single Family Dwelling",desc="New single family residence with basement ADU",units=2,kind="residential",authoritative=True)
        classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"SINGLE_FAMILY")

    def test_standalone_adu_excluded(self):
        x=p(number="26-111112-000-00-RS",use="Accessory Dwelling Unit",desc="New detached ADU",units=1,kind="residential",authoritative=True)
        classify_permit(x)
        self.assertFalse(x.qualifies)

    def test_authoritative_layer_alone_is_not_new_construction_evidence(self):
        x=p(number="26-222222-000-00-RS",work="Construction Permit",use="R-3",desc="Residence",kind="residential",authoritative=True)
        classify_permit(x)
        self.assertFalse(x.qualifies)

    def test_eugene_work_involved_and_standalone_accessory_scopes(self):
        for work, desc in (
            ("Alter Building", "Installation of 2 new gas unit heaters and gas line."),
            ("Alter Building", "New window in exterior living room wall of SFD"),
            ("Grade/Site Work/Fill", "New paved parking lot and site improvements"),
            ("New Building", "New workshop accessory structure"),
            ("New Building", "The Joel ADU for Middle Housing."),
            ("New Building", "Gazebo/Pavilion"),
        ):
            with self.subTest(description=desc):
                permit = p(work=work, use="Single Family Dwelling", desc=desc, kind="residential")
                permit.jurisdiction = "Eugene"
                self.assertFalse(classify_permit(permit).qualifies)

    def test_portland_residential_accessory_types_override_new_construction(self):
        for use, desc in (
            ("Accessory Structure", "SINGLE PDF - New In-Ground Pool"),
            ("Decks, Fences, Retaining Walls", "NEW RETAINING WALL WITH FENCE"),
        ):
            with self.subTest(use=use):
                permit = p(use=use, desc=desc, kind="residential", authoritative=True)
                self.assertFalse(classify_permit(permit).qualifies)

    def test_portland_unit_count_belongs_to_the_permit(self):
        for use, desc, expected in (
            ("Single Family Dwelling", "FULL PDOX BATCH 6 OF 6 UNIT COTTAGE CLUSTER", "SINGLE_FAMILY"),
            ("Townhouse (2 Units)", "NEW 1 OF 2-UNIT TOWNHOUSES ON SHARED LOT", "MULTIFAMILY"),
        ):
            with self.subTest(use=use):
                permit = p(use=use, desc=desc, kind="residential", units=1, authoritative=True)
                self.assertEqual(classify_permit(permit).classification, expected)

    def test_standalone_support_work_does_not_inherit_the_parent_project(self):
        for city, description in (
            ("Bend", "requesting permit for (14) 6 space carports at a 264 unit apartment complex"),
            ("Portland", "PDOX PS: NEW TRASH ENCLOSURE ALONG EXPANDED SCREENED AREA"),
            ("Portland", "New retaining wall for apartment project"),
        ):
            with self.subTest(description=description):
                permit = p(use="Utility", desc=description)
                permit.jurisdiction = city
                self.assertFalse(classify_permit(permit).qualifies)

    def test_primary_building_with_support_work_stays_qualified(self):
        for description in (
            "New office building and trash enclosure",
            "New trash enclosure and storage building",
            "New apartment building with carports",
        ):
            with self.subTest(description=description):
                self.assertTrue(classify_permit(p(desc=description)).qualifies)

    def test_portland_commercial_site_permits_retain_no_primary_building_score(self):
        for description in (
            "PDOX - NEW EXTERIOR CONCRETE PAD AND ANCHORAGE FOR BACKUP GENERATOR.",
            "SINGLE PDF - (2) NEW SHIPPING CONTAINERS FOR STORAGE.",
            "PDOX PS - NEW ROOF COVER OVER EXISTING TRASH ENCLOSURE",
            "Install new light poles for baseball and football fields",
            "Install 3 EV charging stations in existing parking lot",
            "New covered seating deck for food carts",
            "Campus - New 300 sf bike hub structure to serve new residence hall *** w/26-009999-CO",
            "Yards - relocating trash enclosure to serve existing building **submitted w. 26-009999-CO",
        ):
            with self.subTest(description=description):
                permit = classify_permit(p(desc=description, authoritative=True))
                self.assertEqual((permit.qualifies, permit.classification, permit.score), (False, "OTHER", 0))

    def test_portland_utility_scope_and_project_unit_counts(self):
        infrastructure = (
            "Phase 1 - Site infrastructure for 52-unit townhome development, including demolition, "
            "grading, utility installation, and new private driveways *** Reviewed under 24-001234-RS in PDOX ***"
        )
        for scope in (
            infrastructure,
            "PDOX - New 8 FT tall wrought iron fence around existing substation",
            "Single PDF - New chain link fence over 8 ft in height",
            "Single PDF - New trash enclosoure",
            "Single PDF - New concrete slab and anchorage for generator",
        ):
            with self.subTest(scope=scope):
                self.assertFalse(classify_permit(p(desc=scope, use="Utility", authoritative=True)).qualifies)

        for scope in (
            "Pump station - New control building related to the remodel of an existing pump station",
            "New chain link fence and storage building",
            "New concrete slab for generator with a new office",
            "New hydrogen refueling station anchored to a slab",
            infrastructure.replace("utility installation", "utility installation, new dwellings"),
        ):
            with self.subTest(scope=scope):
                self.assertTrue(classify_permit(p(desc=scope, use="Utility", authoritative=True)).qualifies)
        self.assertTrue(classify_permit(p(desc=infrastructure, use="Utility", units=1, authoritative=True)).qualifies)
        self.assertTrue(classify_permit(p(desc=infrastructure, use="Business", authoritative=True)).qualifies)

    def test_independent_new_buildings_keep_their_scope(self):
        for description in (
            "New warehouse with light poles and concrete generator pad",
            "Install new light poles and construct a new office building",
            "New concrete pad and equipment for industrial processing plant",
            "New shipping containers for storage and new fire station building",
            "New apartment building - New bike hub structure to serve new residence hall *** w/26-009999-CO",
            "Convert AGE permit EX-AGE to a temporary hardship dwelling and build new store",
        ):
            with self.subTest(description=description):
                permit = classify_permit(p(desc=description, authoritative=True))
                self.assertTrue(permit.qualifies)
        units = p(desc="New generator pad", units=12, authoritative=True)
        self.assertEqual(classify_permit(units).classification, "MULTIFAMILY")

    def test_bend_inspection_records_and_originals_are_distinct(self):
        for scope, qualifies in (
            ("THIS IS A CLONED PERMIT - USE THIS ONE FOR SCHEDULING INSPECTIONS. "
             "Please refer to the permit PRNC900001 for plans.", False),
            ("This is a cloned permit for the purposes of inspections only. Original permit PRNC900001.", False),
            ("For inspections only, created separate permit for trash enclosure.", False),
            ("THIS IS A CLONED PERMIT - USE THIS ONE FOR THE PLANS AND DOCUMENTS. INSPECTIONS. "
             "Please refer to the permit PRNC900001 FOR SCHEDULING AND APPROVING INSPECTIONS.", True),
            ("This is a cloned permit for the purposes of inspections only. Original permit PRNC900002.", True),
            ("Plans reviewed under this permit. PRNC900001 is a cloned permit for inspections only.", True),
        ):
            with self.subTest(scope=scope):
                permit = p(number="PRNC900002", use="Commercial or Industrial", desc="New hotel. " + scope)
                permit.jurisdiction = "Bend"
                self.assertEqual(classify_permit(permit).qualifies, qualifies)

        house = p(number="PRNC900010", use="Townhome", kind="residential",
                  desc="New townhome on Lot 2 (clone). Plans reviewed under PRNC900009.")
        house.jurisdiction = "Bend"
        self.assertEqual(classify_permit(house).classification, "MULTIFAMILY")

    def test_authoritative_new_structure_qualifies(self):
        x=p(number="26-222223-000-00-RS",work="New Structure",use="R-3",desc="Residence",kind="residential",authoritative=True)
        classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"SINGLE_FAMILY")

    def test_authoritative_commercial_units_promote_to_multifamily(self):
        x=p(work="New Structure",use="R-2",desc="Housing",units=24,kind="commercial",authoritative=True)
        classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"MULTIFAMILY")

    def test_remodel_with_new_finishes_stays_excluded(self):
        x=p(work="Alteration",desc="Remodel office with new finishes",authoritative=True)
        classify_permit(x)
        self.assertFalse(x.qualifies)

    def test_demolition_plus_construct_new_building_qualifies(self):
        x=p(work="New Construction",desc="Demolish existing shed and construct new office building",authoritative=True)
        classify_permit(x)
        self.assertTrue(x.qualifies); self.assertEqual(x.classification,"COMMERCIAL")

    def test_deferred_submittal_excluded(self):
        x=p(number="24-029091-DFS-11-CO",use="Apartments/Condos (3 or more units)",desc="New Jamii Court Apts DFS 11",units=60,authoritative=True); classify_permit(x)
        self.assertFalse(x.qualifies)

    def test_revision_excluded(self):
        x=p(number="25-098533-REV-01-CO",use="Apartments/Condos (3 or more units)",desc="New apartment revision",units=20,authoritative=True); classify_permit(x)
        self.assertFalse(x.qualifies)

    def test_alteration_excluded_without_authoritative_layer(self):
        x=p(work="Alteration",desc="Tenant improvement"); classify_permit(x)
        self.assertFalse(x.qualifies)

if __name__=="__main__": unittest.main()
