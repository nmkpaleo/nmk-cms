const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(
    path.join(__dirname, "..", "..", "app", "cms", "static", "js", "geometry_crs.js"),
    "utf8",
);
const editorSource = readFileSync(
    path.join(__dirname, "..", "..", "app", "cms", "static", "js", "fieldslip_geometry_editor.js"),
    "utf8",
);

function select(values, value = "") {
    const listeners = {};
    return {
        value,
        options: values.map((item) => ({ value: item, disabled: false, hidden: false })),
        addEventListener(event, callback) { listeners[event] = callback; },
        change(value) { this.value = value; listeners.change(); },
    };
}

function setup() {
    const catalog = [
        { epsg: "4326", datum: "WGS 84", system: "WGS 84" },
        { epsg: "4210", datum: "Arc 1960", system: "Arc 1960" },
        { epsg: "21096", datum: "Arc 1960", system: "Arc 1960 / UTM zone 36N" },
    ];
    const elements = {
        id_crs_mode: select(["guided", "unknown", "advanced"], "guided"),
        id_guided_datum: select(["", "WGS 84", "Arc 1960"]),
        id_guided_coordinate_system: select(["", ...catalog.map((item) => item.system)]),
        id_guided_epsg: select(["", ...catalog.map((item) => item.epsg)]),
        "geometry-guided-crs": { hidden: false, querySelector: () => null },
        "geometry-advanced-crs": { hidden: false, querySelector: () => null },
        "geometry-crs-catalog": { textContent: JSON.stringify(catalog) },
    };
    vm.runInNewContext(source, {
        document: { getElementById: (id) => elements[id] },
    });
    return elements;
}

test("datum filters choices and EPSG or system selection fills matching fields", () => {
    const e = setup();
    e.id_guided_datum.change("Arc 1960");
    assert.equal(e.id_guided_epsg.options.find((item) => item.value === "4326").disabled, true);
    e.id_guided_epsg.change("21096");
    assert.equal(e.id_guided_coordinate_system.value, "Arc 1960 / UTM zone 36N");
    assert.equal(e.id_guided_datum.value, "Arc 1960");
    e.id_guided_coordinate_system.change("Arc 1960");
    assert.equal(e.id_guided_epsg.value, "4210");
    e.id_guided_datum.change("WGS 84");
    assert.equal(e.id_guided_epsg.value, "");
    assert.equal(e.id_guided_coordinate_system.value, "");
    assert.equal(e.id_guided_epsg.options.find((item) => item.value === "4326").disabled, false);
});

test("switching modes does not rewrite choices and validation errors remain visible", () => {
    const e = setup();
    e.id_guided_epsg.change("4210");
    e.id_crs_mode.change("advanced");
    assert.equal(e["geometry-guided-crs"].hidden, true);
    assert.equal(e["geometry-advanced-crs"].hidden, false);
    assert.equal(e.id_guided_epsg.value, "4210");
    e["geometry-guided-crs"].querySelector = () => ({});
    e.id_crs_mode.change("unknown");
    assert.equal(e["geometry-guided-crs"].hidden, false);
    assert.equal(e["geometry-advanced-crs"].hidden, true);
});

test("drawing accepts only effective WGS 84 and protects existing projected geometry", () => {
    function editor(crsMode, guidedEpsg, advancedEpsg, originalEpsg) {
        const elements = {};
        const get = (id) => {
            if (!elements[id]) {
                elements[id] = {
                    value: "",
                    dataset: {},
                    listeners: {},
                    addEventListener(event, callback) { this.listeners[event] = callback; },
                    querySelector() { return { disabled: false }; },
                    setCustomValidity() {},
                };
            }
            return elements[id];
        };
        get("id_geometry_type").value = "Point";
        get("id_entry_mode").value = "geojson";
        get("id_crs_mode").value = crsMode;
        get("id_guided_epsg").value = guidedEpsg;
        get("id_srs_epsg").value = advancedEpsg;
        get("geometry-edit-map").dataset = {
            existing: originalEpsg ? "yes" : "no",
            originalEpsg: originalEpsg || "",
        };
        get("id_geometry").form = get("form");
        const map = {
            setView() { return this; },
            pm: { addControls() {} },
            on() {},
            invalidateSize() {},
        };
        const leaflet = {
            PM: {},
            map: () => map,
            control: { scale: () => ({ addTo() {} }) },
            featureGroup: () => ({
                addTo() { return this; },
                getBounds: () => ({ isValid: () => false }),
                getLayers: () => [],
            }),
        };
        vm.runInNewContext(editorSource, {
            document: { getElementById: get, querySelector: () => get("field") },
            window: { L: leaflet, addFieldSlipBaseLayers() {} },
            L: leaflet,
        });
        get("geometry-load-map").listeners.click();
        return elements;
    }

    for (const [mode, guided, advanced, original] of [
        ["guided", "4210", "4326", ""],
        ["unknown", "4326", "4326", ""],
        ["guided", "4326", "", "21096"],
    ]) {
        const e = editor(mode, guided, advanced, original);
        assert.match(e["geometry-map-message"].textContent, /requires.*EPSG 4326/);
    }
    for (const [mode, guided, advanced] of [
        ["guided", "4326", ""],
        ["advanced", "", "4326"],
    ]) {
        const e = editor(mode, guided, advanced, "");
        assert.match(e["geometry-map-message"].textContent, /Draw or edit/);
        e.id_crs_mode.value = "unknown";
        e["geometry-apply-map"].listeners.click();
        assert.match(e["geometry-map-message"].textContent, /EPSG changed/);
    }
});
