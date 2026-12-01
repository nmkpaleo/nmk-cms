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
    let map;
    let layers;
    let loadedType;
    let appliedShapes;

    function currentShapes() {
        return layers.getLayers().filter((layer) => map.hasLayer(layer))
            .map((layer) => layer.toGeoJSON(false).geometry);
    }

    function updateFields() {
        const point = mode.value === "coordinates";
        for (const name of ["latitude", "longitude"]) {
            const field = document.querySelector(`[data-field-name="${name}"]`);
            field.hidden = !point && !field.querySelector('[role="alert"]');
        }
        const geojsonField = document.querySelector('[data-field-name="geometry"]');
        geojsonField.hidden = point && !geojsonField.querySelector('[role="alert"]');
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
        if (!window.L || !L.PM) {
            message.textContent = "The drawing tools could not be loaded. Use GeoJSON instead.";
            return;
        }
        if (epsg.value !== "4326" || (element.dataset.existing === "yes" && element.dataset.originalEpsg !== "4326")) {
            message.textContent = "Map drawing requires an existing or new geometry explicitly recorded as EPSG 4326. Use GeoJSON for other or unknown coordinate systems.";
            return;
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
            if (!value || typeof value !== "object" || value.type !== type.value || Object.keys(value).some((key) => !["type", "coordinates"].includes(key)) || !hasOnly2DCoordinates(value.coordinates)) {
                message.textContent = "This geometry cannot be safely edited on the map. Use the GeoJSON field instead.";
                return;
            }
        }
        if (map) {
            map.remove();
        }
        element.hidden = false;
        map = L.map(element).setView([0, 37], 5);
        L.control.scale({ imperial: false }).addTo(map);
        const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        });
        tiles.on("tileerror", () => {
            message.textContent = "Some map tiles could not be loaded. You can enter coordinates or GeoJSON instead.";
        });
        tiles.addTo(map);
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
        if (type.value !== loadedType || epsg.value !== "4326") {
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
