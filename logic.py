import math


def distance_m(lat1, lon1, lat2, lon2):
    """Distance between two GPS points in meters (haversine)."""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def find_duplicate(conn, category, lat, lon, radius_m=100):
    """Return the id of the original complaint if a similar one is nearby."""
    if lat is None or lon is None:
        return None
    rows = conn.execute(
        """
        SELECT id, latitude, longitude, duplicate_of FROM complaints
        WHERE category = ? AND status != 'Resolved' AND latitude IS NOT NULL
        """,
        (category,),
    ).fetchall()
    for row in rows:
        if distance_m(lat, lon, row["latitude"], row["longitude"]) <= radius_m:
            return row["duplicate_of"] or row["id"]
    return None


def compute_priority(severity, category, similar_count):
    """Return 'high', 'medium' or 'low'."""
    score = {"high": 3, "medium": 2, "low": 1}.get(severity, 2)
    if category in ("pothole", "drainage"):
        score += 1
    if similar_count >= 3:
        score += 2
    elif similar_count >= 1:
        score += 1
    if score >= 5:
        return "high"
    if score >= 3:
        return "medium"
    return "low"


def refresh_priority(conn, root_id):
    """Recalculate the original complaint's priority after a new duplicate."""
    root = conn.execute(
        "SELECT category, ai_severity FROM complaints WHERE id = ?", (root_id,)
    ).fetchone()
    count = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE duplicate_of = ?", (root_id,)
    ).fetchone()[0]
    priority = compute_priority(root["ai_severity"], root["category"], count)
    conn.execute("UPDATE complaints SET priority = ? WHERE id = ?", (priority, root_id))
    conn.commit()