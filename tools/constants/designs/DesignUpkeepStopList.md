# Design upkeep stop list

Kinds of change the judge has refused twice. Don't make them. At most 20 lines below the rule,
one kind of change per line, starting with the judge's KIND words; a new line replaces the weakest.
Neither the design turn nor the judge writes this file. When the judge refuses the same KIND a
second time, design-upkeep-run.sh prints `STOP-LINE: <kind>` in that run's log and finishes ok;
the nightly routine review reads that line, adds the kind here by pull request, and keeps it on
its waiting list until the words are on main. The script finishes attention on any run where this
list is over 20 lines.

---

timed retrigger: leave alone when the popup starts a circumstance that has a repeat time. Refused on 2026-12-07, 2026-12-08 and 2026-12-13, because the before shots cannot show a restart-every-frame fault and the diff cannot show that set restarts a timed circumstance.
