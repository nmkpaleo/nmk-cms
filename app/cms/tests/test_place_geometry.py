from crum import set_current_user
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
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
