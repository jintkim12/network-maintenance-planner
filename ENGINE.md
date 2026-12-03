# Capacity model and schedule proof

The change coordinator has five hours to complete six one-hour tasks. One transit circuit is already unavailable during the second hour. The decision is whether the fabric can carry each half-hour's demand throughout each maintenance window, including after losing any one additional modeled component.

## Reproduce the shift

Python 3.10+ and the standard library are sufficient. Run these commands in the project directory.

```shell
python engine.py
python -m unittest -v test_engine
```

The first command reads [the synthetic fixture](fixtures/fabric.json) and regenerates [the scenario evidence](evidence.json). Use `--fixture PATH --output PATH` for an alternate workload. The replay test compares the generated JSON to the committed evidence byte for byte. One test independently enumerates all 15,625 possible window assignments to check the scheduler's minimum.

| Plan | Failed checks | Total checks | Occupied windows |
| --- | ---: | ---: | ---: |
| Unchanged fabric | 0 | 278 | 0 |
| Proposed change window | 7 | 246 | 4 |
| Verified change schedule | 0 | 246 | 4 |

A check is one demand sample under one component condition. The unchanged fabric includes the known degraded circuit. Components already fully offline are excluded from additional-failure counts. Multiple component identities can cause the same routing result.

## Trace the failure by hand

Open the proposed plan, W1, 18:30, **South building duct**.

1. C01 takes spine A1 out of service. C02 also removes the first 10 Gbps circuit on A2.
2. The south duct failure removes the second circuits on A2 and B2. Three 10 Gbps transit circuits remain on B1 and B2.
3. The pods offer 16, 11 and 9 Gbps. Every WAN-bound path crosses those three circuits. Together they can carry 30 of the requested 36 Gbps. No routing decision can recover the missing 6 Gbps.
4. The maximum-flow trace assigns 16 Gbps to API, 11 to storage and 3 to operations. This is one valid allocation when the cut saturates. A different priority policy could move the 6 Gbps shortfall to another pod.

At 18:00, the *same* change and duct failure carries all 29 Gbps. At 18:30 with the duct intact it also passes. A start-of-window check or ordinary connectivity check misses the bad combination. A separate unit fixture has three parallel circuits and demonstrates a duct outage that fails even though every individual circuit outage passes.

## The recommended shift

| Window | Change assignment | Minimum proportional spare in Gbps |
| --- | --- | ---: |
| W1 · 18:00–19:00 | C01 · Reload spine A1 | 4 |
| W2 · 19:00–20:00 | No changes. B2's second transit circuit is already unavailable. | 4 |
| W3 · 20:00–21:00 | C05 · Recertify API cross-connect | 8 |
| W4 · 21:00–22:00 | C02 · Replace A2 transit optic, C06 · Recertify operations cross-connect | 15 |
| W5 · 22:00–23:00 | C03 · Replace B1 transit optic, C04 · Reload spine B2 | 1 |

Each change is restored before the next window. The W5 result leaves just 1 Gbps under its tightest condition. Choosing an operating margin greater than zero would change the acceptance question.

## Routing and capacity

The fixture represents three rack-group handoffs, four spines distributed between two fabrics, and a common WAN handoff. Its 20 directed physical links include eight independent 10 Gbps transit circuits arranged in parallel pairs. Three named cable routes can each remove multiple physical links. A component scenario removes one circuit, all links on one spine, or all circuits sharing one named route. These outages are superimposed on known failures and planned outages with set union.

The model carries upstream traffic to a single sink. Different pods can share the same physical circuit. Their rates may split between any available paths. Each capacity applies to one direction. Demand remains constant during each half-hour sample. The virtual pod and WAN handoffs are demand boundaries. Latency, packet loss, flow hashing, downstream demand, protocol convergence, transient reconvergence loss, and hardware behavior are outside this steady-state calculation. There is no connection to network devices or production traffic.

A super-source injects each pod's offered demand into the fabric. Edmonds–Karp finds the greatest deliverable aggregate by repeatedly augmenting a residual path. Separate forward and reverse residual arcs preserve parallel-circuit capacities. A trace records all positive link flows and any unserved demand at each pod.

Capacity headroom answers a different question. If all pods scale by the same factor, how much room remains? For each physical node set S excluding the gateway, compute active outgoing capacity C(S) and offered pod demand D(S) inside S. Feasible scaling requires `scale × D(S) ≤ C(S)` for every such cut. The largest feasible scale is the smallest `C(S) / D(S)` over cuts with positive offered demand. The augmented max-flow/min-cut theorem makes these conditions sufficient in this single-sink, splittable-flow model.

The engine enumerates physical node subsets, caches the minimum capacity for each pod subset at a given outage, and compares ratios by integer cross multiplication. Displayed headroom is `floor(total_demand × (scale − 1))` Gbps. Under localized overload, its signed magnitude can differ from demand minus maximum aggregate flow. The evidence includes the limiting cut's nodes, active links, constrained pods, capacity and demand. The exact cut enumerator supports up to 13 physical nodes.

## Why four windows are sufficient and necessary

The scheduler tracks the current window and completed changes. In each state, it considers every subset of ready changes up to the two-job limit, including an idle window. It rejects batches with competing crews, shared work on the same circuit, or any infeasible demand/failure condition. A prerequisite must finish in an earlier window. Even an idle window must survive its known and additional failures.

Dynamic programming minimizes occupied windows, then earliest completion, then uses a stable lexicographic tie-break between equivalent schedules. Across 38 reachable states it considered 115 candidate batches. Seven failed crew checks and 54 failed capacity checks. Other rejected paths could not finish all six tasks inside the horizon. No three-window solution exists for these inputs. The search optimizes the modeled shift and does not predict real outage likelihood.

## Evidence fields

- `baseline`, `proposed`, and `recommended` contain ordered window results. Each result provides its assignments, failure count, all checks, and the worst check by greatest shortfall followed by lowest headroom.
- `component = normal` means there is no additional fault. Known and planned outages still apply. `offline` is the complete unavailable link set.
- `flows` contains positive directed link flows in Gbps. Every missing key has zero flow. `unserved` records the undelivered rate per pod.
- `cut_nodes` contains the source side of the limiting physical cut, excluding the virtual injection source. `cut` lists active physical edges leaving it. `cut_capacity` is their summed capacity. `cut_pods` and `cut_demand` identify the offered load inside that cut.
- `search` contains counts for the exact scheduler and the optimal completion result. These are workload-dependent counts.
