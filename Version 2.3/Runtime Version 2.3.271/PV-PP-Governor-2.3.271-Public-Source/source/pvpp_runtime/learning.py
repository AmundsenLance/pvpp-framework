"""Step 8, minimal defaults for learning L_i and memory update MUpd_i (Runtime spec §4 step 8; Expectation §§4, 6, 11;
System State Dynamics §15).

The defaults satisfy the owners' boundaries without modelling expectations:
- every realized observation is classified OWN_OUTCOME, OBSERVED_OTHER or TESTIMONY by its declared source. An event with no
  declared source is a realized transition of the unit's own state and is OWN_OUTCOME (Expectation §4: "realized
  transitions"); OBSERVED_OTHER carries its transfer conditions, TESTIMONY its source, each as declared or UNSTATED;
- no prior expectation is modelled, so no prediction error is recorded (prediction error exists only where an applicable
  prior expectation existed; testimony is never prediction error);
- K_i records observation provenance counts; the update takes effect in the next snapshot;
- M_i is a trace store: one entry per cycle; absent execution fields are typed ABSENT, never records of attempted execution.
A domain replaces either function by passing its own callables to Runtime."""

SOURCE_CLASS = {"OWN": "OWN_OUTCOME", "OTHER": "OBSERVED_OTHER", "TESTIMONY": "TESTIMONY"}


def classify(event):
    src = event.get("source", "OWN")
    if src not in SOURCE_CLASS: raise ValueError(f"event {event.get('event')}: undefined source {src!r}")
    o = {"event": event["event"], "class": SOURCE_CLASS[src]}
    if src == "OTHER": o["transfer_conditions"] = event.get("transfer_conditions", "UNSTATED")
    if src == "TESTIMONY": o["source_reliability"] = event.get("source_reliability", "UNSTATED")
    return o


def default_learn(K, observations):
    K = {**K, "observations": dict(K.get("observations", {}))}
    for o in observations:
        K["observations"][o["class"]] = K["observations"].get(o["class"], 0) + 1
    K["prediction_errors"] = K.get("prediction_errors", 0)          # no applicable prior expectation is modelled
    return K


def default_remember(M, entry):
    return M + [entry]
