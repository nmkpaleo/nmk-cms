window.geometryDmsToDecimal = (degrees, minutes, seconds, direction, axis) => {
    if ([degrees, minutes, seconds].some((value) => value.trim() === "")) {
        return null;
    }
    const d = Number(degrees);
    const m = Number(minutes);
    const s = Number(seconds);
    const limit = axis === "latitude" ? 90 : axis === "longitude" ? 180 : null;
    const directions = axis === "latitude" ? ["N", "S"] : ["E", "W"];
    if (
        limit === null || !directions.includes(direction) ||
        !Number.isInteger(d) || !Number.isInteger(m) || !Number.isFinite(s) ||
        d < 0 || d > limit || m < 0 || m >= 60 || s < 0 || s >= 60 ||
        (d === limit && (m !== 0 || s !== 0))
    ) {
        return null;
    }
    const result = d + m / 60 + s / 3600;
    return direction === "S" || direction === "W" ? -result : result;
};
