# Field slip management

## Field Slip geometries

The Field Slip detail page is available to Curators, Collection Managers and
superusers. Collection Managers and superusers can add or edit geometries;
Curators can view their details. The Geometry accordion below Location opens
when records exist and lists the main geometry first.

1. Select **Add Geometry**, or **Edit** beside an existing record.
2. Select a geometry type. For a Point, choose latitude/longitude entry and
   enter signed decimal degrees (south and west are negative), or select
   **Degrees, minutes and seconds** and enter nonnegative values with a
   hemisphere for each coordinate. The decimal fields update as you type.
   Degrees and minutes must be whole numbers; seconds may be fractional.
   Minutes and seconds must be less than 60, and both must be zero at 90
   degrees latitude or 180 degrees longitude. GeoJSON stores longitude before
   latitude. For Arc 1960 geographic coordinates select EPSG `4210`; for
   Arc 1960 UTM, choose **Easting and northing** and enter metres with the
   appropriate EPSG code: `21036` (36S), `21037` (37S), `21096` (36N),
   or `21097` (37N).
   The form checks the selected code against the Arc 1960 Kenya and Tanzania
   region (EPSG:1122 area of use), not only the zone's own area, because
   UTM zone northings continue past the equator in Kenya. This also applies
   to projected GeoJSON geometries. If coordinates do not fit,
   it shows approximate projected bounds and possible codes, or says that no
   supported code fits. The region is an approximate geographic bounding
   box, not an exact national border. More than one code can match the same
   numbers: confirm the actual zone from the source record or location.
   To account for rounded WGS 84 EPSG bounds and Arc 1960 datum differences,
   this check allows a 0.01-degree boundary margin. It cannot prove the
   real location or establish whether a point is onshore.
3. For other types, choose GeoJSON and enter a geometry object, or set EPSG
   to `4326` and use the drawing map. Draw separate shapes for multi-geometries,
   select **Use drawn geometry**, and then save.
4. Under **Coordinate reference system**, choose **Guided choices** and select
   a datum, system or EPSG code. Selecting a datum limits the available
   systems and codes; selecting a system or EPSG fills the matching choices.
   The EPSG list indicates whether the system is supported on maps. With
   JavaScript disabled, select matching choices or select the system or EPSG
   alone; the server checks the combination.
5. If the CRS is unknown, select **Unknown**. For a non-standard system,
   select **Advanced** and enter its metadata as recorded. Advanced values are
   not checked for consistency. Known supported projected EPSG codes are
   still checked in Advanced mode; unknown and unsupported systems cannot be
   checked against an EPSG area. Existing custom and inconsistent values are
   preserved until changed; review any warning before correcting them.
   Record source, certainty and other metadata only when known. The first
   geometry must be main; making another one main transfers the flag.

Existing projected coordinates outside their EPSG area can be saved unchanged.
The form warns about them and adds a review warning to Geometry Notes once.
Changing their coordinates or EPSG requires the new values to pass validation.
That note remains until an editor removes it, even after correcting the data.
Valid coordinates outside the approximate Kenya map area can be saved, but
the form warns that the current map cannot display them.
For programmatic changes, use the Geometry model's `save()` or `full_clean()`;
Django bulk operations, queryset `update()`, and raw SQL bypass these checks.

Map drawing uses WGS 84 decimal degrees and requires EPSG 4326; drawing
projected or Arc 1960 geographic coordinates is not supported. Detail maps
also show the Arc 1960 systems listed above, using EPSG operation 1284 to
convert a copy to WGS 84 for display. This transformation is intended for
Kenya onshore and has an approximately 6 m stated accuracy; the map caption
identifies converted records and includes original Point coordinates. The
automatic check uses approximate geographic bounds, so confirm that each
location is onshore and within Kenya before relying on the map. Outside-area
or failed conversions are reported, not plotted. Unknown and other coordinate
systems are not mapped. Complex geometries that cannot be
safely edited on the map, including geometries with extra coordinate dimensions
or additional GeoJSON properties, remain editable in GeoJSON. Changing an existing
geometry's type or EPSG requires confirmation and does not convert coordinates.
The map uses OpenTopoMap tiles by default; use the layer selector to switch to
OpenStreetMap. Mapping libraries load from unpkg.com. OpenTopoMap tiles are
available up to zoom level 17 and enlarged at higher zoom levels.
Both maps show a metric scale that updates when you zoom.
Point to a geometry on the detail map to see its type, main status, and any
recorded certainty and source. The detail map initially shows the Field Slip's
own geometry; Collection Managers and superusers can use the layer control to
show Localities and Places of linked accessions. These related layers start
hidden, even if the Field Slip has no mappable geometry.
An empty drawing map opens centered on Kenya;
existing geometries are shown at their recorded location.
Tile requests disclose the viewed area and visitor IP to the selected tile provider.
Map pages send the site's origin (not the page path) as the referrer required
by the tile service. Deployment proxies must not override this policy with
one that suppresses cross-origin referrers.
Internet access and provider attribution are required. The
[OpenTopoMap usage terms](https://opentopomap.org/about) and
[OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/)
apply to their respective layers; maps may be unavailable offline. Manual coordinate and GeoJSON entry
remain available without it. Existing verbatim Field Slip coordinates are not
modified.
The DMS entry option requires JavaScript; decimal coordinate entry remains
available without it.

EPSG `21037` is Arc 1960 / UTM zone 37S, with central meridian 39°E and
false northing 10,000,000 m. A system with central meridian 36°E and false
northing 1,000,000 m is not EPSG 21037 and must not be labelled as such.

## Map page

Signed-in users can open **Map** in the top navigation to see a large map.
Use the layer control to select which entities are displayed. Click a feature to
open a link to its Locality, Place, Accession or Field Slip page in a new tab:

- **Localities** and **Places**: their main geometries.
- **Accessions**: grouped at the main geometry of the accession's Place, or of
  its Locality when the Place has none. Users without Collection Manager,
  Curator or superuser rights see only published accessions.
- **Field Slips**: main geometries, shown only to Collection Managers and
  superusers.

Only geometries in supported coordinate systems are mapped; Arc 1960 values are
converted for display.

## Sedimentary fields and page placement

Field slip detail and edit workflows use the same sedimentary data contract:

- Sedimentary features
- Associated fossil groups
- Preservation states
- Recommended collection methods
- Collection position
- Matrix association
- Surface exposure
- Matrix grain size

For readability, the **Field slip detail** page displays this group in a dedicated sedimentary section before the **Related accessions** section.

In list views, these values are intended for filtering and search criteria. They are not intended to add extra columns to the field slip table.

## Editing and filtering sedimentary data

Collection managers and superusers can now maintain sedimentary data directly on the Field Slip create/edit form.

### What can be edited

- Sedimentary features
- Associated fossil groups
- Preservation states
- Recommended collection methods
- Collection position
- Matrix association
- Surface exposure
- Matrix grain size

### Where this appears

- **Field slip detail page:** sedimentary context appears in its own grouped section before **Related accessions**.
- **Field slip list page:** sedimentary values are exposed as filters in the search panel.
- **Field slip list table:** remains unchanged; sedimentary values are not shown as new columns.

### Filtering behavior

You can combine sedimentary filters with existing field slip filters (collector, date, locality, taxon, and horizon) to narrow records. Multi-select sedimentary filters return each matching field slip once, even when multiple related values match.

## Merging field slips from an accession

Staff users with the **can_merge** permission on field slips can now merge duplicates directly from an accession detail page. This flow keeps you on the accession and automatically refreshes the linked slips after the merge finishes.

1. Open the accession detail page and scroll to the **Related field slips** panel.
2. In the **Merge field slips** form, choose the **Target field slip** you want to keep and the **Source field slip** you want to merge into it. Only slips already linked to the accession appear in the dropdowns.
3. Submit the form. On success, the page redirects back to the accession detail view with an updated list and a confirmation banner. If either slip is not linked or the same record is selected twice, the form shows an error and no changes are applied.

Use the existing "Link existing field slip" and "Create and link new field slip" options in the same panel to manage links without merging.

### Audit trail and rollback expectations

- Every merge records a history row for the target and source field slips via django-simple-history, and the merge engine captures a structured `MergeLog` entry describing how accession links were deduplicated.
- The accession detail page will always redirect back after a merge, so you can immediately review the updated list and its history links.
- To undo a merge, locate the associated `MergeLog` entry and corresponding history version. Recreate the deleted source from the archived snapshot, reapply the pre-merge target state if necessary, and re-link the restored slip to the accession.
- If the merge removed a duplicate `AccessionFieldSlip` link, simply re-add the slip from the **Related field slips** panel after restoration.
