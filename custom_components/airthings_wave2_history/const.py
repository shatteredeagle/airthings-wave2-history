"""Constants for Airthings Wave 2 History."""

DOMAIN = "airthings_wave2_history"

CONF_ADDRESS = "address"
CONF_SYNC_HOURS = "sync_interval_hours"
CONF_IMPORT_MODE = "import_mode"

DEFAULT_SYNC_HOURS = 6
IMPORT_BOTH = "both"
IMPORT_ENTITY = "entity"
IMPORT_EXTERNAL = "external"
DEFAULT_IMPORT_MODE = IMPORT_BOTH

# Core airthings_ble integration (the entities we backfill)
CORE_DOMAIN = "airthings_ble"

AIRTHINGS_MANUFACTURER_ID = 820

SESSION_TIMEOUT = 60  # seconds for one connected download
CONNECT_ATTEMPTS = 4
JITTER_SECONDS = 45
# Never import the current or previous clock hour: the recorder compiles those
# itself and would collide with an imported row.
IMPORT_CUTOFF_HOURS = 2

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
STORE_VERSION = 1
