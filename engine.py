"""Offline, deterministic capacity checks and exact maintenance-window scheduling."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from pathlib import Path


HERE = Path(__file__).resolve().parent


def unique_index(records):
    index = {record["id"]: record for record in records}
    if len(index) != len(records) or "" in index:
        raise ValueError("IDs must be unique and nonempty")
    return index


def subsets(items, maximum):
    for size in range(min(len(items), maximum) + 1):
        yield from combinations(items, size)


@dataclass
class Edge:
    target: object
    reverse: int
    remaining: int


def route(nodes, links, sink, demands, offline):
    """Edmonds–Karp with separate residual arcs for every physical circuit."""
    source = object()
    neighbors = {node: [] for node in [*nodes, source]}

    def add(origin, target, capacity):
        edge = Edge(target, len(neighbors[target]), capacity)
        reverse = Edge(origin, len(neighbors[origin]), 0)
        neighbors[origin].append(edge)
        neighbors[target].append(reverse)
        return edge

    entrances = {pod: add(source, pod, load) for pod, load in demands.items()}
    arcs = {link["id"]: add(link["from"], link["to"], link["capacity"])
            for link in links.values() if link["id"] not in offline}
    while True:
        parent = {source: None}
        queue = deque([source])
        while queue and sink not in parent:
            origin = queue.popleft()
            for edge in neighbors[origin]:
                if edge.remaining and edge.target not in parent:
                    parent[edge.target] = (origin, edge)
                    queue.append(edge.target)
        if sink not in parent:
            break
        path = []
        cursor = sink
        while cursor is not source:
            origin, edge = parent[cursor]
            path.append(edge)
            cursor = origin
        quantity = min(edge.remaining for edge in path)
        for edge in path:
            edge.remaining -= quantity
            neighbors[edge.target][edge.reverse].remaining += quantity
    unserved = {pod: edge.remaining for pod, edge in entrances.items()}
    flows = {key: links[key]["capacity"] - edge.remaining for key, edge in arcs.items()
             if edge.remaining < links[key]["capacity"]}
    return flows, unserved


class Planner:
    def __init__(self, fixture):
        self.fixture = fixture
        self.nodes = unique_index(fixture["topology"]["nodes"])
        self.links = unique_index(fixture["topology"]["links"])
        self.changes = unique_index(fixture["changes"])
        self.windows = unique_index(fixture["windows"])
        self.pods = tuple(node for node, info in self.nodes.items() if info["kind"] == "pod")
        gateways = [node for node, info in self.nodes.items() if info["kind"] == "gateway"]
        if len(gateways) != 1 or not self.pods:
            raise ValueError("Exactly one gateway and at least one demand pod required")
        self.sink = gateways[0]
        if len(self.nodes) > 13:
            raise ValueError("Exact cut enumeration supports up to 13 physical nodes")
        if type(fixture["max_parallel"]) is not int or fixture["max_parallel"] < 1:
            raise ValueError("max_parallel must be a positive integer")
        for link in self.links.values():
            if (link["from"] not in self.nodes or link["to"] not in self.nodes
                    or link["from"] == link["to"] or type(link["capacity"]) is not int
                    or link["capacity"] <= 0):
                raise ValueError("Invalid physical link: " + link["id"])
        for change in self.changes.values():
            if (not change["team"] or not change["offline"]
                    or len(set(change["offline"])) != len(change["offline"])
                    or set(change["offline"]) - self.links.keys()
                    or set(change["requires"]) - self.changes.keys()):
                raise ValueError("Invalid change: " + change["id"])
        for window in self.windows.values():
            samples = window["samples"]
            if (not samples or len({s["label"] for s in samples}) != len(samples)
                    or set(window["known_offline"]) - self.links.keys()):
                raise ValueError("Invalid window: " + window["id"])
            for sample in samples:
                demand = sample["demand"]
                if (set(demand) != set(self.pods)
                        or any(type(value) is not int or value < 0 for value in demand.values())
                        or not sum(demand.values())):
                    raise ValueError("Sample needs nonnegative integer demand for every pod")
        self.components = self._components()
        self.cuts = self._cuts()
        # Planner instances have separate caches, which may be collected after each run.
        self.envelope = lru_cache(maxsize=None)(self._envelope)
        self.is_safe = lru_cache(maxsize=None)(self._is_safe)

    def _components(self):
        components = [{"id": "normal", "label": "No additional failure", "offline": []}]
        groups = defaultdict(list)
        for key, link in self.links.items():
            components.append({"id": "link:" + key, "label": "Circuit " + key,
                               "offline": [key]})
            if link.get("risk"):
                groups[link["risk"]].append(key)
        for node, info in self.nodes.items():
            if info["kind"] == "spine":
                affected = [key for key, link in self.links.items()
                            if node in (link["from"], link["to"])]
                components.append({"id": "spine:" + node, "label": info["label"],
                                   "offline": affected})
        names = self.fixture["topology"].get("risk_groups", {})
        for group, affected in sorted(groups.items()):
            components.append({"id": "risk:" + group, "label": names.get(group, group),
                               "offline": affected})
        return components

    def _cuts(self):
        """Physical source-side sets. A nonempty pod subset participates in each cut."""
        interior = sorted(self.nodes.keys() - {self.sink})
        cuts = []
        for members in subsets(interior, len(interior)):
            side = frozenset(members)
            pods = tuple(pod for pod in self.pods if pod in side)
            if pods:
                boundary = tuple(key for key, link in self.links.items()
                                 if link["from"] in side and link["to"] not in side)
                cuts.append((pods, members, boundary))
        return cuts

    def _envelope(self, offline):
        # Equal pod subsets have the same offered load across all demand samples.
        cheapest = {}
        for pods, members, boundary in self.cuts:
            active = tuple(key for key in boundary if key not in offline)
            capacity = sum(self.links[key]["capacity"] for key in active)
            if pods not in cheapest or capacity < cheapest[pods][0]:
                cheapest[pods] = (capacity, members, active)
        return cheapest

    def limiting_cut(self, offline, demands):
        winner = None
        for pods, (cap, nodes, links) in self.envelope(offline).items():
            offered = sum(demands[pod] for pod in pods)
            if offered and (winner is None or cap * winner[1] < winner[0] * offered):
                winner = (cap, offered, pods, nodes, links)
        return winner

    def outages(self, window, change_ids):
        base = set(window["known_offline"])
        for key in change_ids:
            base.update(self.changes[key]["offline"])
        for component in self.components:
            affected = set(component["offline"])
            if not affected or affected - base:
                yield component, frozenset(base | affected)

    def _is_safe(self, window_id, change_ids):
        window = self.windows[window_id]
        for _, offline in self.outages(window, change_ids):
            for sample in window["samples"]:
                capacity, load, *_ = self.limiting_cut(offline, sample["demand"])
                if capacity < load:
                    return False
        return True

    def trace(self, sample, component, offline):
        demands = sample["demand"]
        demand = sum(demands.values())
        capacity, offered, pods, nodes, cut = self.limiting_cut(offline, demands)
        flows, unserved = route(self.nodes, self.links, self.sink, demands, offline)
        shortfall = sum(unserved.values())
        if (shortfall > 0) != (capacity < offered):
            raise AssertionError("Flow feasibility and cut certificate disagree")
        return {"sample": sample["label"], "component": component["id"],
                "component_label": component["label"], "demand": demand,
                "served": demand - shortfall, "shortfall": shortfall,
                "headroom": (demand * (capacity - offered)) // offered,
                "offline": sorted(offline), "flows": flows,
                "cut": cut, "cut_nodes": nodes, "cut_pods": pods,
                "cut_capacity": capacity, "cut_demand": offered,
                "unserved": unserved}

    def evaluate_window(self, window_id, change_ids):
        window = self.windows[window_id]
        checks = [self.trace(sample, component, offline)
                  for sample in window["samples"]
                  for component, offline in self.outages(window, change_ids)]
        failed = sum(check["shortfall"] > 0 for check in checks)
        worst = min(checks, key=lambda row: (-row["shortfall"], row["headroom"]))
        return {"id": window_id, "label": window["label"], "changes": change_ids,
                "known_offline": window["known_offline"], "safe": failed == 0,
                "total_checks": len(checks), "failed_checks": failed, "worst": worst,
                "checks": checks}

    def schedule(self):
        """Exact search over window number and completed-change set (dynamic programming)."""
        ids = tuple(self.windows)
        changes = frozenset(self.changes)
        stats = {"states": 0, "candidate_batches": 0, "crew_rejections": 0,
                 "overlap_rejections": 0, "capacity_rejections": 0}

        @lru_cache(maxsize=None)
        def solve(index, finished):
            stats["states"] += 1
            if index == len(ids):
                return (0, 0, ()) if finished == changes else None
            if len(changes - finished) > (len(ids) - index) * self.fixture["max_parallel"]:
                return None
            eligible = sorted(key for key in changes - finished
                              if set(self.changes[key]["requires"]) <= finished)
            best = None
            for batch in subsets(eligible, self.fixture["max_parallel"]):
                stats["candidate_batches"] += 1
                jobs = [self.changes[key] for key in batch]
                if len({job["team"] for job in jobs}) != len(jobs):
                    stats["crew_rejections"] += 1
                    continue
                touched = [link for job in jobs for link in job["offline"]]
                if len(set(touched)) != len(touched):
                    stats["overlap_rejections"] += 1
                    continue
                if not self.is_safe(ids[index], batch):
                    stats["capacity_rejections"] += 1
                    continue
                tail = solve(index + 1, finished | frozenset(batch))
                if tail is None:
                    continue
                occupied, last, suffix = tail
                rank = (occupied + bool(batch), max(index + 1 if batch else 0, last),
                        (batch,) + suffix)
                if best is None or rank < best:
                    best = rank
            return best

        result = solve(0, frozenset())
        if result is None:
            return None, stats
        occupied, finish, sequence = result
        stats.update(minimum_occupied_windows=occupied, earliest_finish_window=ids[finish-1]
                     if finish else None, parallel_limit=self.fixture["max_parallel"])
        return dict(zip(ids, sequence)), stats

    def report(self):
        self.validate_proposal(self.fixture["proposed"])
        plan, search = self.schedule()
        if plan is None:
            raise ValueError("No feasible schedule for this fixture and horizon")
        result = {key: self.fixture[key] for key in ("title", "units", "topology", "changes",
                                                    "windows", "max_parallel")}
        result["components"] = self.components
        cases = [("baseline", "Unchanged fabric", {}),
                 ("proposed", "Proposed change window", self.fixture["proposed"]),
                 ("recommended", "Verified change schedule", plan)]
        for key, label, allocation in cases:
            result[key] = {"label": label, "windows": [
                self.evaluate_window(wid, allocation.get(wid, [])) for wid in self.windows]}
        result["search"] = search
        return result

    def validate_proposal(self, allocation):
        """A counterexample must be a complete, operationally schedulable proposal."""
        if set(allocation) - self.windows.keys():
            raise ValueError("Unknown window in proposed schedule")
        completed = set()
        for wid in self.windows:
            batch = allocation.get(wid, [])
            if (set(batch) - self.changes.keys() or completed.intersection(batch)
                    or len(set(batch)) != len(batch)
                    or len(batch) > self.fixture["max_parallel"]):
                raise ValueError("Invalid change assignment in " + wid)
            jobs = [self.changes[key] for key in batch]
            links = [link for job in jobs for link in job["offline"]]
            if (any(set(job["requires"]) - completed for job in jobs)
                    or len({job["team"] for job in jobs}) != len(jobs)
                    or len(set(links)) != len(links)):
                raise ValueError("Operational constraint violation in " + wid)
            completed.update(batch)
        if completed != self.changes.keys():
            raise ValueError("Every change must be present exactly once")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=HERE / "fixtures" / "fabric.json")
    parser.add_argument("--output", type=Path, default=HERE / "evidence.json")
    args = parser.parse_args()
    planner = Planner(json.loads(args.fixture.read_text(encoding="utf-8")))
    evidence = planner.report()
    payload = json.dumps(evidence, ensure_ascii=False, separators=(",", ":")) + "\n"
    args.output.write_bytes(payload.encode("utf-8"))
    for key in ("baseline", "proposed", "recommended"):
        windows = evidence[key]["windows"]
        print(f"{key}: {sum(w['failed_checks'] for w in windows)} failed of "
              f"{sum(w['total_checks'] for w in windows)} checks")
    print("Schedule:", [w["changes"] for w in evidence["recommended"]["windows"]])


if __name__ == "__main__":
    main()
