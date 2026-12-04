(() => {
    const type = document.getElementById("id_geometry_type");
    const mode = document.getElementById("id_entry_mode");
    const geometry = document.getElementById("id_geometry");
    const latitude = document.getElementById("id_latitude");
    const longitude = document.getElementById("id_longitude");
    const epsg = document.getElementById("id_srs_epsg");
    const element = document.getElementById("geometry-edit-map");
    const load = document.getElementById("geometry-load-map");
    const apply = document.getElementById("geometry-apply-map");
    const message = document.getElementById("geometry-map-message");
    const formatContainer = document.getElementById("geometry-coordinate-format");
    const format = document.getElementById("geometry-coordinate-format-select");
    const dmsFields = document.getElementById("geometry-dms-fields");
    const dmsStatus = document.getElementById("geometry-dms-status");
    const dms = {};
    for (const axis of ["latitude", "longitude"]) {
        dms[axis] = {};
        for (const part of ["degrees", "minutes", "seconds", "direction"]) {
            dms[axis][part] = document.getElementById(`geometry-${axis}-${part}`);
        }
    }
    let map;
    let layers;
    let loadedType;
    let appliedShapes;

    function currentEpsg() {
        const crsMode = document.getElementById("id_crs_mode");
        if (crsMode.value === "guided") {
            return document.getElementById("id_guided_epsg").value;
        }
        return crsMode.value === "unknown" ? "" : epsg.value;
    }

    function currentShapes() {
        return layers.getLayers().filter((layer) => map.hasLayer(layer))
            .map((layer) => layer.toGeoJSON(false).geometry);
    }

    function writeDms(axis, input) {
        const fields = dms[axis];
        fields.seconds.setCustomValidity("");
        const limit = axis === "latitude" ? 90 : 180;
        const number = Number(input.value);
        if (!input.value.trim() || !Number.isFinite(number) || Math.abs(number) > limit) {
            for (const field of Object.values(fields)) {
                field.value = "";
            }
            return;
        }
        const absolute = Math.abs(number);
        const degrees = Math.floor(absolute);
        const minutes = Math.floor((absolute - degrees) * 60);
        fields.degrees.value = degrees;
        fields.minutes.value = minutes;
        fields.seconds.value = ((absolute - degrees) * 60 - minutes) * 60;
        const negative = number < 0 || Object.is(number, -0);
        fields.direction.value = axis === "latitude"
            ? (negative ? "S" : "N") : (negative ? "W" : "E");
    }

    function updateDms(axis, input) {
        const fields = dms[axis];
        const limit = axis === "latitude" ? 90 : 180;
        const seconds = Number(fields.seconds.value);
        const beyondLimit = Number(fields.degrees.value) === limit &&
            (Number(fields.minutes.value) !== 0 || seconds !== 0);
        fields.seconds.setCustomValidity(
            fields.seconds.value && seconds >= 60
                ? "Seconds must be less than 60."
                : beyondLimit ? "Minutes and seconds must be zero at the coordinate limit." : "",
        );
        const value = window.geometryDmsToDecimal(
            fields.degrees.value, fields.minutes.value, fields.seconds.value,
            fields.direction.value, axis,
        );
        input.value = value === null ? "" : value;
    }

    function updateFields() {
        const point = mode.value === "coordinates";
        const canUseDms = point && type.value === "Point" &&
            typeof window.geometryDmsToDecimal === "function";
        const useDms = canUseDms && format.value === "dms";
        formatContainer.hidden = !point || type.value !== "Point";
        dmsFields.hidden = !useDms;
        for (const fields of Object.values(dms)) {
            for (const field of Object.values(fields)) {
                field.disabled = !useDms;
            }
        }
        latitude.readOnly = useDms;
        longitude.readOnly = useDms;
        for (const name of ["latitude", "longitude"]) {
            const field = document.querySelector(`[data-field-name="${name}"]`);
            field.hidden = !point && !field.querySelector('[role="alert"]');
        }
        for (const name of ["easting", "northing"]) {
            const field = document.querySelector(`[data-field-name="${name}"]`);
            field.hidden = mode.value !== "projected" && !field.querySelector('[role="alert"]');
        }
        const geojsonField = document.querySelector('[data-field-name="geometry"]');
        geojsonField.hidden = mode.value !== "geojson" && !geojsonField.querySelector('[role="alert"]');
    }

    if (typeof window.geometryDmsToDecimal !== "function") {
        format.querySelector('option[value="dms"]').disabled = true;
        dmsStatus.textContent = "DMS conversion could not be loaded. Enter decimal degrees instead.";
    }
    format.addEventListener("change", () => {
        if (format.value === "dms") {
            writeDms("latitude", latitude);
            writeDms("longitude", longitude);
        }
        updateFields();
    });
    for (const [axis, input] of [["latitude", latitude], ["longitude", longitude]]) {
        for (const field of Object.values(dms[axis])) {
            field.addEventListener("input", () => updateDms(axis, input));
            field.addEventListener("change", () => updateDms(axis, input));
        }
    }
    mode.addEventListener("change", updateFields);
    type.addEventListener("change", () => {
        if (type.value !== "Point") {
            mode.value = "geojson";
        }
        updateFields();
    });
    updateFields();

    function hasOnly2DCoordinates(value) {
        if (!Array.isArray(value) || !value.length) {
            return false;
        }
        if (typeof value[0] === "number") {
            return value.length === 2 && value.every(Number.isFinite);
        }
        return value.every(hasOnly2DCoordinates);
    }

    function addGeometry(value) {
        const multi = value.type.startsWith("Multi");
        const baseType = multi ? value.type.slice(5) : value.type;
        const components = multi ? value.coordinates : [value.coordinates];
        components.forEach((coordinates) => {
            L.geoJSON({ type: baseType, coordinates }).eachLayer((layer) => layers.addLayer(layer));
        });
    }

    load.addEventListener("click", () => {
        if (!window.L || !L.PM || !window.addFieldSlipBaseLayers) {
            message.textContent = "The drawing tools could not be loaded. Use GeoJSON instead.";
            return;
        }
        if (currentEpsg() !== "4326" || (element.dataset.existing === "yes" && element.dataset.originalEpsg !== "4326")) {
            message.textContent = "Map drawing requires an existing or new geometry explicitly recorded as EPSG 4326. Use GeoJSON for other or unknown coordinate systems.";
            return;
        }
        if (mode.value === "coordinates" && type.value === "Point") {
            const entered = element.dataset.existing === "yes" || latitude.value || longitude.value ||
                Object.values(dms).some((fields) => Object.values(fields).some((field) => field.value));
            const lat = Number(latitude.value);
            const lon = Number(longitude.value);
            if (entered && (
                !latitude.value || !longitude.value || !Number.isFinite(lat) || !Number.isFinite(lon) ||
                Math.abs(lat) > 90 || Math.abs(lon) > 180
            )) {
                message.textContent = "Complete valid coordinates before loading the map.";
                return;
            }
        }
        if (map && !window.confirm("Reloading the map discards any drawing not yet applied. Continue?")) {
            return;
        }
        let value = null;
        if (geometry.value.trim()) {
            try {
                value = JSON.parse(geometry.value);
            } catch (_error) {
                message.textContent = "Correct the GeoJSON before loading it onto the map.";
                return;
            }
            const emptyNewGeometry = value === null && element.dataset.existing !== "yes";
            if (!emptyNewGeometry && (
                !value || typeof value !== "object" || value.type !== type.value ||
                Object.keys(value).some((key) => !["type", "coordinates"].includes(key)) ||
                !hasOnly2DCoordinates(value.coordinates)
            )) {
                message.textContent = "This geometry cannot be safely edited on the map. Use the GeoJSON field instead.";
                return;
            }
        }
        if (map) {
            map.remove();
        }
        element.hidden = false;
        map = L.map(element).setView([0.2, 37.9], 6);
        L.control.scale({ imperial: false }).addTo(map);
        window.addFieldSlipBaseLayers(
            map,
            message,
            "Some map tiles could not be loaded. You can enter coordinates or GeoJSON instead.",
        );
        layers = L.featureGroup().addTo(map);
        loadedType = type.value;
        const baseType = loadedType.startsWith("Multi") ? loadedType.slice(5) : loadedType;
        map.pm.addControls({
            position: "topleft",
            drawMarker: baseType === "Point",
            drawPolyline: baseType === "LineString",
            drawPolygon: baseType === "Polygon",
            drawCircle: false,
            drawCircleMarker: false,
            drawRectangle: false,
            drawText: false,
            cutPolygon: false,
            dragMode: false,
            rotateMode: false,
            editMode: true,
            removalMode: true,
        });
        map.on("pm:create", (event) => layers.addLayer(event.layer));
        if (value) {
            if (loadedType === "Point" && mode.value === "coordinates" &&
                latitude.value && longitude.value) {
                value.coordinates = [Number(longitude.value), Number(latitude.value)];
            }
            try {
                addGeometry(value);
            } catch (_error) {
                map.remove();
                map = null;
                element.hidden = true;
                apply.hidden = true;
                message.textContent = "The GeoJSON could not be displayed. Correct it or use the GeoJSON field.";
                return;
            }
        } else if (loadedType === "Point" && latitude.value && longitude.value) {
            L.marker([Number(latitude.value), Number(longitude.value)]).addTo(layers);
        }
        if (layers.getBounds().isValid()) {
            map.fitBounds(layers.getBounds(), { maxZoom: 15, padding: [20, 20] });
        }
        appliedShapes = JSON.stringify(currentShapes());
        apply.hidden = false;
        message.textContent = "Draw or edit the geometry, then select Use drawn geometry. Save the form to persist changes.";
        map.invalidateSize();
    });

    apply.addEventListener("click", () => {
        if (type.value !== loadedType || currentEpsg() !== "4326") {
            message.textContent = "The type or EPSG changed. Reload the map before applying a drawing.";
            return;
        }
        const drawn = currentShapes();
        const multi = loadedType.startsWith("Multi");
        const baseType = multi ? loadedType.slice(5) : loadedType;
        if (!drawn.length || (!multi && drawn.length !== 1) || drawn.some((item) => item.type !== baseType)) {
            message.textContent = multi ? "Draw at least one matching shape." : "Draw exactly one matching shape.";
            return;
        }
        const value = {
            type: loadedType,
            coordinates: multi ? drawn.map((item) => item.coordinates) : drawn[0].coordinates,
        };
        geometry.value = JSON.stringify(value);
        if (loadedType === "Point") {
            longitude.value = value.coordinates[0];
            latitude.value = value.coordinates[1];
            mode.value = "coordinates";
            format.value = "decimal";
        } else {
            mode.value = "geojson";
        }
        updateFields();
        appliedShapes = JSON.stringify(drawn);
        map.pm.disableDraw();
        message.textContent = "The drawn geometry is ready. Save the form to persist it.";
    });

    geometry.form.addEventListener("submit", (event) => {
        if (map && (map.pm.globalDrawModeEnabled() || JSON.stringify(currentShapes()) !== appliedShapes)) {
            event.preventDefault();
            message.textContent = "Use the drawn geometry before saving, or reload the map to discard the drawing.";
            message.scrollIntoView({ block: "nearest" });
        }
    });
})();
