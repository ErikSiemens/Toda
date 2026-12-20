DOMAIN = "toda_thermostat_manager"
STORAGE_FILE = "thermostaten_entities.json"


def beheer_view_from_config(data: dict) -> tuple[str, str]:
    """Return (dashboard_url_path, view_path) from "beheer_view": dashboard/view."""
    raw = (data.get("beheer_view") or "").strip()
    if not raw and data.get("dashboard") and data.get("view"):
        raw = f"{data['dashboard']}/{data['view']}"  # backwards compatibility
    if "/" not in raw:
        return "", ""
    dashboard, view = raw.split("/", 1)
    dashboard, view = dashboard.strip(), view.strip()
    if not dashboard or not view:
        return "", ""
    return dashboard, view
