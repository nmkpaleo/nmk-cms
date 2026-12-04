const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(
    path.join(__dirname, "..", "..", "app", "cms", "static", "js", "fieldslip_geometry_map.js"),
    "utf8",
);

function initializeMap(prefix, options, data) {
    const groups = [];
    const map = {
        handlers: {},
        fits: 0,
        setView() { return this; },
        on(event, handler) { this.handlers[event] = handler; },
        fitBounds() { this.fits += 1; },
        invalidateSize() {},
    };
    const control = {
        overlays: {},
        addOverlay(group, label) { this.overlays[label] = group; },
    };
    function featureGroup() {
        const group = {
            members: new Set(),
            addTo() { return this; },
            addLayer(layer) { this.members.add(layer); return this; },
            removeLayer(layer) { this.members.delete(layer); return this; },
            getBounds() { return { isValid: () => this.members.size > 0 }; },
        };
        groups.push(group);
        return group;
    }
    const elements = {
        [`${prefix}-geometry-map`]: { id: `${prefix}-geometry-map` },
        [`${prefix}-map-data`]: { textContent: JSON.stringify(data) },
        [`${prefix}-map-layers`]: { textContent: JSON.stringify(options) },
        [`${prefix}-map-error`]: {},
    };
    const document = {
        getElementById(id) { return elements[id] || null; },
        createElement() { return { textContent: "" }; },
    };
    const L = {
        map() { return map; },
        control: { scale() { return { addTo() {} }; } },
        featureGroup,
        geoJSON() {
            return { bindTooltip(caption) { this.caption = caption; } };
        },
    };
    const window = { L, addFieldSlipBaseLayers: () => control };
    vm.runInNewContext(source, { document, window, L });
    return { map, control, visible: groups[0] };
}

test("own geometry starts visible and related layers toggle independently", () => {
    const { map, control, visible } = initializeMap("locality", [
        { id: "own", label: "This Locality", visible: true },
        { id: "place", label: "Places", visible: false },
        { id: "fieldslip", label: "Field Slips", visible: false },
    ], [
        { geometry: {}, caption: "<Locality>" },
        { layer: "place", geometry: {}, caption: "Place" },
        { layer: "fieldslip", geometry: {}, caption: "Field Slip" },
    ]);
    assert.deepEqual([...visible.members], [control.overlays["This Locality"]]);
    assert.equal(map.fits, 1);
    assert.equal([...control.overlays["This Locality"].members][0].caption.textContent, "<Locality>");
    map.handlers.overlayadd({ layer: control.overlays.Places });
    assert.equal(visible.members.has(control.overlays.Places), true);
    assert.equal(visible.members.has(control.overlays["Field Slips"]), false);
    assert.equal(map.fits, 2);
    map.handlers.overlayremove({ layer: control.overlays["This Locality"] });
    assert.equal(visible.members.has(control.overlays["This Locality"]), false);
    assert.equal(visible.members.has(control.overlays.Places), true);
});

test("accession defaults show all available layers and allow hiding field slips", () => {
    const { map, control, visible } = initializeMap("accession", [
        { id: "locality", label: "Localities", visible: true },
        { id: "place", label: "Places", visible: true },
        { id: "fieldslip", label: "Field Slips", visible: true },
    ], [
        { layer: "locality", geometry: {}, caption: "Locality" },
        { layer: "place", geometry: {}, caption: "Place" },
        { layer: "fieldslip", geometry: {}, caption: "Field Slip" },
    ]);
    assert.equal(visible.members.has(control.overlays.Localities), true);
    assert.equal(visible.members.has(control.overlays.Places), true);
    assert.equal(visible.members.has(control.overlays["Field Slips"]), true);
    map.handlers.overlayremove({ layer: control.overlays["Field Slips"] });
    assert.equal(visible.members.has(control.overlays["Field Slips"]), false);
});

test("related-only maps start empty and fit when a layer is enabled", () => {
    const { map, control, visible } = initializeMap("fieldslip", [
        { id: "place", label: "Places", visible: false },
    ], [{ layer: "place", geometry: {}, caption: "Place" }]);
    assert.equal(visible.members.size, 0);
    assert.equal(map.fits, 0);
    map.handlers.overlayadd({ layer: control.overlays.Places });
    assert.equal(visible.members.size, 1);
    assert.equal(map.fits, 1);
});
