import pytest
from unittest.mock import patch
from crum import set_current_user
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.urls import reverse
from pyproj import Transformer

from cms.geometry_projection import (
    GeometryProjectionError,
    _kenya_transformer,
    geometry_for_map,
    position_in_projected_area,
    possible_projected_epsgs,
    projected_area_bounds,
)
from app.cms.models import (
    Collection,
    FieldSlip,
    Geometry,
    LEGACY_PROJECTED_WARNING,
    Locality,
    Place,
    PlaceType,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return get_user_model().objects.create(username="geometry-editor")


@pytest.fixture(autouse=True)
def cleanup_current_user():
    try:
        yield
    finally:
        set_current_user(None)


@pytest.fixture
def geometry_owners(user):
    set_current_user(user)
    locality = Locality.objects.create(abbreviation="GT", name="Geometry Test")
    place = Place.objects.create(
        locality=locality,
        name="Test Site",
        place_type=PlaceType.SITE,
    )
    field_slip = FieldSlip.objects.create(
        field_number="GT-1",
        verbatim_taxon="Test taxon",
        verbatim_element="Tooth",
        verbatim_latitude="1.25 N",
    )
    return locality, place, field_slip


def make_geometry(owner, **overrides):
    values = {
        "content_type": ContentType.objects.get_for_model(owner),
        "object_id": owner.pk,
        "is_main": True,
        "geometry": {"type": "Point", "coordinates": [36.8, -1.3]},
    }
    values.update(overrides)
    return Geometry(**values)


def test_geometry_supports_locality_place_and_field_slip_with_history(
    user,
    geometry_owners,
):
    set_current_user(user)

    for owner in geometry_owners:
        geometry = make_geometry(owner)
        geometry.full_clean()
        geometry.save()

        assert geometry.target == owner
        geometry.notes = "Digitised from a map"
        geometry.save()
        assert geometry.history.latest().notes == "Digitised from a map"

    assert geometry_owners[2].verbatim_latitude == "1.25 N"


@pytest.mark.parametrize(
    "geojson",
    [
        {"type": "GeometryCollection", "geometries": []},
        {"type": "Point", "coordinates": [181, 0]},
        {"type": "Point", "coordinates": [0, -91]},
        {"type": "LineString", "coordinates": [[0, 0]]},
        {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]],
        },
        {"type": "Point", "coordinates": [True, 0]},
    ],
)
def test_geometry_rejects_invalid_geojson(user, geometry_owners, geojson):
    set_current_user(user)
    geometry = make_geometry(geometry_owners[0], geometry=geojson)

    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()

    assert "geometry" in exc.value.message_dict


def test_geometry_type_must_match_geojson_type(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0],
        geometry_type="Polygon",
    )

    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()

    assert "geometry_type" in exc.value.message_dict


@pytest.mark.parametrize(
    "geojson_type,coordinates",
    [
        ("Point", [0, 0]),
        ("MultiPoint", [[0, 0], [1, 1]]),
        ("LineString", [[0, 0], [1, 1]]),
        ("MultiLineString", [[[0, 0], [1, 1]]]),
        ("Polygon", [[[0, 0], [1, 0], [1, 1], [0, 0]]]),
        ("MultiPolygon", [[[[0, 0], [1, 0], [1, 1], [0, 0]]]]),
    ],
)
def test_geometry_accepts_supported_geojson_types(
    user,
    geometry_owners,
    geojson_type,
    coordinates,
):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0],
        geometry={"type": geojson_type, "coordinates": coordinates},
        geometry_type=geojson_type,
    )

    geometry.full_clean()


def test_non_wgs84_coordinates_are_not_checked_as_longitude_and_latitude(
    user,
    geometry_owners,
):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0],
        geometry={"type": "Point", "coordinates": [500000, 9900000]},
        srs_epsg=32737,
    )

    geometry.full_clean()


@pytest.mark.parametrize("epsg,coordinates", [
    (21036, [700000, 9900000]),
    (21037, [250000, 9900000]),
    (21096, [700000, 100000]),
    (21097, [250000, 100000]),
])
def test_projected_control_points_fit_their_epsg_area(epsg, coordinates):
    assert position_in_projected_area(*coordinates, epsg)
    assert epsg in possible_projected_epsgs(*coordinates)
    west, south, east, north = projected_area_bounds(epsg)
    assert west <= coordinates[0] <= east
    assert south <= coordinates[1] <= north


def test_projected_area_rejects_outside_and_accepts_kenya_tanzania_region():
    assert possible_projected_epsgs(778597, 914835) == []
    assert 21096 in possible_projected_epsgs(250000, 100000)
    # Lodwar, Kenya (about 3.12 N, 35.60 E): southern-zone northing past the equator.
    assert 21037 in possible_projected_epsgs(121956.426593, 10345768.656039)
    assert geometry_for_map(
        {"type": "Point", "coordinates": [121956.426593, 10345768.656039]}, 21037,
    )["coordinates"][1] == pytest.approx(3.12, abs=0.01)
    forward = Transformer.from_crs(4210, 21037, always_xy=True)
    assert position_in_projected_area(*forward.transform(36.0, -1.0), 21037)
    assert not position_in_projected_area(*forward.transform(29.0, -1.0), 21037)
    assert not position_in_projected_area(*forward.transform(36.0, 5.0), 21037)


def test_projected_geometry_rejects_invalid_selected_zone_and_geojson_vertices(user, geometry_owners):
    set_current_user(user)
    owner = geometry_owners[0]
    invalid = make_geometry(
        owner, srs_epsg=21037,
        geometry={"type": "Point", "coordinates": [778597, 914835]},
    )
    with pytest.raises(ValidationError, match="outside the approximate"):
        invalid.full_clean()
    with pytest.raises(ValidationError, match="outside the approximate"):
        invalid.save()
    invalid.srs_epsg = "21037"
    with pytest.raises(ValidationError, match="outside the approximate"):
        invalid.save()

    invalid.geometry = {
        "type": "LineString",
        "coordinates": [[250000, 9900000], [778597, 914835]],
    }
    with pytest.raises(ValidationError, match="No supported Arc 1960 UTM code"):
        invalid.save()
    assert not owner.geometries.exists()


def test_legacy_invalid_projected_geometry_preserves_coordinates_and_appends_warning_once(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0], srs_epsg=21037,
        geometry={"type": "Point", "coordinates": [250000, 9900000]},
        notes="Original notes",
    )
    geometry.save()
    legacy = {"type": "Point", "coordinates": [778597, 914835]}
    Geometry.objects.filter(pk=geometry.pk).update(geometry=legacy)
    geometry.refresh_from_db()
    geometry.full_clean()
    geometry.save(update_fields=("is_main",))
    geometry.refresh_from_db()
    assert geometry.geometry == legacy
    assert geometry.notes == f"Original notes\n\n{LEGACY_PROJECTED_WARNING}"
    geometry.save()
    geometry.refresh_from_db()
    assert geometry.notes.count(LEGACY_PROJECTED_WARNING) == 1

    geometry.geometry = {"type": "Point", "coordinates": [778598, 914835]}
    with pytest.raises(ValidationError, match="outside the approximate"):
        geometry.save()
    geometry.refresh_from_db()
    assert geometry.geometry == legacy


def test_projected_save_update_fields_preserves_notes_and_empty_update_is_noop(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0], srs_epsg=21037,
        geometry={"type": "Point", "coordinates": [250000, 9900000]},
        notes="Original notes",
    )
    geometry.save()
    geometry.geometry = {"type": "Point", "coordinates": [778597, 914835]}
    with pytest.raises(ValidationError, match="outside the approximate"):
        geometry.save(update_fields=("notes",))
    geometry.refresh_from_db()
    assert geometry.geometry["coordinates"] == [250000, 9900000]

    Geometry.objects.filter(pk=geometry.pk).update(
        geometry={"type": "Point", "coordinates": [778597, 914835]},
    )
    geometry.refresh_from_db()
    geometry.notes = "Unsaved notes"
    geometry.save(update_fields=())
    geometry.refresh_from_db()
    assert geometry.notes == "Original notes"
    geometry.notes = "Unsaved notes"
    geometry.save(update_fields=("is_main",))
    geometry.refresh_from_db()
    assert geometry.notes == f"Original notes\n\n{LEGACY_PROJECTED_WARNING}"


def test_projected_validation_reports_unavailable_area(user, geometry_owners, caplog):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0], srs_epsg=21037,
        geometry={"type": "Point", "coordinates": [250000, 9900000]},
    )
    with patch("cms.models.position_in_projected_area", side_effect=GeometryProjectionError("unavailable")):
        with pytest.raises(ValidationError, match="Could not verify"):
            geometry.save()
    assert "Could not check projected geometry area" in caplog.text


def test_admin_reports_legacy_projected_warning_and_blocks_invalid_new_geometry(client, user, geometry_owners):
    user.is_staff = True
    user.is_superuser = True
    user.save()
    set_current_user(user)
    owner = geometry_owners[0]
    geometry = make_geometry(
        owner, srs_epsg=21037,
        geometry={"type": "Point", "coordinates": [250000, 9900000]},
    )
    geometry.save()
    Geometry.objects.filter(pk=geometry.pk).update(
        geometry={"type": "Point", "coordinates": [778597, 914835]},
    )
    client.force_login(user)
    response = client.get(reverse("admin:cms_geometry_change", args=[geometry.pk]))
    assert b"Saving them unchanged adds a review warning" in response.content

    response = client.post(reverse("admin:cms_geometry_add"), {
        "content_type": ContentType.objects.get_for_model(owner).pk,
        "object_id": owner.pk,
        "is_main": "on",
        "geometry_type": "Point",
        "geometry": '{"type":"Point","coordinates":[778597,914835]}',
        "srs_epsg": "21037",
    })
    assert response.status_code == 200
    assert b"outside the approximate EPSG:21037 area" in response.content
    assert Geometry.objects.count() == 1


def test_geometry_requires_a_main_geometry_for_each_owner(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(geometry_owners[0], is_main=False)

    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()

    assert "is_main" in exc.value.message_dict


def test_setting_a_new_main_transfers_main_status_and_tracks_history(
    user,
    geometry_owners,
):
    set_current_user(user)
    owner = geometry_owners[0]
    original = make_geometry(owner)
    original.save()
    alternate = make_geometry(
        owner,
        is_main=False,
        geometry={"type": "Point", "coordinates": [36.9, -1.2]},
    )
    alternate.save()

    alternate.is_main = True
    alternate.save()

    assert list(
        Geometry.objects.filter(
            content_type=ContentType.objects.get_for_model(owner),
            object_id=owner.pk,
            is_main=True,
        )
    ) == [alternate]
    assert original.history.latest().is_main is False


def test_deleting_main_promotes_an_alternate_geometry(user, geometry_owners):
    set_current_user(user)
    owner = geometry_owners[0]
    main = make_geometry(owner)
    main.save()
    alternate = make_geometry(owner, is_main=False)
    alternate.save()

    main.delete()

    alternate.refresh_from_db()
    assert alternate.is_main is True
    assert alternate.history.latest().is_main is True


def test_deleting_geometry_owner_cascades_to_its_geometries(
    user,
    geometry_owners,
):
    set_current_user(user)
    field_slip = geometry_owners[2]
    geometry = make_geometry(field_slip)
    geometry.save()

    field_slip.delete()

    assert not Geometry.objects.filter(pk=geometry.pk).exists()


def test_admin_bulk_delete_preserves_the_main_geometry(
    user,
    geometry_owners,
):
    set_current_user(user)
    owner = geometry_owners[0]
    main = make_geometry(owner)
    main.save()
    alternate = make_geometry(owner, is_main=False)
    alternate.save()

    admin.site._registry[Geometry].delete_queryset(
        None,
        Geometry.objects.filter(pk=main.pk),
    )

    alternate.refresh_from_db()
    assert alternate.is_main is True


def test_admin_bulk_delete_promotes_a_remaining_geometry_after_selected_pair(
    user,
    geometry_owners,
):
    set_current_user(user)
    owner = geometry_owners[0]
    main = make_geometry(owner)
    main.save()
    second = make_geometry(owner, is_main=False)
    second.save()
    third = make_geometry(owner, is_main=False)
    third.save()

    admin.site._registry[Geometry].delete_queryset(
        None,
        Geometry.objects.filter(pk__in=[main.pk, second.pk]),
    )

    third.refresh_from_db()
    assert third.is_main is True


def test_geometry_rejects_unsupported_owner_models(user, geometry_owners):
    set_current_user(user)
    collection = Collection.objects.create(
        abbreviation="GT",
        description="Unsupported geometry owner",
    )
    geometry = make_geometry(collection)

    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()

    assert "content_type" in exc.value.message_dict


def test_geometry_rejects_negative_uncertainty(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0],
        coordinate_uncertainty_in_meters=-1,
    )

    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()

    assert "coordinate_uncertainty_in_meters" in exc.value.message_dict


@pytest.mark.parametrize(
    "epsg,coordinates,expected",
    [
        (4210, [36.8, -1.3], [36.80083066, -1.30258646]),
        (21036, [700000, 9900000], [34.79803382, -0.90698886]),
        (21037, [250000, 9900000], [36.75448378, -0.90673656]),
        (21096, [700000, 100000], [34.79803382, 0.90158141]),
        (21097, [250000, 100000], [36.75448378, 0.90132911]),
    ],
)
def test_kenyan_arc1960_map_control_points(epsg, coordinates, expected):
    source = {"type": "Point", "coordinates": [*coordinates, 15], "source": "field notes"}
    result = geometry_for_map(source, epsg)
    assert result["coordinates"][:2] == pytest.approx(expected, abs=1e-7)
    assert result["coordinates"][2] == 15
    assert result["source"] == "field notes"
    assert source["coordinates"] == [*coordinates, 15]


def test_arc1960_map_conversion_handles_nested_shapes_without_mutating_source():
    source = {
        "type": "Polygon",
        "coordinates": [[[36.8, -1.3, 5], [36.9, -1.3, 6], [36.8, -1.3, 5]]],
    }
    result = geometry_for_map(source, 4210)
    assert result["coordinates"][0][0][:2] == pytest.approx([36.80083066, -1.30258646])
    assert result["coordinates"][0][1][2] == 6
    assert source["coordinates"][0][0] == [36.8, -1.3, 5]


@pytest.mark.parametrize("geometry_type,coordinates", [
    ("Point", [36.8, -1.3]),
    ("MultiPoint", [[36.8, -1.3], [36.9, -1.4]]),
    ("LineString", [[36.8, -1.3], [36.9, -1.4]]),
    ("MultiLineString", [[[36.8, -1.3], [36.9, -1.4]]]),
    ("Polygon", [[[36.8, -1.3], [36.9, -1.4], [36.8, -1.3]]]),
    ("MultiPolygon", [[[[36.8, -1.3], [36.9, -1.4], [36.8, -1.3]]]]),
])
def test_arc1960_map_conversion_preserves_geometry_type(geometry_type, coordinates):
    source = {"type": geometry_type, "coordinates": coordinates}
    result = geometry_for_map(source, 4210)
    position = result["coordinates"]
    while isinstance(position[0], list):
        position = position[0]
    assert result["type"] == geometry_type
    assert position == pytest.approx([36.80083066, -1.30258646], abs=1e-7)


@pytest.mark.parametrize("epsg,coordinates", [
    (4210, [-1.3, 36.8]),
    (4210, [396.8, -1.3]),
    (4210, [30, 0]),
    (21037, [500000, 100000]),
    (4210, [float("inf"), 0]),
    (32737, [500000, 9900000]),
])
def test_map_rejects_unsupported_or_outside_area_coordinates(epsg, coordinates):
    with pytest.raises(GeometryProjectionError):
        geometry_for_map({"type": "Point", "coordinates": coordinates}, epsg)


def test_arc1960_geographic_coordinates_obey_degree_ranges(user, geometry_owners):
    set_current_user(user)
    geometry = make_geometry(
        geometry_owners[0], srs_epsg=4210,
        geometry={"type": "Point", "coordinates": [500000, 0]},
    )
    with pytest.raises(ValidationError) as exc:
        geometry.full_clean()
    assert "geometry" in exc.value.message_dict


def test_missing_kenya_operation_is_not_replaced_with_another(monkeypatch):
    class NoTransformers:
        transformers = []

    _kenya_transformer.cache_clear()
    monkeypatch.setattr("cms.geometry_projection.TransformerGroup", lambda *args, **kwargs: NoTransformers())
    with pytest.raises(GeometryProjectionError, match="transformation is unavailable"):
        geometry_for_map({"type": "Point", "coordinates": [36.8, -1.3]}, 4210)
    _kenya_transformer.cache_clear()
