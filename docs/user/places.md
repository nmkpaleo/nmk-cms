# Places (User)

Collection managers can review and update place information within the CMS.

## Accessing Places
1. Log in to the CMS.
2. Use the navigation menu to open **Places**.

## Filtering and Reviewing
- Use the filter panel to search by name, type or locality.
- Click a place to view details and see its higher and lower geography.

## Editing a Place
- Select the edit icon on a place to update its information or relationships.
- Save your changes. Related places must belong to the same locality and higher-level places cannot be linked as part of their own descendants. New places may also be added if required by your workflow.

## Place geometry and fossil finds

The Place overview includes a Geometry accordion with a list and map. All
signed-in users can view Place geometries. Collection Managers and superusers
can add and edit them using the same coordinate, GeoJSON, and drawing tools as
[Field Slip geometries](fieldslips.md#field-slip-geometries).

The map initially shows the Place's own geometry. Use its layer control to show
the Locality and, for Collection Managers and superusers, Field Slip geometries
linked through accessions at the Place. Select **Include lower geography** to
make descendant Place geometries and their linked finds available as well.
Related layers start hidden, even if the Place has no mappable geometry. Field
Slips not linked to an accession at those Places are not shown. Fossil points
use a bone icon; other fossil shapes are purple dashed lines. Point to a shape
to see its caption. Maps support WGS 84 and the Kenyan Arc 1960 systems
described in the [coordinate guidance](fieldslips.md#field-slip-geometries).

The map uses OpenTopoMap by default, with OpenStreetMap available in the layer
selector. Tile requests disclose the viewed area and visitor IP to the
selected provider; see the [Field Slip map guidance](fieldslips.md#field-slip-geometries)
for usage terms and offline limitations.

## Valid Values
- Place type options: `Region`, `Site`, `CollectingArea`, or `square`.
- Relation type options: `partOf`, `synonym`, or `abbreviation`.
