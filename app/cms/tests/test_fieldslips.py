from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from crum import set_current_user
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

# Ensure Django can locate the project settings when the module is executed directly
BASE_DIR = Path(__file__).resolve().parents[3]
APP_DIR = BASE_DIR / "app"
for path in (BASE_DIR, APP_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "app.config.settings")
os.environ.setdefault("DB_ENGINE", "django.db.backends.sqlite3")

if not apps.ready:
    import django

    django.setup()

from cms.filters import FieldSlipFilter
from cms.forms import GeometryForm
from cms.models import (
    Accession,
    AccessionFieldSlip,
    AccessionRow,
    Collection,
    Element,
    FieldSlip,
    Geometry,
    SedimentaryFeature,
    Identification,
    Locality,
    NatureOfSpecimen,
    Storage,
)


class GeometryFormRenderingTests(SimpleTestCase):
    def test_new_geometry_has_empty_geojson(self):
        form = GeometryForm()
        self.assertEqual(form["geometry"].value(), "")

    def test_invalid_geojson_is_preserved(self):
        form = GeometryForm(data={"geometry": "not valid JSON"})
        self.assertEqual(form["geometry"].value(), "not valid JSON")

    def test_existing_geojson_is_preserved(self):
        value = {"type": "Point", "coordinates": [36.8, -1.3]}
        form = GeometryForm(instance=Geometry(pk=1, geometry=value, srs_epsg=4326))
        self.assertEqual(json.loads(form["geometry"].value()), value)


class FieldSlipTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager_group, _ = Group.objects.get_or_create(name="Collection Managers")

    def setUp(self) -> None:
        super().setUp()
        self.user = get_user_model().objects.create_user(
            username="manager",
            email="manager@example.com",
            password="pass1234",
        )
        self.user.groups.add(self.manager_group)
        set_current_user(self.user)

    def tearDown(self) -> None:
        set_current_user(None)
        super().tearDown()

    def create_fieldslip(
        self,
        *,
        field_number: str,
        collector: str | None = "Collector",
        aerial_photo: str | None = None,
    ) -> FieldSlip:
        return FieldSlip.objects.create(
            field_number=field_number,
            collector=collector,
            verbatim_taxon="Taxonus example",
            verbatim_element="Elementus",
            aerial_photo=aerial_photo,
        )

    def create_collection(self, abbreviation: str = "C1", description: str | None = None) -> Collection:
        return Collection.objects.create(
            abbreviation=abbreviation,
            description=description or f"Collection {abbreviation}",
        )

    def create_locality(self, abbreviation: str = "L1", name: str | None = None) -> Locality:
        return Locality.objects.create(
            abbreviation=abbreviation,
            name=name or f"Locality {abbreviation}",
            geological_times=[],
        )

    def create_storage(self, area: str = "Main Area") -> Storage:
        return Storage.objects.create(area=area)

    def create_accession(
        self,
        *,
        fieldslip: FieldSlip,
        specimen_no: int,
        is_published: bool = False,
        taxon: str | None = None,
        element_name: str | None = None,
    ) -> Accession:
        collection = self.create_collection(abbreviation=f"C{specimen_no}")
        locality = self.create_locality(abbreviation=f"L{specimen_no}")
        accession = Accession.objects.create(
            collection=collection,
            specimen_prefix=locality,
            specimen_no=specimen_no,
            accessioned_by=self.user,
            is_published=is_published,
        )

        row = AccessionRow.objects.create(
            accession=accession,
            storage=self.create_storage(area=f"Area {specimen_no}"),
        )

        if taxon:
            Identification.objects.create(accession_row=row, taxon_verbatim=taxon, taxon=taxon)

        if element_name:
            element = Element.objects.create(name=element_name)
            NatureOfSpecimen.objects.create(accession_row=row, element=element)

        AccessionFieldSlip.objects.create(accession=accession, fieldslip=fieldslip)

        return accession


class FieldSlipFilterTests(FieldSlipTestCase):
    def test_filter_matches_partial_field_number(self):
        matching = self.create_fieldslip(field_number="FS-100")
        self.create_fieldslip(field_number="FS-200")

        filterset = FieldSlipFilter(data={"field_number": "100"}, queryset=FieldSlip.objects.all())

        results = list(filterset.qs)
        self.assertEqual(results, [matching])

    def test_filter_by_sedimentary_feature_and_surface_exposure(self):
        feature = SedimentaryFeature.objects.create(
            name="ROOT/BUR FEATURE",
            code="ROOT_BUR_FEATURE",
            category="sedimentary",
        )
        matching = self.create_fieldslip(field_number="FS-201")
        matching.surface_exposure = True
        matching.save(update_fields=["surface_exposure"])
        matching.sedimentary_features.add(feature)

        non_matching = self.create_fieldslip(field_number="FS-202")
        non_matching.surface_exposure = False
        non_matching.save(update_fields=["surface_exposure"])

        filterset = FieldSlipFilter(
            data={
                "sedimentary_features": [str(feature.pk)],
                "surface_exposure": "true",
            },
            queryset=FieldSlip.objects.all(),
        )

        self.assertTrue(filterset.form.is_valid())
        self.assertEqual(list(filterset.qs), [matching])


class FieldSlipGeometryTests(FieldSlipTestCase):
    def create_geometry(self, fieldslip, **overrides):
        values = {
            "target": fieldslip,
            "is_main": True,
            "geometry": {"type": "Point", "coordinates": [36.8, -1.3]},
            "geometry_type": "Point",
        }
        values.update(overrides)
        return Geometry.objects.create(**values)

    def test_manager_sees_compact_geometry_list_and_map(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-1")
        geometry = self.create_geometry(fieldslip, srs_epsg=4326)
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        details = re.search(
            r'<details\b[^>]*id="fieldslip-geometry-accordion"[^>]*>',
            content,
        )
        self.assertIsNotNone(details)
        self.assertRegex(details.group(), r"\bopen\b")
        self.assertIn("36.8", content)
        self.assertContains(response, reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]))
        self.assertContains(response, reverse("fieldslip_geometry_add", args=[fieldslip.pk]))
        self.assertContains(response, 'id="fieldslip-map-data"')
        self.assertNotContains(response, 'name="geometry"')

    def test_map_captions_identify_geometry_and_available_metadata(self):
        fieldslip = self.create_fieldslip(field_number="FS-MAP-CAPTIONS")
        main = self.create_geometry(
            fieldslip, srs_epsg=4326, location_certainty="Medium",
            georeference_sources="<Field notes>",
        )
        other = self.create_geometry(
            fieldslip, is_main=False, srs_epsg=4326, geometry_type="LineString",
            geometry={"type": "LineString", "coordinates": [[36, -1], [37, -2]]},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))
        captions = [item["caption"] for item in response.context["map_geometries"]]

        self.assertEqual(captions, [
            f"Geometry #{main.pk}: Point (Main) | Certainty: Medium | Source: <Field notes>",
            f"Geometry #{other.pk}: LineString",
        ])
        self.assertNotContains(response, "Source: <Field notes>")

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_map_pages_send_origin_only_referrer_policy(self):
        fieldslip = self.create_fieldslip(field_number="FS-MAP-REFERRER")
        self.create_geometry(fieldslip, srs_epsg=4326)
        self.client.force_login(self.user)

        detail = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))
        editor = self.client.get(reverse("fieldslip_geometry_add", args=[fieldslip.pk]))

        self.assertEqual(detail["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(editor["Referrer-Policy"], "strict-origin-when-cross-origin")

    def test_map_pages_load_shared_basemaps_before_map_scripts(self):
        fieldslip = self.create_fieldslip(field_number="FS-MAP-LAYERS")
        self.create_geometry(fieldslip, srs_epsg=4326)
        self.client.force_login(self.user)

        pages = (
            ("fieldslip_detail", "fieldslip_geometry_map.js"),
            ("fieldslip_geometry_add", "fieldslip_geometry_editor.js"),
        )
        for route, script in pages:
            with self.subTest(route=route):
                response = self.client.get(reverse(route, args=[fieldslip.pk]))
                self.assertEqual(response.status_code, 200)
                content = response.content.decode()
                self.assertLess(content.index("fieldslip_geometry_basemap.js"), content.index(script))

    def test_geometry_editor_keeps_decimal_fallback_and_loads_dms_converter(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-DMS")
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_geometry_add", args=[fieldslip.pk]))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertLess(content.index("geometry_dms.js"), content.index("fieldslip_geometry_editor.js"))
        self.assertRegex(content, r'<div id="geometry-dms-fields" hidden>')
        self.assertRegex(
            content,
            r'<input id="geometry-latitude-degrees"[^>]*required disabled>',
        )
        self.assertContains(response, 'id="id_latitude"')
        self.assertContains(response, 'id="id_longitude"')

    def test_empty_geometry_accordion_is_closed_and_between_location_and_aerial_photo(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-2")
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))

        content = response.content.decode()
        location_index = content.index('id="fieldslip-location-heading"')
        geometry_index = content.index('id="fieldslip-geometry-accordion"')
        aerial_index = content.index('id="fieldslip-media-heading"')
        self.assertLess(location_index, geometry_index)
        self.assertLess(geometry_index, aerial_index)
        details = re.search(
            r'<details\b[^>]*id="fieldslip-geometry-accordion"[^>]*>',
            content,
        )
        self.assertIsNotNone(details)
        self.assertNotRegex(details.group(), r"\bopen\b")

    def test_collection_manager_can_add_geometry(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-3")
        self.client.force_login(self.user)
        add_url = reverse("fieldslip_geometry_add", args=[fieldslip.pk])
        initial = self.client.get(add_url).context["form"]
        self.assertEqual(initial["geometry_type"].value(), "Point")
        self.assertTrue(initial["is_main"].value())

        response = self.client.post(
            add_url,
            {
                "is_main": "on",
                "entry_mode": "coordinates",
                "latitude": "-1.3",
                "longitude": "36.8",
                "geometry_type": "Point",
                "notes": "Surveyed location",
            },
        )

        self.assertRedirects(
            response,
            reverse("fieldslip_detail", args=[fieldslip.pk]),
        )
        geometry = fieldslip.geometries.get()
        self.assertTrue(geometry.is_main)
        self.assertEqual(geometry.notes, "Surveyed location")
        self.assertEqual(geometry.geometry["coordinates"], [36.8, -1.3])

    def test_collection_manager_sees_geometry_validation_errors(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-8")
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("fieldslip_geometry_add", args=[fieldslip.pk]),
            {
                "is_main": "on",
                "entry_mode": "geojson",
                "geometry": "not valid JSON",
                "geometry_type": "Point",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("geometry", response.context["form"].errors)
        self.assertFalse(fieldslip.geometries.exists())

    def test_collection_manager_can_edit_geometry(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-4")
        geometry = self.create_geometry(fieldslip, srs_epsg=4326)
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {
                "is_main": "on",
                "entry_mode": "coordinates",
                "latitude": "-1.1",
                "longitude": "37.1",
                "geometry_type": "Point",
                "srs_epsg": "4326",
                "notes": "Updated location",
            },
        )

        self.assertRedirects(
            response,
            reverse("fieldslip_detail", args=[fieldslip.pk]),
        )
        geometry.refresh_from_db()
        self.assertEqual(geometry.notes, "Updated location")
        self.assertEqual(geometry.geometry["coordinates"], [37.1, -1.1])

    def test_non_manager_cannot_add_geometry(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-5")
        regular_user = get_user_model().objects.create_user(
            username="geometry-viewer",
            password="pass1234",
        )
        self.client.force_login(regular_user)

        response = self.client.post(
            reverse("fieldslip_geometry_add", args=[fieldslip.pk]),
            {
                "is_main": "on",
                "entry_mode": "coordinates",
                "latitude": "-1.3",
                "longitude": "36.8",
                "geometry_type": "Point",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(fieldslip.geometries.exists())

    def test_geometry_from_another_fieldslip_cannot_be_edited(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-6")
        another_fieldslip = self.create_fieldslip(field_number="FS-GEO-7")
        geometry = self.create_geometry(another_fieldslip)
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {
                "is_main": "on",
                "entry_mode": "coordinates",
                "latitude": "-1.1",
                "longitude": "37.1",
                "geometry_type": "Point",
            },
        )

        self.assertEqual(response.status_code, 404)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [36.8, -1.3])

    def test_coordinates_are_validated(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-9")
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("fieldslip_geometry_add", args=[fieldslip.pk]),
            {"is_main": "on", "entry_mode": "coordinates", "latitude": "91",
             "longitude": "-181", "geometry_type": "Point"},
        )
        self.assertIn("latitude", response.context["form"].errors)
        self.assertIn("longitude", response.context["form"].errors)
        self.assertFalse(fieldslip.geometries.exists())

    def test_geometry_types_can_be_added_as_geojson(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-TYPES")
        self.client.force_login(self.user)
        shapes = {
            "Point": '{"type":"Point","coordinates":[36,-1]}',
            "MultiPoint": '{"type":"MultiPoint","coordinates":[[36,-1],[37,-2]]}',
            "LineString": '{"type":"LineString","coordinates":[[36,-1],[37,-2]]}',
            "MultiLineString": '{"type":"MultiLineString","coordinates":[[[36,-1],[37,-2]]]}',
            "Polygon": '{"type":"Polygon","coordinates":[[[36,-1],[37,-1],[37,-2],[36,-1]]]}',
            "MultiPolygon": '{"type":"MultiPolygon","coordinates":[[[[36,-1],[37,-1],[37,-2],[36,-1]]]]}',
        }
        for index, (shape, geojson) in enumerate(shapes.items()):
            with self.subTest(shape=shape):
                response = self.client.post(
                    reverse("fieldslip_geometry_add", args=[fieldslip.pk]),
                    {"is_main": "on" if index == 0 else "", "entry_mode": "geojson",
                     "geometry_type": shape, "geometry": geojson, "srs_epsg": "4326"},
                )
                self.assertEqual(response.status_code, 302)
                self.assertTrue(fieldslip.geometries.filter(geometry_type=shape).exists())

    def test_point_edit_preserves_extra_dimensions_and_metadata(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-3D")
        geometry = self.create_geometry(
            fieldslip, srs_epsg=4326,
            geometry={"type": "Point", "coordinates": [36.8, -1.3, 10], "source": "legacy"},
        )
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {"is_main": "on", "entry_mode": "coordinates", "geometry_type": "Point",
             "latitude": "-1.2", "longitude": "36.9", "srs_epsg": "4326"},
        )
        self.assertEqual(response.status_code, 302)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [36.9, -1.2, 10])
        self.assertEqual(geometry.geometry["source"], "legacy")

    def test_unknown_crs_is_not_in_map_and_preserved_on_edit(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-10")
        geometry = self.create_geometry(
            fieldslip,
            geometry={"type": "Point", "coordinates": [36.8, -1.3, 10]},
        )
        self.client.force_login(self.user)
        detail = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))
        self.assertNotContains(detail, 'id="fieldslip-map-data"')
        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {"is_main": "on", "entry_mode": "geojson", "geometry_type": "Point",
             "geometry": '{"type":"Point","coordinates":[36.8,-1.3,10]}',
             "notes": "Updated"},
        )
        self.assertEqual(response.status_code, 302)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [36.8, -1.3, 10])
        self.assertIsNone(geometry.srs_epsg)

    def test_type_and_crs_changes_require_confirmation(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-11")
        geometry = self.create_geometry(fieldslip)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {"is_main": "on", "entry_mode": "geojson", "geometry_type": "LineString",
             "geometry": '{"type":"LineString","coordinates":[[36,-1],[37,-2]]}',
             "srs_epsg": "4326"},
        )
        self.assertIn("confirm_type_change", response.context["form"].errors)
        self.assertIn("confirm_crs_change", response.context["form"].errors)
        self.assertContains(response, 'data-original-epsg=""')
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["type"], "Point")
        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {"is_main": "on", "entry_mode": "geojson", "geometry_type": "LineString",
             "geometry": '{"type":"LineString","coordinates":[[36,-1],[37,-2]]}',
             "srs_epsg": "4326", "confirm_type_change": "on", "confirm_crs_change": "on"},
        )
        self.assertEqual(response.status_code, 302)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["type"], "LineString")
        self.assertEqual(geometry.srs_epsg, 4326)

    def test_projected_geometry_can_be_saved_without_coordinate_conversion(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-UTM")
        geometry = self.create_geometry(
            fieldslip, srs_epsg=32737,
            geometry={"type": "Point", "coordinates": [500000, 9900000]},
            geodetic_datum="Custom datum",
        )
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]),
            {"is_main": "on", "entry_mode": "geojson", "geometry_type": "Point",
             "geometry": '{"type":"Point","coordinates":[500000,9900000]}',
             "srs_epsg": "32737", "geodetic_datum": "Custom datum"},
        )
        self.assertEqual(response.status_code, 302)
        geometry.refresh_from_db()
        self.assertEqual(geometry.geometry["coordinates"], [500000, 9900000])
        self.assertEqual(geometry.geodetic_datum, "Custom datum")
        detail = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))
        self.assertNotContains(detail, 'id="fieldslip-map-data"')

    @override_settings(SECURE_REFERRER_POLICY="same-origin")
    def test_curator_views_details_but_not_map_or_edit(self):
        fieldslip = self.create_fieldslip(field_number="FS-GEO-12")
        geometry = self.create_geometry(fieldslip, srs_epsg=4326, notes="Survey")
        curator = get_user_model().objects.create_user(username="geometry-curator")
        curator.groups.add(Group.objects.get_or_create(name="Curators")[0])
        self.client.force_login(curator)
        detail = self.client.get(reverse("fieldslip_detail", args=[fieldslip.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail["Referrer-Policy"], "same-origin")
        self.assertNotContains(detail, 'id="fieldslip-map-data"')
        self.assertNotContains(detail, reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk]))
        geometry_detail = self.client.get(reverse("fieldslip_geometry_detail", args=[fieldslip.pk, geometry.pk]))
        self.assertContains(geometry_detail, "Survey")
        self.assertEqual(self.client.get(reverse("fieldslip_geometry_edit", args=[fieldslip.pk, geometry.pk])).status_code, 302)


class FieldSlipListPermissionTests(FieldSlipTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.curator_group, _ = Group.objects.get_or_create(name="Curators")
        self.curator = get_user_model().objects.create_user(
            username="curator-user",
            email="curator@example.com",
            password="pass1234",
        )
        self.curator.groups.add(self.curator_group)

        self.regular_user = get_user_model().objects.create_user(
            username="regular-user",
            email="regular@example.com",
            password="pass1234",
        )

    def test_curator_can_access_fieldslip_list(self):
        self.client.force_login(self.curator)

        response = self.client.get(reverse("fieldslip_list"))

        self.assertEqual(response.status_code, 200)

    def test_non_manager_non_curator_is_forbidden(self):
        self.client.force_login(self.regular_user)

        response = self.client.get(reverse("fieldslip_list"))

        self.assertEqual(response.status_code, 403)

    def test_detail_matches_list_permissions(self):
        fieldslip = self.create_fieldslip(field_number="FS-PERMISSION")
        geometry = Geometry.objects.create(
            target=fieldslip,
            is_main=True,
            geometry={"type": "Point", "coordinates": [36, -1]},
        )
        detail_url = reverse("fieldslip_detail", args=[fieldslip.pk])
        geometry_url = reverse("fieldslip_geometry_detail", args=[fieldslip.pk, geometry.pk])
        self.assertEqual(self.client.get(detail_url).status_code, 302)
        self.assertEqual(self.client.get(geometry_url).status_code, 302)
        self.client.force_login(self.regular_user)
        self.assertEqual(self.client.get(detail_url).status_code, 403)
        self.assertEqual(self.client.get(geometry_url).status_code, 403)
        self.client.force_login(self.curator)
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        self.assertEqual(self.client.get(geometry_url).status_code, 200)


class FieldSlipAerialPhotoRenderingTests(FieldSlipTestCase):
    def test_detail_renders_aerial_photo_as_text(self):
        slip = self.create_fieldslip(field_number="FS-101", aerial_photo="AP-007")
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))

        content = response.content.decode()
        self.assertIn("fa-solid fa-map-location-dot", content)
        self.assertIn("AP-007", content)
        self.assertIn("w3-tag w3-light-blue", content)

    def test_detail_shows_fallback_message_when_missing_aerial_photo(self):
        slip = self.create_fieldslip(field_number="FS-102", aerial_photo=None)
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))

        content = response.content.decode()
        self.assertIn("No aerial photo information provided.", content)

    def test_list_filters_by_field_number_and_renders_textual_aerial_photo(self):
        matching = self.create_fieldslip(field_number="FS-103", aerial_photo="AP-103")
        self.create_fieldslip(field_number="FS-200", aerial_photo="AP-200")

        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_list"), {"field_number": matching.field_number})

        content = response.content.decode()
        self.assertIn(matching.field_number, content)
        self.assertIn("AP-103", content)
        self.assertIn("fa-solid fa-map-location-dot", content)
        self.assertIn("w3-tag w3-round w3-light-blue", content)
        self.assertNotIn("FS-200", content)
        self.assertNotIn("AP-200", content)


class FieldSlipAccessionsRenderingTests(FieldSlipTestCase):
    def test_manager_sees_published_and_unpublished_accessions(self):
        slip = self.create_fieldslip(field_number="FS-300")
        published = self.create_accession(
            fieldslip=slip,
            specimen_no=301,
            is_published=True,
            taxon="Equus caballus",
            element_name="Molar",
        )
        unpublished = self.create_accession(
            fieldslip=slip,
            specimen_no=302,
            is_published=False,
            taxon="Canis lupus",
            element_name="Ulna",
        )

        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))

        content = response.content.decode()
        self.assertContains(response, str(published.specimen_no))
        self.assertContains(response, str(unpublished.specimen_no))
        self.assertIn("Equus caballus", content)
        self.assertIn("Canis lupus", content)
        self.assertIn("Accessioned by", content)

    def test_anonymous_user_cannot_access_detail(self):
        slip = self.create_fieldslip(field_number="FS-310")
        self.client.logout()
        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))
        self.assertEqual(response.status_code, 302)

    def test_accession_section_shows_empty_state_when_no_links(self):
        slip = self.create_fieldslip(field_number="FS-320")
        self.client.force_login(self.user)

        response = self.client.get(reverse("fieldslip_detail", args=[slip.pk]))

        self.assertContains(
            response,
            "No related accessions recorded for this field slip.",
        )
