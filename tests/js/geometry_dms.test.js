const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(
    path.join(__dirname, "..", "..", "app", "cms", "static", "js", "geometry_dms.js"),
    "utf8",
);
const context = { window: {} };
vm.runInNewContext(source, context);
const convert = context.window.geometryDmsToDecimal;

test("converts DMS coordinates using the selected hemisphere", () => {
    assert.ok(Math.abs(convert("4", "17", "46.68", "N", "latitude") - 4.2963) < 1e-12);
    assert.ok(Math.abs(convert("36", "17", "18.276", "E", "longitude") - 36.28841) < 1e-12);
    assert.ok(Math.abs(convert("4", "17", "46.68", "S", "latitude") + 4.2963) < 1e-12);
    assert.ok(Math.abs(convert("36", "17", "18.276", "W", "longitude") + 36.28841) < 1e-12);
    assert.equal(convert("0", "0", "0", "N", "latitude"), 0);
    assert.equal(convert("90", "0", "0", "N", "latitude"), 90);
    assert.equal(convert("180", "0", "0", "W", "longitude"), -180);
});

test("rejects incomplete, ambiguous or out-of-range DMS values", () => {
    for (const values of [
        ["", "0", "0", "N", "latitude"],
        ["1", "60", "0", "N", "latitude"],
        ["1", "0", "60", "N", "latitude"],
        ["1.5", "0", "0", "N", "latitude"],
        ["-1", "0", "0", "N", "latitude"],
        ["90", "0", "0.01", "S", "latitude"],
        ["180", "1", "0", "E", "longitude"],
        ["1", "0", "0", "E", "latitude"],
        ["1", "0", "0", "", "longitude"],
        ["1", "0", "0", "N", "unknown"],
    ]) {
        assert.equal(convert(...values), null, values.join(", "));
    }
});
