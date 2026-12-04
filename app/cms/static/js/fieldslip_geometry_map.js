(() => {
    const element = document.getElementById("place-geometry-map") ||
        document.getElementById("fieldslip-geometry-map") ||
        document.getElementById("accession-geometry-map") ||
        document.getElementById("overview-geometry-map") ||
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
    const layerControl = window.addFieldSlipBaseLayers(
        map,
        document.getElementById(`${prefix}-map-error`),
        prefix === "fieldslip"
            ? "Some map tiles could not be loaded. Geometry details remain available in the list."
            : "Some map tiles could not be loaded. Try switching map layers.",
    );
    const layers = L.featureGroup().addTo(map);
    const data = JSON.parse(document.getElementById(`${prefix}-map-data`).textContent);
    const options = JSON.parse(document.getElementById(`${prefix}-map-layers`).textContent);
    const groups = new Map(options.map((option) => [option.id, L.featureGroup()]));
    data.forEach((item) => {
        const fossil = item.kind === "fieldslip";
        const color = fossil ? "#762a83" : item.kind === "accession" ? "#b3261e" :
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
        if (Array.isArray(item.links) && item.links.length) {
            const list = document.createElement("ul");
            list.className = "nmk-map-links";
            item.links.forEach((link) => {
                let target;
                try {
                    target = new URL(link.url, window.location.origin);
                } catch (_error) {
                    return;
                }
                if (target.origin !== window.location.origin || !["http:", "https:"].includes(target.protocol)) {
                    return;
                }
                const entry = document.createElement("li");
                const anchor = document.createElement("a");
                anchor.setAttribute("href", target.pathname + target.search);
                anchor.target = "_blank";
                anchor.rel = "noopener";
                anchor.textContent = `${link.label} (opens in a new tab)`;
                entry.appendChild(anchor);
                list.appendChild(entry);
            });
            layer.bindPopup(list);
        }
        groups.get(item.layer || "own").addLayer(layer);
    });
    options.forEach((option) => {
        const group = groups.get(option.id);
        layerControl.addOverlay(group, option.label);
        if (option.visible) {
            layers.addLayer(group);
        }
    });
    const fitVisibleLayers = () => {
        if (layers.getBounds().isValid()) {
            map.fitBounds(layers.getBounds(), { maxZoom: 15, padding: [20, 20] });
        }
    };
    fitVisibleLayers();
    map.on("overlayadd", (event) => {
        layers.addLayer(event.layer);
        fitVisibleLayers();
    });
    map.on("overlayremove", (event) => {
        layers.removeLayer(event.layer);
    });
    if (accordion) {
        accordion.addEventListener("toggle", () => {
            if (accordion.open) {
                map.invalidateSize();
            }
        });
    }
})();
