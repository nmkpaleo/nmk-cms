(() => {
    const element = document.getElementById("fieldslip-geometry-map");
    const accordion = document.getElementById("fieldslip-geometry-accordion");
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
        document.getElementById("fieldslip-map-error"),
        "Some map tiles could not be loaded. Geometry details remain available in the list.",
    );
    const layers = L.featureGroup().addTo(map);
    const data = JSON.parse(document.getElementById("fieldslip-map-data").textContent);
    data.forEach((item) => {
        const color = item.is_main ? "#135ea8" : "#b54a00";
        const layer = L.geoJSON(item.geometry, {
            style: { color },
            pointToLayer: (_feature, latlng) => L.circleMarker(latlng, {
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
    accordion.addEventListener("toggle", () => {
        if (accordion.open) {
            map.invalidateSize();
        }
    });
})();
