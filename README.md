# Network maintenance planner

**Change review · W1, 18:00–19:00**

I’d keep C01 (reload spine A1) in the first window and move C02 (replace the A2 transit optic) to 21:00. At 18:30 the three pods need 36 Gbps. With both work orders open and spine B1 down, only three 10 Gbps circuits reach the WAN handoff: `a2-wan-2`, `b2-wan-1` and `b2-wan-2`. Moving the optic work keeps the other A2 circuit available. The same fault then allows all 36 Gbps through. [Window board](https://jintkim12.github.io/network-maintenance-planner/) · [Source topology and work orders](fixtures/fabric.json)

[![W1 maintenance board with the 18:30 B1 failure selected](preview.png)](https://jintkim12.github.io/network-maintenance-planner/)

The board opens on that failed check. Choose **Recommended** to keep the 18:30 sample and B1 fault selected while changing the schedule. Expand **Link flows and capacity** to see how much each circuit carries.

| Schedule for this synthetic shift | Occupied windows | Checks that leave demand unmet |
| --- | ---: | ---: |
| No work scheduled | 0 | 0 of 278 |
| Proposed work order sequence | 4 | 7 of 246 |
| Revised sequence, same six jobs | 4 | 0 of 246 |

No work runs from 19:00 to 20:00 in the revised sequence. A transit circuit is already unavailable in that window. Work finishes by 23:00, with just **1 Gbps** of proportional growth headroom in the limiting final-window case. Four occupied windows is the minimum for these jobs given their dependencies, crews and capacity constraints. [Scheduling method and limits](ENGINE.md)

## Reproduce the review

Run from the repository root with Python 3.11+ and its standard library.

```sh
python engine.py
python verify_evidence.py
python build_ui.py
python -m unittest discover -v
```

Open `index.html` directly for the offline board. The independent verifier checks all 770 samples across the three schedules against the fixture, including flow conservation, circuit capacities, maximum deliverable traffic and case coverage. A fully offline component cannot fail a second time, which accounts for the smaller number of checks during maintenance. [Per-check evidence](evidence.json)

This model covers three workload pods, four spines, 20 circuits and one egress destination. It assumes the traffic can split and take any surviving route immediately. Observed circuit state, routing policy, convergence time, traffic imbalance and a tested rollback plan would matter before carrying out work on a real network.
