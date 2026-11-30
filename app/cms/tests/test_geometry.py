import pytest
from crum import set_current_user
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError

from app.cms.models import (
    Collection,
    FieldSlip,
    Geometry,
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
