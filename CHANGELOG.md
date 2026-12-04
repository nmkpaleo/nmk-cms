# Changelog

## Unreleased

- Add click-through links on Map features that open the Locality, Place, Accession or Field Slip in a new tab.

- Move geometries to the target when merging Places or Field Slips; the target keeps its main geometry and incoming main flags are cleared.

- Add a Map page in the top navigation showing selectable Localities, Places, Accessions and Field Slips, following existing visibility rules.

- Validate supported Arc 1960 projected coordinates against EPSG areas, suggest possible zones, and preserve flagged legacy geometries.

- Identify the Locality by name in its geometry map hover captions.

- Suggest possible Arc 1960 UTM EPSG codes for entered coordinates using approximate Kenya map bounds.

- Guide geometry datum, coordinate system and EPSG selection while retaining unknown and custom metadata.

- Support Kenya onshore Arc 1960 Point entry and display on geometry maps while preserving original coordinates.

- Show permitted Field Slip geometries by default on Accession maps.

- Allow related Locality, Place and Field Slip geometry layers to be selected on detail maps.

- Show mappable geometries on the Locality detail page.

- Show a geography map on accession pages and add Locality Geometry management.

- Support degrees, minutes, seconds, and hemisphere entry for Point geometries, with responsive side-by-side controls and conversion to decimal degrees.

- Add Place geometry editing and maps, including linked Field Slip finds for Collection Managers.

- Label Field Slip geometries on map hover, start empty drawing maps closer to Kenya, and leave new GeoJSON fields empty.

- Default Field Slip maps to OpenTopoMap, with OpenStreetMap available in a layer selector.

- Show a metric scale on Field Slip geometry maps.

- Send an origin-only referrer from Field Slip map pages as required by the OpenStreetMap tile service.

- Add historically tracked Geometry records for Locality, Place, and Field Slip GeoJSON locations, with coordinate metadata, validation, and admin management. Field Slip details now require Curator or Collection Manager access and include a compact Geometry list, entry pages, and an EPSG:4326 map for Collection Managers; verbatim coordinates are preserved.

- Show available DOIs as links in the References list and as the last field in Reference metadata, opening the DOI resolver in a new tab. Filter and sort the References list by DOI.

- Add PDF uploads to Reference details and the References admin, with Collection Manager access, PDF validation, and files stored in per-reference folders.

- Limit ID-based Identification updates to `verbatim_identification`, `taxon_verbatim`, `identification_qualifier`, and `identification_remarks`, while keeping new-record imports on the accession-row search workflow.

- Include Element IDs in admin exports and use them to match imports; parent Elements continue to match by name.

- Read the NOW export's `subspecies_name` column into the existing infraspecific epithet field when synchronizing taxa.

- Show the locality abbreviation and name (for example `AB - Amboseli`) in the **Specimen prefix** dropdown on the accession form (#452); the label code was unreachable and the Site dropdown now also shows its place type.

- Add **Invalid names** and **Potential names** checkboxes to the taxonomy identification cleanup report, to find names that can never match GBIF/NOW (numbers, special characters, more than three words) separately from one-to-three-word names that may be unsynced or misspelled.

- Make **Sync Taxa Now** query only names GBIF/NOW can match: Taxon (free text) values with numbers, special characters or more than three words (after stripping `subsp.`/`var.`) are skipped and listed in the preview, qualifiers such as `cf.`, `aff.`, `sp.`, `gen.` and `indet.` are stripped for lookup and appended to the identification qualifier, and field-slip names are no longer a sync source.

- Add a bulk "Merge duplicate references" button to the Accession references admin that merges records sharing the same accession and reference into the lowest-ID record, combining pages in ascending order and reporting any failures.

- Add a Reference admin tool to split pipe-delimited citations into separate title, first-author and citation values, extracting part-specific years and leaving missing years blank while preserving accession and identification links.

- Add pagination and the basic Accessions list fields to referenced accessions on Reference details, while preserving publication visibility and staff-only accessioned-by data.

- Sort the taxonomy identification cleanup report by same-taxon count, highest first.

- Ignore self-referential taxonomy synonym records so cleanup retains accepted taxa and repairs invalid local self-links.

- Add Storage cleaning and merging in the admin, including supported label normalization, pipe-delimited deduplication, relation preservation, parent conflict choices, and `-Undefined` fallback parents.
- Add an accession-list storage filter for superusers and Collection Managers, and sort the Storage admin list by Area by default.

- Add a per-identification **Try taxonomy sync** action to the taxonomy cleanup report, with targeted NOW/GBIF matching, global linkage for the normalized taxon name, and visible success/failure messages.
- Cache successful NOW taxonomy exports through Django's configured cache backend, with a configurable one-hour default TTL, to reduce repeated downloads during targeted syncs.

- Roll back OpenAI billing snapshot replacements when the UI synchronization deadline expires, and avoid waiting for billing row locks where supported.

- Show unavailable billing costs instead of zero when a selected date range falls entirely after the current UTC date.

- Add a permission-controlled **Synchronize OpenAI costs** button to the usage report, with progress feedback, preserved filters, safe error messages, and a shorter request budget for browser-triggered syncs.

- Replace the ChatGPT usage report's primary cost estimate with synchronized OpenAI project costs; add verified credit balances, top-ups, estimated days remaining, and low-credit warnings. Requires migration 0091, billing credentials, and a scheduled cost sync.
- Require agents to create a feature branch before coding and submit changes through a pull request instead of working directly on `main`.

- Accept scan filenames in YYMMDDHHMMSSN.png format with variable-length numeric suffixes and Nairobi timestamp-based scanning-session lookup.

- Harden taxonomy sync preview handling: normalize blank ranks and legacy names, record identification relinks, retain GBIF response hashes, and tolerate malformed GBIF data.
- Address taxonomy review findings: source-aware taxonomy import/export relations, bounded concurrent GBIF lookups, source-specific IDs, related-record locks, historical identity backfill (migration 0090), and IDs that fit long NOW names.
- Fix taxonomy sync synonym creation and updates on databases where bulk inserts do not return primary keys.
- Apply the reviewed taxonomy preview without refetching sources, save valid taxa despite independent data errors, display apply failures, and support long NOW authorship with migration 0089.
- Limit taxonomy sync to locally recorded taxa, add GBIF with NOW priority for mammals, preserve links across source changes, and consolidate duplicate name/rank records with migration 0088.
- Require hash-verified Python dependency locks in CI, staging/production quality checks, and optional CPU inference validation; restore the Torch/Torchvision import and CPU operation smoke check.
- Add OpenSSF Scorecard analysis and publish maximum-mode provenance and SPDX SBOM attestations with staging and production container images.
- Remove request-derived post-merge redirects to resolve CodeQL alert #25.
- Upgrade the optional CPU-only Torch stack to torch 2.13.0 and torchvision 0.28.0 to resolve GHSA-rrmf-rvhw-rf47.
- Gate staging and production image publishing through restricted GitHub environments.
- Document the GitHub pull-request, CI, dependency-security, release, and emergency-bypass workflow; refresh the root project overview and Django 5.2 guidance.
- Add specimen page approval media-location synchronization guidance across user/admin/development docs, including operator checks, staged reconciliation rollout, rollback procedures, and known legacy-path limitations.
- Add FieldSlip sedimentary editing and filtering support across detail, edit, and list workflows, including grouped sedimentary detail layout, deduplicated M2M list filtering, queryset loading optimizations, and regression coverage for ordering/save/filter paths (FS-SED-001 to FS-SED-007).
- Implement Field-slip OCR/QC delivery tasks FS-002 through FS-006, including strict OCR prompt contract, normalized approval ingestion with relation mapping, expanded QC review controls, admin/filter hardening, and staging rollback runbook guidance.
- Add CI/rollout/rollback runbook details for Side/Portion inference, including coverage+migration gates, runtime toggle guidance, and staging token verification matrix.
- Validate inferred specimen Side/Portion compatibility across Nature Of Specimen admin rendering, history auditing, and specimen-list queue filter flows.
- Preserve active GET filters in shared list pagination links so next/previous navigation keeps filtered result sets on pages like Accessions and Localities, with updated user/admin/development rollout and rollback guidance.
- Document tooth-marking dependency rollout and rollback runbooks across user/admin/development guides, including operational checks for optional CPU inference updates (TM-006).
- Surface tooth-marking QC evidence in page review/admin (raw vs corrected element + detections), add the `tooth_marking_debug` management command with overlay output, and document flags/dependencies/fallback behavior across user/admin/developer guides (TM-009).
- Add FEATURE_REVIEW_UI_ENABLED rollout gate for specimen list review UI endpoints and document user/admin/developer review workflow operations.
- Add specimen list OCR staging, row extraction queues, and review tooling with feature-flagged rollout guidance.
- Add admin support for specimen list PDF ingestion, including requeue controls for failed splits and admin guidance.
- Document specimen list ingestion rollout, review workflows, and operational runbooks.
- Add offline processing guidance for specimen list PDF splitting in production environments.
- Clarify the developer planning and coding prompts with refreshed dependency snapshots, PR messaging guidance, and documentation hygiene notes for Django 5.2.
- Document the Django 5.2 LTS upgrade with updated dependency expectations, host/CSRF configuration guidance, auth tightening, and rollback steps across user, admin, and developer docs.
- Harden Docker deployment assets for Django 5.2 with Gunicorn tuning defaults, compose environment alignment, and CI compile checks before image builds.
- Enable Element merge support by adding MergeMixin wiring, FIELD_SELECTION defaults, and merge permissions for staff.
- Finalise Element merge QA with dry-run safety tests, rollback guidance across user/admin/developer docs, and consolidated coverage commands.
- Document FieldSlip merge auditing, rollback guidance, and the accession-level merge flow for staff with the can_merge permission.
- Document the Accession Reference merge flow, including field-selection defaults, same-accession safeguards, and admin/user guidance.
- Update accession detail pages to hide Comments from anonymous visitors while hyperlinking reference titles; adjust locality
  detail heading to show “Associated published accessions” for unauthenticated users while retaining the existing heading for
  signed-in users (template regression tests added).
- Document manual QC import taxonomy mapping so `taxon_verbatim` captures the lowest supplied taxon and qualifiers from upload spreadsheets.
- Document that the dashboard disables the Create single accession action when a collection manager lacks an active accession number series, while leaving the Generate batch shortcut unchanged.
- Document the dashboard Generate batch shortcut for accession number series, including access rules for collection managers and the self-service workflow that redirects to the accession wizard once numbers are reserved.
- Record the accession wizard update that shows specimen numbers as display-only text while preserving the selected value through submission.
- Fix Drawer Register edit form taxonomy queryset errors and surface Locality/Taxon cards on the drawer detail page; update user/admin guidance accordingly (CMS-001, CMS-003, CMS-005).
- Document the unified identification taxonomy workflow, including cleaned vs verbatim taxon fields, automatic controlled-record linking, and rollback steps for the migration (CMS-TAX-UNIFY).
- Automate dependency snapshots in the development planning and coding prompts via `docs/scripts/update_prompts.py`, including supporting tests and maintenance docs (T3).
- Document Drawer Register admin export behavior to clarify that taxa values use the primary taxon name (T3.2).
- Document geological time support across locality workflows, including admin import/export guidance, printable reporting expectations, and pytest coverage notes (T3).
- Standardise CMS list and detail templates on semantic W3.CSS layouts, refreshed Font Awesome icons, and updated template tests; document the patterns in user and developer guides (T2).
- Document the accession detail layout restructure and hover media preview workflow across user, admin, and developer guides (T5).
- Record the accession field slip modal overlay fix, including accessibility updates to close Select2 dropdowns and hide background content while the dialog is open (CMS-ACC-UI-004).
- Capture the accession detail QA checklist, coverage command, and rollout/rollback guidance following the layout restructure (T6).
- Document the accession row print card workflow, including taxonomy fallback handling, print controls, and permission parity with edit actions, in the user guide (T6).
- Document the accession detail **Merge references** UI for collection managers, aligned with the admin FIELD_SELECTION merge strategy and audit trail (T5).
- Add QR codes to accession row print cards (big and small) so printouts link back to the specimen detail page, rendered
  server-side with the django-qr-code integration and paired with in-page print controls.
- Add a reusable Field Slip related accessions section and document the visibility rules for collection managers and superusers (T4).
- Expand CMS template audit with W3.CSS layout dependency summary and upload-view gaps in `docs/development/frontend-guidelines.md` (T1).
- Add end-user, admin, and developer documentation for the NOW taxonomy sync workflow and record the feature in the changelog (T5).
- Refactor CMS form templates and dashboards to share the W3.CSS base form card, refreshed role tiles, and accessibility-focused regression tests; update user/admin/dev guides accordingly (T3).
- Standardise django-simple-history tables and the Media QC history page on shared W3.CSS partials with filter controls, pagination, and documentation updates (T4).
- Refresh the primary navigation with a flex-aligned W3.CSS toolbar so the logo, links, and auth controls share one desktop row, reuse consistent nav button styling, and update developer docs plus template regression tests (T1).
- Adopt W3.CSS styling for list filters, inventory session controls, and report layouts, trim legacy selectors from `style.css`, expand developer docs, and add widget-class regression tests.
- Add admin classification controls and guidance for specimen list pages, including requeue actions and queue metadata.
- Document specimen list page classification routing, queue operations, and rollback guidance.
- Add operational runbook steps for running specimen list page classification jobs in PythonAnywhere and Docker environments.
- Convert the admin merge workflow and reporting dashboards to W3.CSS-only markup, drop bespoke CSS bundles, refresh merge tooling JS, and document the new patterns.
- Consolidate residual custom CSS to navigation, Select2, and drag-handle helpers while migrating account entrance flows to W3.CSS cards and backfill template tests plus docs covering the W3 regression expectations.
- Add regression tests for the refreshed allauth templates (including ORCID CTA and skull hero) and document the W3.CSS requirements across user, admin, and developer guides (T6).
- Document FieldSlip merge deduplication, including admin messaging and developer guidance for relation conflict handling, and update merge-tool docs accordingly (T5).
- Record FieldSlip merge QA execution results, lint/test observations, and rollout guidance for operations teams (T6).
- Document the expert QC reference delete control, including save behavior and rollback expectations (T5).
- Document the tabbed Change log UI for drawer and storage details, including user/admin guidance and updated development audit notes.
- Add user, admin, and developer guidance for the FIELD_SELECTION merge workflow covering Field Slip, Storage, and Reference merges plus the dedicated field-selection view.
- Document the admin and field-selection multi-merge workflow so all selected candidates merge into the chosen target sequentially with per-field strategies preserved.
- Add delete actions for accession row Elements so collection managers can remove Nature of Specimen records with confirmation.
