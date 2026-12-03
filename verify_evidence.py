"""Check published routing certificates independently of the planner implementation."""

import argparse
from fractions import Fraction
from itertools import combinations
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


class CutOracle:
    """An exhaustive reference for small topologies, independent of the routing solver."""

    def __init__(self, topology):
        self.links = {edge["id"]: edge for edge in topology["links"]}
        self.nodes = {node["id"]: node["kind"] for node in topology["nodes"]}
        self.pods = {node for node, kind in self.nodes.items() if kind == "pod"}
        transit = sorted(node for node, kind in self.nodes.items() if kind != "gateway")
        require(len(transit) <= 16, "reference verifier supports up to 16 non-gateway nodes")
        self.cuts = {}
        for k in range(len(transit) + 1):
            for members in combinations(transit, k):
                inside = frozenset(members)
                self.cuts[inside] = {
                    key for key, edge in self.links.items()
                    if edge["from"] in inside and edge["to"] not in inside
                }

    def check(self, trace, demand, offline):
        total = sum(demand.values())
        require(set(trace["offline"]) == offline, "offline links differ from the scenario")
        require(trace["demand"] == total, "total demand differs from the scenario")
        require(set(demand) == self.pods, "pod set differs from the topology")
        balance = dict.fromkeys(self.nodes, 0)
        for name, amount in trace["flows"].items():
            require(name in self.links, f"unknown flow link {name}")
            edge = self.links[name]
            limit = 0 if name in offline else edge["capacity"]
            require(type(amount) is int and 0 <= amount <= limit, f"capacity exceeded on {name}")
            balance[edge["from"]] -= amount
            balance[edge["to"]] += amount
        served = 0
        for name, kind in self.nodes.items():
            if kind == "pod":
                missing = trace["unserved"][name]
                require(0 <= missing <= demand[name], f"invalid unmet demand at {name}")
                require(balance[name] == missing - demand[name], f"unbalanced routing at {name}")
            elif kind == "gateway":
                served += balance[name]
            else:
                require(balance[name] == 0, f"unbalanced routing at {name}")
        require(served == trace["served"] and total - served == trace["shortfall"], "served total mismatch")

        # A conceptual super-source injects each pod's demand. A cut pays for
        # links leaving its physical nodes AND injection arcs to pods outside it.
        best_served = total
        lowest_scale = None
        witness = frozenset(trace["cut_nodes"])
        require(witness in self.cuts, "reported cut contains unknown nodes or a sink")
        for inside, leaving in self.cuts.items():
            active = leaving - offline
            capacity = sum(self.links[key]["capacity"] for key in active)
            inside_demand = sum(demand[pod] for pod in self.pods & inside)
            best_served = min(best_served, total - inside_demand + capacity)
            if inside_demand:
                scale = Fraction(capacity, inside_demand)
                lowest_scale = scale if lowest_scale is None else min(scale, lowest_scale)
            if inside == witness:
                require(set(trace["cut_pods"]) == self.pods & inside, "cut pods mismatch")
                require(active == set(trace["cut"]), "cut link witness mismatch")
                require(capacity == trace["cut_capacity"] and inside_demand == trace["cut_demand"],
                        "cut capacity or enclosed demand mismatch")
        require(best_served == served, "routing does not match the independent maximum-flow bound")
        require(lowest_scale is not None and trace["cut_demand"] > 0, "expected a positive traffic sample")
        require(Fraction(trace["cut_capacity"], trace["cut_demand"]) == lowest_scale,
                "a more restrictive proportional cut exists")
        scaled_margin = total * (lowest_scale - 1)
        require(trace["headroom"] == scaled_margin.numerator // scaled_margin.denominator,
                "headroom does not match the cut")


def verify(fixture, evidence):
    for key in ("topology", "changes", "windows"):
        require(fixture[key] == evidence[key], f"{key} differs from the original fixture")
    oracle = CutOracle(fixture["topology"])
    changes = {change["id"]: change for change in fixture["changes"]}
    components = {case["id"]: set(case["offline"]) for case in evidence["components"]}
    expected_outages = [{link} for link in oracle.links]
    expected_outages.extend(
        {key for key, edge in oracle.links.items() if node in (edge["from"], edge["to"])}
        for node, kind in oracle.nodes.items() if kind == "spine"
    )
    expected_outages.extend(
        {key for key, edge in oracle.links.items() if edge["risk"] == risk}
        for risk in fixture["topology"]["risk_groups"]
    )
    require(components.get("normal") == set(), "missing no-failure case")
    require(sorted(sorted(s) for s in components.values()) == sorted(sorted(s) for s in [set(), *expected_outages]),
            "failure catalog omits or duplicates a physical component")
    count = 0
    for plan_name in ("baseline", "proposed", "recommended"):
        windows = evidence[plan_name]["windows"]
        require([w["id"] for w in windows] == [w["id"] for w in fixture["windows"]], "missing window")
        done = set()
        for source, result in zip(fixture["windows"], windows):
            tasks = result["changes"]
            window_id = source["id"]
            if plan_name == "baseline":
                require(not tasks, "baseline contains maintenance")
            if plan_name == "proposed":
                require(tasks == fixture["proposed"][window_id], "proposed schedule differs from fixture")
            require(len(set(tasks)) == len(tasks) and done.isdisjoint(tasks), "repeated task")
            require(len(tasks) <= fixture["max_parallel"], "concurrency exceeds fixture limit")
            require(len({changes[t]["team"] for t in tasks}) == len(tasks), "double-booked crew")
            require(all(set(changes[t]["requires"]) <= done for t in tasks), "missing prerequisite")
            done.update(tasks)
            base = set(source["known_offline"]).union(*(changes[t]["offline"] for t in tasks))
            samples = {sample["label"]: sample["demand"] for sample in source["samples"]}
            expected = {(sample, case) for sample in samples for case in components
                        if case == "normal" or components[case] - base}
            seen = set()
            failed = 0
            for trace in result["checks"]:
                key = (trace["sample"], trace["component"])
                require(key in expected and key not in seen, f"unexpected or duplicate check {key}")
                seen.add(key)
                try:
                    oracle.check(trace, samples[key[0]], base | components[key[1]])
                except ValueError as error:
                    raise ValueError(f"{plan_name} / {window_id} / {key}: {error}") from error
                failed += trace["shortfall"] > 0
            require(seen == expected, f"missing {len(expected - seen)} checks for {window_id}")
            require(result["failed_checks"] == failed and result["safe"] == (failed == 0), "verdict mismatch")
            require(result["total_checks"] == len(seen), "window count mismatch")
            require(result["worst"] in result["checks"], "worst check does not exist")
            count += len(seen)
        require(done == (set() if plan_name == "baseline" else set(changes)), "incomplete plan")
    require(all(w["safe"] for w in evidence["recommended"]["windows"]), "recommended plan fails")
    return count


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=root / "fixtures" / "fabric.json")
    parser.add_argument("--evidence", type=Path, default=root / "evidence.json")
    args = parser.parse_args()
    try:
        checked = verify(json.loads(args.fixture.read_text(encoding="utf-8")),
                         json.loads(args.evidence.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Certificate verification failed: {exc}\n")
    print(f"Verified {checked} routing certificates against the original fixture.")
