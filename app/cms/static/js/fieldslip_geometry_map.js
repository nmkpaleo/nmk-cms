(() => {
    const element = document.getElementById("place-geometry-map") ||
        document.getElementById("fieldslip-geometry-map") ||
        document.getElementById("accession-geometry-map") ||
        document.getElementById("locality-geometry-map");
    const prefix = element ? element.id.replace("-geometry-map", "") : "";
    const accordion = document.getElementById(`${prefix}-geometry-accordion`);
    if (!element || !window.L || !window.addFieldSlipBaseLayers) {
        if (element) {
            element.textContent = "The map could not be loaded.";
        }
        return;
    }

    const map = L.map(element).setView([0, 37], 5);
    L.control.scale({ imperial: false }).addTo(map);
    window.addFieldSlipBaseLayers(
        map,
        document.getElementById(`${prefix}-map-error`),
        prefix === "fieldslip"
            ? "Some map tiles could not be loaded. Geometry details remain available in the list."
            : "Some map tiles could not be loaded. Try switching map layers.",
    );
    const layers = L.featureGroup().addTo(map);
    const data = JSON.parse(document.getElementById(`${prefix}-map-data`).textContent);
    data.forEach((item) => {
        const fossil = item.kind === "fieldslip";
        const color = fossil ? "#762a83" :
            (item.kind === "locality" ? "#167568" : (item.is_main ? "#135ea8" : "#b54a00"));
        const layer = L.geoJSON(item.geometry, {
            style: { color, ...(fossil ? { dashArray: "6 4" } : {}) },
            pointToLayer: (_feature, latlng) => fossil ? L.marker(latlng, {
                icon: L.divIcon({
                    className: "nmk-fossil-marker",
                    html: '<i class="fa-solid fa-bone" aria-hidden="true"></i>',
                    iconSize: [26, 26],
                    iconAnchor: [13, 13],
                }),
            }) : L.circleMarker(latlng, {
                radius: 7, color, fillOpacity: 0.8,
            }),
        });
        const caption = document.createElement("span");
        caption.textContent = item.caption;
        layer.bindTooltip(caption);
        layers.addLayer(layer);
    });
    if (layers.getBounds().isValid()) {
        map.fitBounds(layers.getBounds(), { maxZoom: 15, padding: [20, 20] });
    }
    if (accordion) {
        accordion.addEventListener("toggle", () => {
            if (accordion.open) {
                map.invalidateSize();
            }
        });
    }
})();
