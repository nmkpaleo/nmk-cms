window.addFieldSlipBaseLayers = (map, message, errorText) => {
    const topographic = L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
        maxNativeZoom: 17,
        maxZoom: 19,
        attribution: 'Map data: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, SRTM | Map style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>)',
    });
    const street = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    });

    for (const layer of [topographic, street]) {
        layer.on("tileerror", () => {
            if (map.hasLayer(layer)) {
                message.textContent = errorText;
            }
        });
    }
    map.on("baselayerchange", () => {
        if (message.textContent === errorText) {
            message.textContent = "";
        }
    });
    topographic.addTo(map);
    return L.control.layers({ OpenTopoMap: topographic, OpenStreetMap: street }).addTo(map);
};
