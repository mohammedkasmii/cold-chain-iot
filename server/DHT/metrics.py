"""Pure calculations on readings: trend prediction, dew point, mean kinetic temperature, episodes."""

import math

# Mean kinetic temperature: ΔH/R with ΔH = 83.144 kJ/mol (ICH default), R = 8.3144 J/(mol·K).
MKT_DELTA_H_OVER_R = 10000.0
# Magnus formula constants (Sonntag 1990), valid -45 °C … 60 °C.
MAGNUS_A, MAGNUS_B = 17.62, 243.12

PREDICTION_MIN_POINTS = 6
PREDICTION_MIN_SPAN_MINUTES = 3
PREDICTION_MIN_SLOPE = 0.01  # °C/min (0.6 °C/h): below this the trend is just sensor noise
PREDICTION_MAX_MINUTES = 120


def dew_point(temperature, humidity):
    """Dew point in °C, or None when humidity is 0 (undefined)."""
    if humidity <= 0:
        return None
    gamma = math.log(humidity / 100) + MAGNUS_A * temperature / (MAGNUS_B + temperature)
    return round(MAGNUS_B * gamma / (MAGNUS_A - gamma), 1)


def mean_kinetic_temperature(temperatures):
    """MKT in °C: one temperature with the same cumulative heat stress as the series."""
    if not temperatures:
        return None
    kelvins = [t + 273.15 for t in temperatures]
    mean_exp = sum(math.exp(-MKT_DELTA_H_OVER_R / k) for k in kelvins) / len(kelvins)
    return round(MKT_DELTA_H_OVER_R / -math.log(mean_exp) - 273.15, 1)


def predict_crossing(points, threshold):
    """Linear trend of recent (date, temperature) points, oldest first.

    Returns {"slope_per_hour": float, "eta_minutes": int | None}, or None when there is not
    enough data. eta_minutes is set only when rising towards a threshold not yet reached.
    """
    if len(points) < PREDICTION_MIN_POINTS:
        return None
    t0 = points[0][0]
    xs = [(date - t0).total_seconds() / 60 for date, _ in points]
    ys = [temperature for _, temperature in points]
    if xs[-1] - xs[0] < PREDICTION_MIN_SPAN_MINUTES:
        return None

    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / sxx
    fitted_now = mean_y + slope * (xs[-1] - mean_x)

    eta = None
    if slope >= PREDICTION_MIN_SLOPE and fitted_now < threshold and ys[-1] <= threshold:
        minutes = (threshold - fitted_now) / slope
        if minutes <= PREDICTION_MAX_MINUTES:
            eta = max(1, round(minutes))
    return {"slope_per_hour": round(slope * 60, 1), "eta_minutes": eta}


def episodes(rows, is_out, limit=None):
    """Group consecutive out-of-range (date, temperature, ...) rows into episodes, newest first."""
    found = []
    current = None
    for row in rows:
        date, temperature = row[0], row[1]
        if is_out(temperature):
            if current is None:
                current = {"start": date, "end": date, "min": temperature, "max": temperature, "count": 0}
            current["end"] = date
            current["min"] = min(current["min"], temperature)
            current["max"] = max(current["max"], temperature)
            current["count"] += 1
        elif current is not None:
            found.append(current)
            current = None
    ongoing = current is not None
    if ongoing:
        found.append(current)

    result = [
        {
            "start": e["start"].isoformat(),
            "end": e["end"].isoformat(),
            "min": e["min"],
            "max": e["max"],
            "count": e["count"],
            "ongoing": ongoing and i == len(found) - 1,
        }
        for i, e in enumerate(found)
    ]
    result.reverse()
    return result[:limit] if limit else result


def time_out_of_range_seconds(rows, is_out, max_gap_seconds=60):
    """Seconds spent out of range: each out reading counts until the next one (capped at max_gap)."""
    total = 0.0
    for current, following in zip(rows, rows[1:]):
        if is_out(current[1]):
            total += min((following[0] - current[0]).total_seconds(), max_gap_seconds)
    if rows and is_out(rows[-1][1]):
        total += 10  # last reading: one nominal send interval
    return round(total)
