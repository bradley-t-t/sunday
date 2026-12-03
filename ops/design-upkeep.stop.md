# Design upkeep stop list

Kinds of change the judge has refused twice. Don't make them. At most 20 lines below the rule,
one kind of change per line, starting with the judge's KIND words; a new line replaces the weakest.
Neither the design turn nor the judge writes this file. When the judge refuses the same KIND a
second time, design-upkeep-run.sh prints `STOP-LINE: <kind>` in that run's log and finishes
attention "stop-list proposal: <kind>"; the nightly review or the owner adds it here by pull
request. The script finishes attention on any run where this list is over 20 lines.

---
