from collections import defaultdict

from .priorities import PRIORITY, ROUTINE


def work_packets(rows, approved, inherited=None):
    """按样线组织补测包。

    - recommended_order：本轮新区间对未签候选的紧急程度重排；
    - signed_route：所有已签点按下风向行进顺序排站，包含本轮签发与沿用上一轮、
      至今未回传的原走线点（后者保留原分流任务并标记 route_source=issued）。
    """
    by_transect = defaultdict(list)
    for row in rows:
        by_transect[row["transect"]].append(row)
    inherited_by_transect = defaultdict(list)
    for point in inherited or []:
        inherited_by_transect[point["transect"]].append(point)
    authorized = set(approved)
    packets = []
    for name in sorted(set(by_transect) | set(inherited_by_transect)):
        points = by_transect.get(name, [])
        urgent = [point for point in points if point["decision"] != ROUTINE]
        ranked = sorted(urgent, key=lambda row: (PRIORITY[row["decision"]], -row["interval_width_cm"], row["sample_id"]))
        route = [point for point in points if point["sample_id"] in authorized]
        route_entries = [
            {
                "sample_id": point["sample_id"],
                "downwind_m": point["downwind_m"],
                "task": point["decision"],
                "route_source": "current",
            }
            for point in route
        ]
        inherited_route = sorted(
            inherited_by_transect.get(name, []),
            key=lambda point: (point["downwind_m"], point["sample_id"]),
        )
        for point in inherited_route:
            route_entries.append({
                "sample_id": point["sample_id"],
                "downwind_m": point["downwind_m"],
                "task": point["task"],
                "route_source": "issued",
                "order_id": point["order_id"],
                "order_code": point["order_code"],
            })
        route_entries.sort(key=lambda entry: (entry["downwind_m"], entry["sample_id"]))
        packets.append({
            "transect": name,
            "along_fence_m": points[0]["along_fence_m"] if points else inherited_route[0]["along_fence_m"],
            "recommended_order": [point["sample_id"] for point in ranked],
            "signed_route": route_entries,
            "inherited_route": [
                {
                    "sample_id": point["sample_id"],
                    "downwind_m": point["downwind_m"],
                    "task": point["task"],
                    "order_id": point["order_id"],
                    "order_code": point["order_code"],
                }
                for point in inherited_route
            ],
            "route_reach_m": route_entries[-1]["downwind_m"] if route_entries else 0,
        })
    return {"rows": rows, "transect_packets": packets}
