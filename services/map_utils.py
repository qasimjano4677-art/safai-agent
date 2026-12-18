"""Privacy-safe Folium maps (M5, from the PDF hand-in; v1.1 adds overdue pins)."""
from __future__ import annotations

import html

import folium
from folium.plugins import MarkerCluster

from agents.tracker import public_view
from core.schemas import Complaint, ComplaintStatus

STATUS_COLORS: dict[ComplaintStatus, str] = {
    ComplaintStatus.SUBMITTED: "red",
    ComplaintStatus.FORWARDED: "orange",
    ComplaintStatus.IN_PROGRESS: "blue",
    ComplaintStatus.RESOLVED: "green",
    ComplaintStatus.REJECTED: "gray",
}
OVERDUE_COLOR = "black"
PUNJAB_CENTER = (31.17, 72.70)

_LEGEND = """
<div style="position:fixed;bottom:18px;left:18px;z-index:9999;background:white;padding:6px 9px;
border:1px solid #999;border-radius:6px;font:12px sans-serif;line-height:1.5">
<b>Status</b><br>
<span style="color:red">●</span> New &nbsp;<span style="color:orange">●</span> Sent to dept<br>
<span style="color:#2a6fd6">●</span> In progress &nbsp;<span style="color:green">●</span> Resolved<br>
<span style="color:black">●</span> Overdue
</div>"""


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""))


def _popup(view: dict) -> str:
    img = (f'<img src="data:image/jpeg;base64,{view["thumbnail_b64"]}" width="160"><br>'
           if view["thumbnail_b64"] else "")
    after = (f'<br><i>After cleanup:</i><br><img src="data:image/jpeg;base64,{view["after_thumbnail_b64"]}" width="160">'
             if view.get("after_thumbnail_b64") else "")
    overdue = '<br><b style="color:#b00">⚠️ Overdue</b>' if view["is_overdue"] else ""
    place = ", ".join(p for p in (view["area"], view["city"]) if p) or "Unknown area"
    return (f'{img}<b>{_esc(view["category"])}</b><br>Severity: {_esc(view["severity"])}<br>'
            f'{_esc(place)}<br>Status: {_esc(view["status_label"])}{overdue}<br>'
            f'Reported: {_esc(view["created_at"])}<br>👍 {_esc(view["upvotes"])}<br>'
            f'<code>{_esc(view["tracking_id"])}</code>{after}')


def build_map(complaints: list[Complaint], center: tuple[float, float] | None = None,
              highlight_id: str | None = None) -> folium.Map:
    """Map of complaints, built only from public_view() (no names or phones)."""
    points = [v for v in (public_view(c) for c in complaints) if v["lat"] is not None]
    fmap = folium.Map(location=center or PUNJAB_CENTER, zoom_start=16 if center else 7,
                      control_scale=True)
    layer = MarkerCluster().add_to(fmap) if len(points) > 30 else fmap
    for view in points:
        status = ComplaintStatus(view["status"])
        color = OVERDUE_COLOR if view["is_overdue"] else STATUS_COLORS[status]
        icon = "check" if status == ComplaintStatus.RESOLVED else ("exclamation" if view["is_overdue"] else "trash")
        popup = folium.Popup(_popup(view), max_width=260, show=view["tracking_id"] == highlight_id)
        folium.Marker([view["lat"], view["lon"]], popup=popup, tooltip=view["category"],
                      icon=folium.Icon(color=color, icon=icon, prefix="fa")).add_to(layer)
        if view["tracking_id"] == highlight_id:
            folium.CircleMarker([view["lat"], view["lon"]], radius=18, color="purple",
                                weight=4, fill=False).add_to(fmap)
    if points and center is None:
        lats = [p["lat"] for p in points]
        lons = [p["lon"] for p in points]
        if len(points) == 1:
            fmap.location, fmap.options["zoom"] = [lats[0], lons[0]], 15
        else:
            fmap.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(25, 25))
    fmap.get_root().html.add_child(folium.Element(_LEGEND))
    return fmap
