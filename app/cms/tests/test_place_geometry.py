from crum import set_current_user
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from cms.models import (
    Accession,
    AccessionFieldSlip,
    Collection,
    FieldSlip,
    Geometry,
    Locality,
    Place,
    PlaceRelation,
    PlaceType,
)
from cms.qc.preview import PreviewAccession


class PlaceGeometryTests(TestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_user(username="place-manager")
        self.manager.groups.add(Group.objects.get_or_create(name="Collection Managers")[0])
        self.viewer = get_user_model().objects.create_user(username="place-viewer")
        set_current_user(self.manager)
        self.locality = Locality.objects.create(abbreviation="PG", name="Geometry locality")
        self.collection = Collection.objects.create(abbreviation="PG", description="Geometry collection")
        self.place = Place.objects.create(
            locality=self.locality, name="Parent", place_type=PlaceType.SITE,
            comment="Place comment",
        )
        self.child = Place.objects.create(
            locality=self.locality, name="Child", place_type=PlaceType.SITE,
            related_place=self.place, relation_type=PlaceRelation.PART_OF,
        )
        self.other = Place.objects.create(
            locality=self.locality, name="Other", place_type=PlaceType.SITE,
        )
        self.addCleanup(set_current_user, None)

    def geometry(self, owner, **overrides):
        values = {
            "target": owner,
            "is_main": True,
            "geometry": {"type": "Point", "coordinates": [36.8, -1.3]},
            "geometry_type": "Point",
            "srs_epsg": 4326,
        }
        values.update(overrides)
        return Geometry.objects.create(**values)

    def slip(self, number, place, specimen_no):
        slip = FieldSlip.objects.create(
            field_number=number, verbatim_taxon="Test taxon", verbatim_element="Tooth",
        )
        accession = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality,
            specimen_no=specimen_no, site=place,
        )
        AccessionFieldSlip.objects.create(accession=accession, fieldslip=slip)
        return slip

    def test_manager_can_add_and_edit_place_geometry(self):
        self.client.force_login(self.manager)
        add_url = reverse("place_geometry_add", args=[self.place.pk])
        add_page = self.client.get(add_url)
        self.assertEqual(add_page["Referrer-Policy"], "strict-origin-when-cross-origin")
        form = add_page.context["form"]
        self.assertTrue(form["is_main"].value())
        self.assertEqual(form["geometry"].value(), "")
        response = self.client.post(add_url, {
            "is_main": "on", "entry_mode": "coordinates", "geometry_type": "Point",
            "latitude": "-1.3", "longitude": "36.8", "srs_epsg": "4326",
        })
        self.assertRedirects(response, reverse("place_detail", args=[self.place.pk]))
        geometry = self.place.geometries.get()
        self.assertEqual(geometry.geometry["coordinates"], [36.8, -1.3])

        edit_url = reverse("place_geometry_edit", args=[self.place.pk, geometry.pk])
        response = self.client.post(edit_url, {
            "is_main": "on", "entry_mode": "coordinates", "geometry_type": "Point",
            "latitude": "-1.2", "longitude": "36.9", "srs_epsg": "4326",
        })
        self.assertRedirects(response, reverse("place_detail", args=[self.place.pk]))
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [36.9, -1.2])
        self.assertEqual(self.client.get(reverse(
            "place_geometry_edit", args=[self.other.pk, geometry.pk],
        )).status_code, 404)

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_viewers_see_place_geometry_but_not_field_slip_find(self):
        geometry = self.geometry(self.place)
        slip = self.slip("SECRET-FIND", self.place, 1)
        self.geometry(slip)
        curator = get_user_model().objects.create_user(username="place-curator")
        curator.groups.add(Group.objects.get_or_create(name="Curators")[0])
        for user in (self.viewer, curator):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("place_detail", args=[self.place.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
                self.assertEqual(len(response.context["map_geometries"]), 1)
                self.assertNotContains(response, "SECRET-FIND")
                self.assertContains(response, reverse("place_geometry_detail", args=[self.place.pk, geometry.pk]))
                self.assertNotContains(response, reverse("place_geometry_edit", args=[self.place.pk, geometry.pk]))
                detail = self.client.get(reverse("place_geometry_detail", args=[self.place.pk, geometry.pk]))
                self.assertEqual(detail.status_code, 200)
                self.assertNotContains(detail, reverse("place_geometry_edit", args=[self.place.pk, geometry.pk]))
                self.assertEqual(self.client.post(reverse("place_geometry_add", args=[self.place.pk]), {}).status_code, 302)
                self.assertEqual(self.client.post(
                    reverse("place_geometry_edit", args=[self.place.pk, geometry.pk]), {},
                ).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("place_detail", args=[self.place.pk])).status_code, 302)
        self.assertEqual(self.client.get(
            reverse("place_geometry_detail", args=[self.place.pk, geometry.pk]),
        ).status_code, 302)

    def test_map_respects_lower_geography_and_deduplicates_find_links(self):
        self.geometry(self.place)
        direct = self.slip("DIRECT", self.place, 1)
        self.geometry(direct)
        duplicate = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality,
            specimen_no=2, site=self.place,
        )
        AccessionFieldSlip.objects.create(accession=duplicate, fieldslip=direct)
        child = self.slip("CHILD", self.child, 3)
        self.geometry(child)
        grandchild = Place.objects.create(
            locality=self.locality, name="Grandchild", place_type=PlaceType.SITE,
            related_place=self.child, relation_type=PlaceRelation.PART_OF,
        )
        descendant = self.slip("GRANDCHILD", grandchild, 6)
        self.geometry(descendant)
        unknown = self.slip("UNKNOWN-CRS", self.place, 4)
        self.geometry(unknown, srs_epsg=None)
        unrelated = self.slip("UNRELATED", self.other, 5)
        self.geometry(unrelated)
        self.client.force_login(self.manager)

        url = reverse("place_detail", args=[self.place.pk])
        direct_response = self.client.get(url)
        entries = direct_response.context["map_geometries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(sum(item.get("kind") == "fieldslip" for item in entries), 1)
        self.assertIn("DIRECT", entries[1]["caption"])
        self.assertNotContains(direct_response, "CHILD")
        self.assertNotContains(direct_response, "UNKNOWN-CRS")
        self.assertNotContains(direct_response, "UNRELATED")

        expanded = self.client.get(url, {"lower_geography": "1"})
        entries = expanded.context["map_geometries"]
        self.assertEqual(len(entries), 4)
        self.assertTrue(any("Field Slip CHILD |" in item["caption"] for item in entries))
        self.assertTrue(any("Field Slip GRANDCHILD |" in item["caption"] for item in entries))
        self.assertEqual(sum("DIRECT" in item["caption"] for item in entries), 1)
        self.assertNotContains(expanded, "UNKNOWN-CRS")
        self.assertNotContains(expanded, "UNRELATED")

    def test_find_map_available_when_place_has_no_geometry(self):
        slip = self.slip("ONLY-FIND", self.place, 1)
        self.geometry(slip)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("place_detail", args=[self.place.pk]))
        self.assertContains(response, 'id="place-geometry-map"')
        self.assertContains(response, "ONLY-FIND")
        self.assertNotContains(response, 'id="place-geometry-accordion" open')
        self.assertLess(response.content.decode().index("Place comment"), response.content.decode().index('id="place-geometry-accordion"'))
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("place_detail", args=[self.place.pk]))
        self.assertNotContains(response, 'id="place-map-data"')
        self.assertNotContains(response, "ONLY-FIND")

    def test_manager_can_add_and_edit_locality_geometry(self):
        other = Locality.objects.create(abbreviation="OP", name="Other locality")
        self.client.force_login(self.manager)
        url = reverse("locality_detail", args=[self.locality.pk])
        empty = self.client.get(url)
        self.assertContains(empty, 'id="locality-geometry-accordion"')
        self.assertNotContains(empty, 'id="locality-geometry-accordion" open')
        self.assertContains(empty, reverse("locality_geometry_add", args=[self.locality.pk]))

        add_url = reverse("locality_geometry_add", args=[self.locality.pk])
        page = self.client.get(add_url)
        self.assertContains(page, "Edit Locality Geometry")
        self.assertEqual(page["Referrer-Policy"], "strict-origin-when-cross-origin")
        data = {
            "is_main": "on", "entry_mode": "coordinates", "geometry_type": "Point",
            "latitude": "-1.3", "longitude": "36.8", "srs_epsg": "4326",
        }
        response = self.client.post(add_url, data)
        self.assertRedirects(response, url)
        geometry = self.locality.geometries.get()
        self.assertEqual(geometry.geometry["coordinates"], [36.8, -1.3])
        self.assertContains(self.client.get(url), 'id="locality-geometry-accordion" open')

        edit_url = reverse("locality_geometry_edit", args=[self.locality.pk, geometry.pk])
        data["longitude"] = "36.9"
        self.assertRedirects(self.client.post(edit_url, data), url)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [36.9, -1.3])
        for route in ("locality_geometry_detail", "locality_geometry_edit"):
            self.assertEqual(self.client.get(reverse(route, args=[other.pk, geometry.pk])).status_code, 404)

    def test_locality_geometry_viewing_and_editing_permissions(self):
        geometry = self.geometry(self.locality)
        curator = get_user_model().objects.create_user(username="locality-curator")
        curator.groups.add(Group.objects.get_or_create(name="Curators")[0])
        superuser = get_user_model().objects.create_superuser(username="locality-superuser")
        detail_url = reverse("locality_geometry_detail", args=[self.locality.pk, geometry.pk])
        edit_url = reverse("locality_geometry_edit", args=[self.locality.pk, geometry.pk])
        add_url = reverse("locality_geometry_add", args=[self.locality.pk])
        for user in (self.viewer, curator):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("locality_detail", args=[self.locality.pk]))
                self.assertContains(response, detail_url)
                self.assertNotContains(response, add_url)
                self.assertNotContains(response, edit_url)
                self.assertContains(self.client.get(detail_url), "Locality Geometry")
                self.assertNotContains(self.client.get(detail_url), edit_url)
                self.assertEqual(self.client.post(add_url, {}).status_code, 302)
                self.assertEqual(self.client.post(edit_url, {}).status_code, 302)
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(add_url).status_code, 200)
        self.assertEqual(self.client.get(edit_url).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(detail_url).status_code, 302)
        self.assertEqual(self.client.get(add_url).status_code, 302)

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_locality_map_shows_wgs84_geometry_to_signed_in_users(self):
        main = self.geometry(self.locality, georeference_sources="<Field notes>")
        other = self.geometry(
            self.locality, is_main=False,
            geometry={"type": "LineString", "coordinates": [[36.8, -1.3], [36.9, -1.4]]},
            geometry_type="LineString",
        )
        self.geometry(self.locality, is_main=False, srs_epsg=None)
        self.geometry(self.locality, is_main=False, srs_epsg=32737)
        place_geometry = self.geometry(self.place)
        for user in (self.viewer, self.manager):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("locality_detail", args=[self.locality.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
                entries = response.context["map_geometries"]
                self.assertEqual(
                    [entry["geometry"] for entry in entries],
                    [main.geometry, other.geometry, place_geometry.geometry],
                )
                self.assertEqual(
                    [(layer["id"], layer["visible"]) for layer in response.context["map_layers"]],
                    [("own", True), ("place", False)],
                )
                self.assertEqual(
                    entries[0]["caption"],
                    f"Locality {self.locality.name} | Geometry #{main.pk}: Point (Main) | Source: <Field notes>",
                )
                self.assertEqual(
                    entries[1]["caption"],
                    f"Locality {self.locality.name} | Geometry #{other.pk}: LineString",
                )
                self.assertNotIn("kind", entries[0])
                self.assertNotIn("layer", entries[0])
                self.assertIn("Source: <Field notes>", entries[0]["caption"])
                self.assertContains(response, 'id="locality-geometry-accordion" open')
                self.assertContains(response, 'id="locality-geometry-map"')
                self.assertContains(response, 'id="locality-map-data"')
                self.assertNotContains(response, "Source: <Field notes>")
                content = response.content.decode()
                self.assertLess(content.index("fieldslip_geometry_basemap.js"), content.index("fieldslip_geometry_map.js"))
        self.client.logout()
        self.assertEqual(self.client.get(reverse("locality_detail", args=[self.locality.pk])).status_code, 302)

    def test_locality_related_layers_respect_links_and_permissions(self):
        self.geometry(self.place)
        self.geometry(self.child)
        self.geometry(self.other, srs_epsg=32737)
        slip = self.slip("LOCAL-FIND", self.place, 20)
        self.geometry(slip)
        duplicate = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=21,
        )
        AccessionFieldSlip.objects.create(accession=duplicate, fieldslip=slip)
        unrelated_locality = Locality.objects.create(abbreviation="UL", name="Unrelated")
        unrelated_place = Place.objects.create(locality=unrelated_locality, name="Unrelated place")
        self.geometry(unrelated_place)
        unrelated_slip = FieldSlip.objects.create(
            field_number="UNRELATED-FIND", verbatim_taxon="Test", verbatim_element="Bone",
        )
        self.geometry(unrelated_slip)
        unrelated_accession = Accession.objects.create(
            collection=self.collection, specimen_prefix=unrelated_locality, specimen_no=22,
        )
        AccessionFieldSlip.objects.create(accession=unrelated_accession, fieldslip=unrelated_slip)
        url = reverse("locality_detail", args=[self.locality.pk])
        self.client.force_login(self.manager)
        response = self.client.get(url)
        entries = response.context["map_geometries"]
        self.assertEqual([entry["layer"] for entry in entries], ["place", "place", "fieldslip"])
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in response.context["map_layers"]],
            [("place", False), ("fieldslip", False)],
        )
        self.assertContains(response, 'id="locality-geometry-map"')
        self.assertEqual(sum("LOCAL-FIND" in entry["caption"] for entry in entries), 1)
        self.assertNotContains(response, "UNRELATED-FIND")
        self.assertNotContains(response, "Unrelated place")
        self.client.force_login(self.viewer)
        response = self.client.get(url)
        self.assertEqual([entry["layer"] for entry in response.context["map_geometries"]], ["place", "place"])
        self.assertNotContains(response, "LOCAL-FIND")

    def test_place_related_layers_follow_lower_geography(self):
        self.geometry(self.place)
        self.geometry(self.locality)
        self.geometry(self.child)
        self.geometry(self.other)
        slip = self.slip("CHILD-LAYER-FIND", self.child, 23)
        self.geometry(slip)
        self.client.force_login(self.manager)
        url = reverse("place_detail", args=[self.place.pk])
        direct = self.client.get(url)
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in direct.context["map_layers"]],
            [("own", True), ("locality", False)],
        )
        expanded = self.client.get(url, {"lower_geography": "1"})
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in expanded.context["map_layers"]],
            [("own", True), ("locality", False), ("place", False), ("fieldslip", False)],
        )
        captions = [entry["caption"] for entry in expanded.context["map_geometries"]]
        self.assertTrue(any("Place Child" in caption for caption in captions))
        self.assertTrue(all(not caption.startswith("Geometry") for caption in captions))
        self.assertTrue(any("CHILD-LAYER-FIND" in caption for caption in captions))
        self.assertFalse(any("Place Other" in caption for caption in captions))
        self.client.force_login(self.viewer)
        viewer = self.client.get(url, {"lower_geography": "1"})
        self.assertNotContains(viewer, "CHILD-LAYER-FIND")
        self.assertNotIn("fieldslip", [layer["id"] for layer in viewer.context["map_layers"]])

    def test_fieldslip_related_layers_are_deduplicated_and_manager_only(self):
        slip = self.slip("RELATED-SLIP", self.place, 24)
        self.geometry(self.locality)
        self.geometry(self.place)
        duplicate = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality,
            specimen_no=25, site=self.place,
        )
        AccessionFieldSlip.objects.create(accession=duplicate, fieldslip=slip)
        self.geometry(self.other)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))
        self.assertContains(response, 'id="fieldslip-geometry-map"')
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in response.context["map_layers"]],
            [("locality", False), ("place", False)],
        )
        self.assertEqual(
            [entry["layer"] for entry in response.context["map_geometries"]],
            ["locality", "place"],
        )
        self.assertNotContains(response, "Place Other")
        set_current_user(self.manager)
        self.geometry(slip)
        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in response.context["map_layers"]],
            [("own", True), ("locality", False), ("place", False)],
        )
        curator = get_user_model().objects.create_user(username="fieldslip-layer-curator")
        curator.groups.add(Group.objects.get_or_create(name="Curators")[0])
        self.client.force_login(curator)
        self.assertNotContains(
            self.client.get(reverse("fieldslip_detail", args=[slip.pk])),
            'id="fieldslip-map-data"',
        )

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_locality_map_is_absent_when_no_geometry_can_be_mapped(self):
        empty = Locality.objects.create(abbreviation="EM", name="Empty locality")
        self.geometry(self.locality, srs_epsg=None)
        self.client.force_login(self.viewer)
        for locality in (empty, self.locality):
            with self.subTest(locality=locality.name):
                response = self.client.get(reverse("locality_detail", args=[locality.pk]))
                self.assertEqual(response["Referrer-Policy"], "same-origin")
                self.assertNotContains(response, 'id="locality-geometry-map"')
                self.assertNotContains(response, "fieldslip_geometry_map.js")
                self.assertContains(response, "Maps support EPSG:4326")

    def test_arc1960_maps_and_find_permissions(self):
        slip = self.slip("ARC-FIND", self.place, 42)
        accession = slip.accession_links.get().accession
        Accession.objects.filter(pk=accession.pk).update(is_published=True)
        locality_geometry = self.geometry(self.locality, srs_epsg=4210)
        place_geometry = self.geometry(
            self.place, srs_epsg=21037,
            geometry={"type": "Point", "coordinates": [250000, 9900000]},
        )
        slip_geometry = self.geometry(slip, srs_epsg=4210)
        self.client.force_login(self.manager)
        for route, pk in (
            ("locality_detail", self.locality.pk),
            ("place_detail", self.place.pk),
            ("fieldslip_detail", slip.pk),
            ("accession_detail", accession.pk),
        ):
            with self.subTest(route=route):
                response = self.client.get(reverse(route, args=[pk]))
                self.assertEqual(len(response.context["map_geometries"]), 3)
                self.assertTrue(all("converted for display" in entry["caption"]
                                    for entry in response.context["map_geometries"]))
                self.assertFalse(response.context["map_projection_errors"])
        for geometry in (locality_geometry, place_geometry, slip_geometry):
            geometry.refresh_from_db()
        self.assertEqual(place_geometry.geometry["coordinates"], [250000, 9900000])
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("accession_detail", args=[accession.pk]))
        self.assertEqual([entry["kind"] for entry in response.context["map_geometries"]],
                         ["locality", "place"])
        self.assertNotContains(response, "ARC-FIND")

    def test_invalid_arc1960_conversion_is_visible_and_logged(self):
        geometry = self.geometry(
            self.locality, srs_epsg=4210,
            geometry={"type": "Point", "coordinates": [30, 0]},
        )
        self.client.force_login(self.viewer)
        with self.assertLogs("cms.views", level="WARNING"):
            response = self.client.get(reverse("locality_detail", args=[self.locality.pk]))
        self.assertEqual(response.context["map_geometries"], [])
        self.assertContains(response, f"Could not display geometry IDs {geometry.pk}")

    def test_related_projection_failure_opens_empty_geometry_accordion(self):
        geometry = self.geometry(
            self.place, srs_epsg=4210,
            geometry={"type": "Point", "coordinates": [30, 0]},
        )
        self.client.force_login(self.viewer)
        with self.assertLogs("cms.views", level="WARNING"):
            response = self.client.get(reverse("locality_detail", args=[self.locality.pk]))
        self.assertContains(response, 'id="locality-geometry-accordion" open')
        self.assertContains(response, f"Could not display geometry IDs {geometry.pk}")

    def test_arc1960_point_entry_preserves_original_coordinates(self):
        self.client.force_login(self.manager)
        url = reverse("place_geometry_add", args=[self.place.pk])
        response = self.client.post(url, {
            "is_main": "on", "entry_mode": "projected", "geometry_type": "Point",
            "easting": "250000", "northing": "9900000", "srs_epsg": "21037",
        })
        self.assertRedirects(response, reverse("place_detail", args=[self.place.pk]))
        geometry = self.place.geometries.get()
        self.assertEqual(geometry.geometry["coordinates"], [250000, 9900000])
        geometry.geometry["coordinates"].append(12)
        set_current_user(self.manager)
        geometry.save()
        edit_url = reverse("place_geometry_edit", args=[self.place.pk, geometry.pk])
        self.assertEqual(self.client.get(edit_url).context["form"]["entry_mode"].value(), "projected")
        response = self.client.post(edit_url, {
            "is_main": "on", "entry_mode": "projected", "geometry_type": "Point",
            "easting": "260000", "northing": "9900000", "srs_epsg": "21037",
        })
        self.assertRedirects(response, reverse("place_detail", args=[self.place.pk]))
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [260000, 9900000, 12])
        response = self.client.post(edit_url, {
            "is_main": "on", "entry_mode": "projected", "geometry_type": "Point",
            "easting": "260000", "northing": "9900000", "srs_epsg": "21036",
        })
        self.assertFormError(response.context["form"], "confirm_crs_change",
                             "Confirm the coordinate system change.")

    def test_arc1960_geographic_point_entry_and_invalid_projected_crs(self):
        self.client.force_login(self.manager)
        url = reverse("place_geometry_add", args=[self.place.pk])
        invalid = self.client.post(url, {
            "is_main": "on", "entry_mode": "projected", "geometry_type": "Point",
            "easting": "250000", "northing": "9900000", "srs_epsg": "4326",
        })
        self.assertFormError(invalid.context["form"], "entry_mode",
                             "Select a supported Arc 1960 UTM EPSG code. Possible codes "
                             "within their approximate EPSG areas of use: EPSG:21036, EPSG:21037. "
                             "Confirm the correct zone from the source or location.")
        response = self.client.post(url, {
            "is_main": "on", "entry_mode": "coordinates", "geometry_type": "Point",
            "latitude": "-1.3", "longitude": "36.8", "srs_epsg": "4210",
        })
        self.assertRedirects(response, reverse("place_detail", args=[self.place.pk]))
        self.assertEqual(self.place.geometries.get().geometry["coordinates"], [36.8, -1.3])

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_accession_map_uses_only_direct_owners_and_wgs84_geometries(self):
        slip = self.slip("DIRECT-FIND", self.place, 10)
        accession = slip.accession_links.get().accession
        accession.comment = "Accession geography comment"
        accession.save()
        locality_geometry = self.geometry(self.locality)
        place_geometry = self.geometry(self.place)
        self.geometry(self.locality, is_main=False, srs_epsg=None)
        self.geometry(self.place, is_main=False, srs_epsg=32737)
        slip_geometry = self.geometry(slip)
        second = FieldSlip.objects.create(
            field_number="SECOND-FIND", verbatim_taxon="Test taxon", verbatim_element="Bone",
        )
        AccessionFieldSlip.objects.create(accession=accession, fieldslip=second)
        second_geometry = self.geometry(
            second, geometry={"type": "Point", "coordinates": [37.1, -1.4]},
        )
        self.geometry(slip, is_main=False, srs_epsg=None)
        unrelated = self.slip("OTHER-FIND", self.other, 11)
        self.geometry(unrelated)
        superuser = get_user_model().objects.create_superuser(username="accession-map-superuser")
        self.client.force_login(self.manager)

        response = self.client.get(reverse("accession_detail", args=[accession.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
        entries = response.context["map_geometries"]
        self.assertEqual([entry["kind"] for entry in entries], ["locality", "place", "fieldslip", "fieldslip"])
        self.assertEqual(
            [(layer["id"], layer["visible"]) for layer in response.context["map_layers"]],
            [("locality", True), ("place", True), ("fieldslip", True)],
        )
        self.assertEqual(
            [entry["geometry"] for entry in entries],
            [locality_geometry.geometry, place_geometry.geometry, slip_geometry.geometry, second_geometry.geometry],
        )
        self.assertIn(f"Locality {self.locality.name}", entries[0]["caption"])
        self.assertIn(f"Place {self.place.name}", entries[1]["caption"])
        self.assertIn("DIRECT-FIND", entries[2]["caption"])
        self.assertIn("SECOND-FIND", entries[3]["caption"])
        self.assertFalse(any("OTHER-FIND" in entry["caption"] for entry in entries))
        content = response.content.decode()
        self.assertLess(content.index("Accession geography comment"), content.index('id="accession-geography-row"'))
        self.assertContains(response, reverse("locality_detail", args=[self.locality.pk]))
        self.assertContains(response, reverse("place_detail", args=[self.place.pk]))
        self.assertContains(response, 'id="accession-map-data"')
        self.assertContains(response, "fieldslip_geometry_map.js")
        self.client.force_login(superuser)
        superuser_response = self.client.get(reverse("accession_detail", args=[accession.pk]))
        self.assertEqual(len(superuser_response.context["map_geometries"]), 4)

    def test_accession_map_excludes_find_geometry_for_non_managers(self):
        slip = self.slip("PRIVATE-FIND", self.place, 12)
        accession = slip.accession_links.get().accession
        Accession.objects.filter(pk=accession.pk).update(is_published=True)
        self.geometry(self.locality)
        self.geometry(self.place)
        self.geometry(slip, geometry={"type": "Point", "coordinates": [37.987654, -1.987654]})
        curator = get_user_model().objects.create_user(username="accession-map-curator")
        curator.groups.add(Group.objects.get_or_create(name="Curators")[0])
        for user in (self.viewer, curator):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("accession_detail", args=[accession.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    [entry["kind"] for entry in response.context["map_geometries"]],
                    ["locality", "place"],
                )
                self.assertNotContains(response, "PRIVATE-FIND")
                self.assertNotContains(response, "37.987654")

    def test_overview_map_requires_login_and_nav_link(self):
        url = reverse("geometry_map")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.viewer)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertContains(response, f'href="{url}"')
        self.assertEqual(
            [layer["id"] for layer in response.context["map_layers"]],
            ["locality", "place", "accession"],
        )

    def test_overview_map_entities_and_visibility(self):
        slip = self.slip("MAP-FIND", self.place, 20)
        hidden = slip.accession_links.get().accession
        Accession.objects.filter(pk=hidden.pk).update(is_published=False)
        shown = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=21,
        )
        Accession.objects.filter(pk=shown.pk).update(is_published=True)
        self.geometry(self.locality)
        self.geometry(self.place, geometry={"type": "Point", "coordinates": [37.1, -1.4]})
        self.geometry(self.place, is_main=False, geometry={"type": "Point", "coordinates": [37.2, -1.5]})
        self.geometry(slip, geometry={"type": "Point", "coordinates": [37.987654, -1.987654]})
        expectations = {
            self.viewer: (["locality", "place", "accession"], "PG 21", "PG 20"),
            self.manager: (["locality", "place", "accession", "accession", "fieldslip"], "PG 20", None),
        }
        for user, (kinds, present, absent) in expectations.items():
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("geometry_map"))
                entries = response.context["map_geometries"]
                self.assertEqual([entry["kind"] for entry in entries], kinds)
                self.assertEqual(sum(entry["kind"] == "place" for entry in entries), 1)
                self.assertTrue(all(layer["visible"] for layer in response.context["map_layers"]))
                self.assertContains(response, 'id="overview-geometry-map"')
                self.assertContains(response, present)
                for entry in entries:
                    self.assertTrue(entry["links"])
                    self.assertTrue(all(link["id"] and link["kind"] == entry["kind"] for link in entry["links"]))
                    segments = {
                        "locality": "localities", "place": "places",
                        "accession": "accessions", "fieldslip": "fieldslips",
                    }
                    for link in entry["links"]:
                        self.assertEqual(
                            reverse(f"{link['kind']}_detail", args=[link["id"]]),
                            f"/{segments[link['kind']]}/{link['id']}/",
                        )
                if absent:
                    self.assertNotContains(response, absent)
                    self.assertNotContains(response, "37.987654")

    def test_overview_map_places_accession_at_place_else_locality(self):
        with_place = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=30, site=self.place,
        )
        without_geometry = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=31, site=self.other,
        )
        Accession.objects.filter(pk__in=[with_place.pk, without_geometry.pk]).update(is_published=True)
        self.geometry(self.locality)
        self.geometry(self.place, geometry={"type": "Point", "coordinates": [37.1, -1.4]})
        self.client.force_login(self.viewer)
        entries = self.client.get(reverse("geometry_map")).context["map_geometries"]
        accessions = [entry for entry in entries if entry["kind"] == "accession"]
        self.assertEqual(len(accessions), 2)
        by_point = {tuple(entry["geometry"]["coordinates"]): entry["caption"] for entry in accessions}
        self.assertIn("PG 30", by_point[(37.1, -1.4)])
        self.assertIn("PG 31", by_point[(36.8, -1.3)])

    def test_overview_map_distinguishes_accession_instances(self):
        first = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=40,
        )
        second = Accession.objects.create(
            collection=self.collection, specimen_prefix=self.locality, specimen_no=40, instance_number=2,
        )
        Accession.objects.filter(pk__in=[first.pk, second.pk]).update(is_published=True)
        self.geometry(self.locality)
        self.client.force_login(self.viewer)
        entries = self.client.get(reverse("geometry_map")).context["map_geometries"]
        links = next(entry for entry in entries if entry["kind"] == "accession")["links"]
        self.assertEqual(len({link["label"] for link in links}), 2)
        self.assertIn("(#2)", [link["label"] for link in links][1])

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_accession_map_handles_missing_site_and_no_visible_geometry(self):
        slip = self.slip("FIND-WITHOUT-SITE", None, 13)
        accession = slip.accession_links.get().accession
        Accession.objects.filter(pk=accession.pk).update(is_published=True)
        self.geometry(slip)
        url = reverse("accession_detail", args=[accession.pk])
        self.client.force_login(self.viewer)
        response = self.client.get(url)
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertContains(response, "No mappable geometry recorded.")
        self.assertNotContains(response, 'id="accession-map-data"')
        self.client.force_login(self.manager)
        response = self.client.get(url)
        self.assertContains(response, 'id="accession-map-data"')
        self.assertEqual(response.context["map_geometries"][0]["kind"], "fieldslip")
        self.assertEqual(response.context["map_layers"][0]["visible"], True)

    def test_qc_preview_does_not_link_unsaved_accession_or_show_map(self):
        preview = PreviewAccession(
            collection_abbr="PG", prefix_obj="Unresolved locality", specimen_no=14,
            site_area="Unresolved site", type_status=None, comment=None, accessioned_by=None,
        )
        content = render_to_string("cms/partials/accession_preview_panel.html", {
            "accession": preview, "preview_mode": True, "user": AnonymousUser(),
            "taxonomy": {},
        })
        self.assertIn("Unresolved locality", content)
        self.assertIn("Unresolved site", content)
        self.assertNotIn('id="accession-geography-row"', content)
