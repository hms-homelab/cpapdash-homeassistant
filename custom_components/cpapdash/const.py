"""Constants for the CpapDash integration (SDD-090)."""

from __future__ import annotations

DOMAIN = "cpapdash"

CONF_URL = "url"

# The user's answer in the config flow's takeover step: True when the machines'
# MQTT entity ids (and their history) move to this integration. Absent on
# entries made before the step existed, which take nothing over.
CONF_TAKEOVER = "takeover"
# Set once the takeover has run, so it runs once.
CONF_TAKEOVER_DONE = "takeover_done"

# hms-cpap's web port. The add-on serves it on Home Assistant's internal
# network only; a native or Docker install serves it on the LAN.
DEFAULT_PORT = 8893

# The feature hms-cpap lists in GET /api/capabilities "features" once it
# serves the push route this integration subscribes to. The integration asks
# for the feature, not for a version number, so it follows whichever hms-cpap
# release ships the route.
REQUIRED_FEATURE = "ha_watch"

# The push route: a snapshot on connect, then one frame per change, nothing on
# a clock (SDD-090 D6).
WATCH_PATH = "/api/ha/watch"

# Presence (plan 3b): a ping every 30 s, answered by a pong. hms-cpap records the
# last ping to show whether the integration is there; it never releases a
# machine because pings stopped. A ping unanswered for 90 s drops the socket here.
PING_INTERVAL_S = 30
PONG_TIMEOUT_S = 90

# How long to wait before reconnecting a dropped watch, doubling up to the cap.
RECONNECT_MIN_S = 2
RECONNECT_MAX_S = 60
