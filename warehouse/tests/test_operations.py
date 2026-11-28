from unittest import mock

from warehouse.models import Movement, Pallet

from .helpers import LOAD, UNLOAD, WarehouseTestCase


class LoadTests(WarehouseTestCase):
    def test_load_creates_pallet_and_movement_with_normalised_values(self):
        res = self.api_load(pallet_number="p-001", barcode="ab12cd", location=" c3 ")
        self.assertEqual(res.status_code, 201, res.json())
        body = res.json()
        self.assertEqual(body["location"], "C3")
        self.assertEqual(body["pallet"]["pallet_number"], "P-001")
        self.assertEqual(body["pallet"]["barcode"], "AB12CD")
        self.assertEqual(body["pallet"]["status"], "IN_STOCK")
        self.assertEqual(body["pallet"]["loaded_by"], "worker")

        pallet = Pallet.objects.get(pk=body["pallet"]["id"])
        movement = Movement.objects.get(pallet=pallet)
        self.assertEqual((movement.type, movement.location.code, movement.performed_by), ("LOAD", "C3", self.tech))

    def test_admin_can_load(self):
        self.assertEqual(self.api_load(user=self.admin).status_code, 201)

    def test_transfer_point_is_rejected(self):
        res = self.api_load(location="a1")
        self.assertEqual(res.status_code, 400)
        self.assertErrorShape(res, "TRANSFER_POINT")
        self.assertEqual(self.counts(), (0, 0))

    def test_unknown_locations_are_rejected(self):
        for code in ["F9", "Z0", "A6", "C33"]:
            with self.subTest(code=code):
                body = self.assertErrorShape(self.api_load(location=code), "UNKNOWN_LOCATION")
                self.assertIn("location", body["fields"])
        self.assertErrorShape(self.api_load(location=""), "VALIDATION_ERROR")

    def test_occupied_location_is_a_conflict_and_changes_nothing(self):
        self.api_load()
        before = self.counts()
        res = self.api_load(pallet_number="P-002", barcode="BC0002")
        self.assertEqual(res.status_code, 409)
        body = self.assertErrorShape(res, "LOCATION_OCCUPIED")
        self.assertIn("P-001", body["detail"])
        self.assertEqual(self.counts(), before)

    def test_pallet_number_and_barcode_already_in_stock(self):
        self.api_load()
        res = self.api_load(location="D4", barcode="OTHER1")
        self.assertEqual(res.status_code, 409)
        self.assertIn("C3", self.assertErrorShape(res, "PALLET_IN_STOCK")["detail"])
        res = self.api_load(location="D4", pallet_number="P-999")
        self.assertEqual(res.status_code, 409)
        self.assertErrorShape(res, "BARCODE_IN_STOCK")

    def test_number_and_barcode_reusable_after_unload(self):
        first = self.api_load().json()["pallet"]
        self.assertEqual(self.api_unload("C3", first["id"]).status_code, 200)
        self.assertEqual(self.api_load(location="D4").status_code, 201)

    def test_quantity_validation(self):
        for bad in [0, -1, 2.5, "abc", 1_000_001, True, None, ""]:
            with self.subTest(quantity=bad):
                res = self.api_load(quantity=bad)
                self.assertIn("quantity", self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.api_load(quantity=1).status_code, 201)
        self.assertEqual(self.api_load(quantity=1_000_000, location="D4", pallet_number="P-2", barcode="BC0002").status_code, 201)

    def test_text_field_validation(self):
        cases = {
            "pallet_number": ["", "   ", "P 001", "P/001", "x" * 33],
            "barcode": ["", "abc", "12-34-56", "x" * 65],
            "product_name": ["", "    ", "x" * 121],
        }
        for field, values in cases.items():
            for bad in values:
                with self.subTest(field=field, value=bad):
                    res = self.api_load(**{field: bad})
                    self.assertIn(field, self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])
        self.assertEqual(self.counts(), (0, 0))

    def test_missing_fields(self):
        self.as_user(self.tech)
        body = self.assertErrorShape(self.client.post(LOAD, {}, format="json"), "VALIDATION_ERROR")
        self.assertEqual(set(body["fields"]), {"pallet_number", "barcode", "product_name", "quantity", "location"})

    def test_html_in_product_name_is_stored_as_plain_text(self):
        res = self.api_load(product_name="<script>alert(1)</script>")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["pallet"]["product_name"], "<script>alert(1)</script>")

    def test_race_past_the_prechecks_is_still_a_409_not_a_500(self):
        """Simulate two simultaneous loads: the friendly pre-check misses, the DB constraint catches it."""
        self.api_load()
        with mock.patch("warehouse.services._check_load_conflicts"):  # pretend we lost the race
            res = self.api_load(pallet_number="P-002", barcode="BC0002")
        self.assertEqual(res.status_code, 409)
        self.assertErrorShape(res, "LOCATION_OCCUPIED")
        with mock.patch("warehouse.services._check_load_conflicts"):
            self.assertErrorShape(self.api_load(location="D4", barcode="BC0003"), "PALLET_IN_STOCK")
            self.assertErrorShape(self.api_load(location="D4", pallet_number="P-003"), "BARCODE_IN_STOCK")
        self.assertEqual(Pallet.objects.count(), 1)
        self.assertEqual(Movement.objects.count(), 1)  # the failed loads left no diary entries

    def test_auditor_and_anonymous_cannot_load(self):
        self.assertEqual(self.api_load(user=self.auditor).status_code, 403)
        self.as_user(None)
        self.assertEqual(self.client.post(LOAD, self.load_payload(), format="json").status_code, 401)
        self.assertEqual(self.counts(), (0, 0))


class UnloadTests(WarehouseTestCase):
    def setUp(self):
        super().setUp()
        self.pallet_id = self.api_load().json()["pallet"]["id"]

    def test_unload_frees_the_location_and_logs_it(self):
        res = self.api_unload("c3", self.pallet_id)
        self.assertEqual(res.status_code, 200, res.json())
        body = res.json()["pallet"]
        self.assertEqual(body["status"], "UNLOADED")
        self.assertEqual(body["unloaded_by"], "worker")
        self.assertIsNotNone(body["unloaded_at"])
        self.assertFalse(Pallet.objects.filter(location__code="C3", status="IN_STOCK").exists())
        self.assertEqual(list(Movement.objects.order_by("id").values_list("type", flat=True)), ["LOAD", "UNLOAD"])

    def test_admin_can_unload(self):
        self.assertEqual(self.api_unload("C3", self.pallet_id, user=self.admin).status_code, 200)

    def test_free_location_and_transfer_point(self):
        self.assertErrorShape(self.api_unload("D4", self.pallet_id), "LOCATION_EMPTY")
        self.assertEqual(self.api_unload("D4", self.pallet_id).status_code, 409)
        self.assertErrorShape(self.api_unload("A1", self.pallet_id), "TRANSFER_POINT")

    def test_stale_screen_never_unloads_the_wrong_pallet(self):
        # User A saw P-001 in C3. Meanwhile B unloads it and loads P-002 into C3.
        self.api_unload("C3", self.pallet_id, user=self.admin)
        new_id = self.api_load(user=self.admin, pallet_number="P-002", barcode="BC0002").json()["pallet"]["id"]
        # A now confirms the unload of what they saw:
        res = self.api_unload("C3", self.pallet_id)
        self.assertEqual(res.status_code, 409)
        self.assertIn("P-002", self.assertErrorShape(res, "LOCATION_CHANGED")["detail"])
        self.assertEqual(Pallet.objects.get(pk=new_id).status, "IN_STOCK")

    def test_double_unload_is_a_conflict(self):
        self.assertEqual(self.api_unload("C3", self.pallet_id).status_code, 200)
        res = self.api_unload("C3", self.pallet_id)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(Movement.objects.filter(type="UNLOAD").count(), 1)

    def test_compare_and_set_catches_a_concurrent_unload(self):
        """Another request unloaded it between our read and our update."""
        stale = Pallet.objects.get(pk=self.pallet_id)  # still IN_STOCK in memory
        self.api_unload("C3", self.pallet_id, user=self.admin)  # the "other" request wins
        with mock.patch("warehouse.services._in_stock_pallet_at", return_value=stale):
            res = self.api_unload("C3", self.pallet_id)
        self.assertEqual(res.status_code, 409)
        self.assertErrorShape(res, "LOCATION_EMPTY")
        self.assertEqual(Movement.objects.filter(type="UNLOAD").count(), 1)

    def test_pallet_id_is_required_and_must_be_a_positive_integer(self):
        self.as_user(self.tech)
        for payload in [{"location": "C3"}, {"location": "C3", "pallet_id": "abc"}, {"location": "C3", "pallet_id": 0}]:
            with self.subTest(payload=payload):
                res = self.client.post(UNLOAD, payload, format="json")
                self.assertIn("pallet_id", self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])

    def test_auditor_cannot_unload(self):
        self.assertEqual(self.api_unload("C3", self.pallet_id, user=self.auditor).status_code, 403)
        self.assertEqual(Pallet.objects.get(pk=self.pallet_id).status, "IN_STOCK")
