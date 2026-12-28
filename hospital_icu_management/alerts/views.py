# alerts/views.py
# The alert list now shows real Alert records produced by the monitoring engine
# (previously it listed patients whose free-text status was "Critical" and read
# fields that no longer exist on Patient).
from monitoring.views import alert_list as alerts_list  # noqa: F401
