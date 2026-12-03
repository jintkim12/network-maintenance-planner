# Data Center Network Maintenance Planner

At 18:00, a spine reload and an optic replacement both fit the change window. At 18:30, demand rises to 36 Gbps. If spine B1 goes down while that work is in progress, the remaining routes can carry only 30 Gbps. Which change should move?

**[Inspect the change window in the live planner](https://jintkim12.github.io/network-maintenance-planner/)** · [Read the engineering notes](ENGINE.md) · [Inspect the synthetic topology and work orders](fixtures/fabric.json)

[![Interactive planner with the workload topology and a component-level fault inspector](preview.png)](https://jintkim12.github.io/network-maintenance-planner/)

## Change review

The fixture contains three workload pods, four spines, 20 physical circuits and a WAN handoff. Some circuits in different fabrics share a physical duct. Demand changes twice per hour, and one transit circuit is already offline in the second window.

| Schedule | Work performed | Failed capacity checks |
| --- | --- | ---: |
| Unchanged fabric | No maintenance | 0 of 278 |
| Proposed change | Six changes in four windows | 7 of 246 |
| Recommended change | Same six changes in four windows, with different staging | 0 of 246 |

The scheduler leaves the 19:00 window free, uses a later window for the API cross-connect, and finishes by 23:00. Four occupied windows is the minimum under the crew, dependency, concurrency and capacity constraints in the fixture. The last window has just **1 Gbps of proportional headroom** in its limiting case. A safe schedule here has little margin for an error in the demand forecast.

## Reproduce the decision

From the repository root, run the following with Python 3.11 or later. All dependencies are in the standard library.

```sh
python engine.py
python verify_evidence.py
python build_ui.py
python -m unittest discover -v
```

Open `index.html` directly in a browser. Compare the proposed and recommended schedules, select 18:30, then inspect spine B1. The link table shows how much traffic each surviving circuit carries and the capacity of each circuit on the limiting cut.

The planner tests each traffic sample with the existing outage, scheduled work and one additional failure of a circuit, spine, or shared physical route. A component already fully removed by maintenance cannot fail again, which explains the different check counts. Each check produces a feasible link-by-link flow and the physical cut that limits proportional demand growth. A second program checks all **770** results against the fixture, including conservation of flow, independently computed maximum deliverable traffic, circuit capacities, and case coverage.

## Boundaries of the model

This is a synthetic, single-destination egress model with splittable traffic. It assumes traffic can move immediately to the surviving paths. Production change approval would also need observed device and circuit state, routing policy, convergence time, traffic imbalance, and a rollback procedure. The source, inputs and evidence are public so the results can be reproduced and challenged.
