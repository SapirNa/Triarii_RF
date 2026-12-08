from prometheus_client import Counter

OBSERVATIONS = Counter(
    "rf_observations_total", "Observations received, by result", ["result"]
)
MATCHES = Counter("rf_matches_published_total", "Match messages sent to Alerts")
