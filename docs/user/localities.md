# Localities (User)

Collection managers can review and update locality information within the CMS.

## Accessing Localities
1. Log in to the CMS.
2. Use the navigation menu to open **Localities**.

## Filtering and Reviewing
- Use the filter panel to search by abbreviation, name, or geological time. Geological time filtering accepts either the abbreviations (`M`, `Pi`, `Pe`, `H`) or the full names when typing into the multi-select widget.
- The locality list shows geological time names joined with `/` alongside the number of linked accessions.
- Click a locality abbreviation to open the detail page. The **Locality overview** card displays the selected geological time names with abbreviations provided in the tooltip.
- Select **Print** to open a printable summary. The printout lists localities alphabetically in two columns (`LOCALITY`, `ABR.`, `AGE`) and finishes with an abbreviation legend.

## Editing a Locality
- Select the edit icon on a locality to update the abbreviation, name, or geological time values.
- Save your changes. New localities must be added by an administrator.

## Locality Geometry
- Signed-in users can view the Locality Geometry list on the locality page.
  Collection Managers and superusers can add or edit geometries there.
- Select **Add Geometry** or **Edit** to use the same coordinate, DMS, GeoJSON
  and drawing tools described in [Field Slip geometries](fieldslips.md#field-slip-geometries).
- The Locality Geometry accordion shows a map when the Locality or its related
  Places or Field Slips have geometries explicitly recorded as EPSG:4326.
  The Locality's own geometry is initially visible. Use the map's layer control
  to show geometries of Places in the Locality and, for Collection Managers
  and superusers, Field Slips linked through its accessions. Related layers
  start hidden, even if the Locality has no mappable geometry.
  OpenTopoMap is the default basemap, with
  OpenStreetMap available in the layer selector. Tile requests disclose the
  viewed area and visitor IP to the selected provider.
- Locality geometries recorded as EPSG:4326 also appear on the geography map
  of associated accessions.
