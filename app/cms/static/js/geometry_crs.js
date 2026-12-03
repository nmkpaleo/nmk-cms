(() => {
    const mode = document.getElementById("id_crs_mode");
    const datum = document.getElementById("id_guided_datum");
    const system = document.getElementById("id_guided_coordinate_system");
    const epsg = document.getElementById("id_guided_epsg");
    const guided = document.getElementById("geometry-guided-crs");
    const advanced = document.getElementById("geometry-advanced-crs");
    const catalog = JSON.parse(document.getElementById("geometry-crs-catalog").textContent);

    function updateMode() {
        guided.hidden = mode.value !== "guided" && !guided.querySelector('[role="alert"]');
        advanced.hidden = mode.value !== "advanced" && mode.value !== "" &&
            !advanced.querySelector('[role="alert"]');
    }

    function filterOptions() {
        for (const [select, key] of [[system, "system"], [epsg, "epsg"]]) {
            for (const option of select.options) {
                const allowed = !option.value || catalog.some((item) =>
                    item[key] === option.value && (!datum.value || item.datum === datum.value)
                );
                option.disabled = !allowed && option.value !== select.value;
                option.hidden = option.disabled;
            }
        }
    }

    datum.addEventListener("change", () => {
        if (system.value && !catalog.some((item) =>
            item.system === system.value && (!datum.value || item.datum === datum.value))) {
            system.value = "";
        }
        if (epsg.value && !catalog.some((item) =>
            item.epsg === epsg.value && (!datum.value || item.datum === datum.value))) {
            epsg.value = "";
        }
        filterOptions();
    });
    system.addEventListener("change", () => {
        const selected = catalog.find((item) => item.system === system.value);
        epsg.value = selected ? selected.epsg : "";
        if (selected) {
            datum.value = selected.datum;
        }
        filterOptions();
    });
    epsg.addEventListener("change", () => {
        const selected = catalog.find((item) => item.epsg === epsg.value);
        system.value = selected ? selected.system : "";
        if (selected) {
            datum.value = selected.datum;
        }
        filterOptions();
    });
    mode.addEventListener("change", updateMode);
    updateMode();
    filterOptions();
})();
