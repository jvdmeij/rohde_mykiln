"""Constants for the ROHDE myKiln integration."""

from datetime import timedelta

DOMAIN = "rohde_mykiln"
MANUFACTURER = "ROHDE"

CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 30  # seconds; the web app itself polls every 5 s
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 600

# When no controller talks to the cloud (switched off, often for days), poll
# less often. A controller that comes back is picked up within this time.
OFFLINE_SCAN_INTERVAL = 120  # seconds

# Kiln names rarely change; refresh them now and then.
NAME_REFRESH_INTERVAL = timedelta(hours=6)

KILN_STATES = ["idle", "delayed_start", "firing", "cooling", "offline"]
