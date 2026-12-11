"""Graph Layer v0.6 §7 item 6: the owner's transformation class labels (lower case, spaces as underscores). Shared by the Graph
stage's class table (construction.CLASS_FAMILY) and the value checks (input_types)."""
CLASS_LABELS = frozenset({"continue", "wait", "hold", "maintenance", "local_adjustment", "repair", "structural_reset", "exit",
                          "transfer", "liquidation", "substitution", "release", "restructuring", "development", "emergency",
                          "escape", "inspection", "measurement", "consultation"})
