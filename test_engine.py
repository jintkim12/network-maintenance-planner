import json
import unittest
from itertools import product

from engine import HERE, Planner, route


def load_fixture():
    return json.loads((HERE / "fixtures" / "fabric.json").read_text(encoding="utf-8"))


def small_fabric(capacities, demand):
    nodes = [{"id": p, "kind": "pod", "label": p} for p in demand]
    nodes.append({"id": "wan", "kind": "gateway", "label": "WAN"})
    links = [{"id": name, "from": pod, "to": "wan", "capacity": cap, "risk": risk}
             for name, pod, cap, risk in capacities]
    return {"topology": {"nodes": nodes, "links": links}, "changes": [],
            "windows": [{"id": "W", "label": "Window", "known_offline": [],
                         "samples": [{"label": "peak", "demand": demand}]}],
            "max_parallel": 2, "proposed": {}}


class FlowChecks(unittest.TestCase):
    def test_residual_reroute_recovers_feasible_flow(self):
        # The first path occupies a->x. Serving b requires residual cancellation.
        edges = [("ax", "a", "x"), ("ay", "a", "y"), ("bx", "b", "x"),
                 ("xz", "x", "z"), ("yz", "y", "z")]
        links = {key: {"id": key, "from": start, "to": end, "capacity": 1}
                 for key, start, end in edges}
        flows, missing = route("abxyz", links, "z", {"a": 1, "b": 1}, set())
        self.assertEqual(missing, {"a": 0, "b": 0})
        self.assertEqual(flows, {"ay": 1, "bx": 1, "xz": 1, "yz": 1})

    def test_all_individual_circuits_pass_shared_conduit_fails(self):
        fixture = small_fabric([("x", "p", 5, "duct"), ("y", "p", 5, "duct"),
                                ("z", "p", 5, "")], {"p": 9})
        window = Planner(fixture).evaluate_window("W", [])
        self.assertEqual(window["failed_checks"], 1)
        trace = window["worst"]
        self.assertEqual(trace["component"], "risk:duct")
        self.assertEqual((trace["served"], trace["shortfall"]), (5, 4))
        self.assertEqual((trace["flows"], trace["cut"]), ({"z": 5}, ("z",)))

    def test_local_bottleneck_and_proportional_headroom(self):
        fixture = small_fabric([("hot", "p", 6, ""), ("cool", "q", 100, "")],
                               {"p": 7, "q": 2})
        trace = Planner(fixture).evaluate_window("W", [])["checks"][0]
        self.assertEqual(trace["shortfall"], 1)
        self.assertEqual(trace["headroom"], -2)
        self.assertEqual(trace["cut_pods"], ("p",))
        self.assertEqual((trace["cut_capacity"], trace["cut_demand"]), (6, 7))

    def test_offline_union_partial_shared_risk(self):
        fixture = small_fabric([("x", "p", 5, "duct"), ("y", "p", 5, "duct"),
                                ("z", "p", 5, "")], {"p": 5})
        fixture["windows"][0]["known_offline"] = ["x"]
        planner = Planner(fixture)
        outages = {c["id"]: links for c, links in planner.outages(fixture["windows"][0], [])}
        self.assertNotIn("link:x", outages)
        self.assertEqual(outages["risk:duct"], {"x", "y"})
        self.assertEqual(outages["normal"], {"x"})

    def test_profile_input_validation(self):
        for load in (-1, 1.3, True):
            with self.subTest(load=load), self.assertRaisesRegex(ValueError, "demand"):
                Planner(small_fabric([("x", "p", 8, "")], {"p": load}))


class ShiftChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = Planner(load_fixture())
        cls.report = cls.planner.report()

    def test_normal_operation_hides_second_pulse_shared_duct_failure(self):
        checks = self.report["proposed"]["windows"][0]["checks"]
        by_id = {(row["sample"], row["component"]): row for row in checks}
        self.assertEqual(by_id["18:00", "risk:duct-s"]["shortfall"], 0)
        self.assertEqual(by_id["18:30", "normal"]["shortfall"], 0)
        trace = by_id["18:30", "risk:duct-s"]
        self.assertEqual((trace["demand"], trace["served"]), (36, 30))
        self.assertEqual((trace["cut_capacity"], trace["cut_demand"]), (30, 36))

    def test_baseline_and_full_plans(self):
        results = {}
        for case in ("baseline", "proposed", "recommended"):
            windows = self.report[case]["windows"]
            results[case] = (sum(w["failed_checks"] for w in windows),
                             sum(w["total_checks"] for w in windows))
        self.assertEqual(results, {"baseline": (0, 278), "proposed": (7, 246),
                                   "recommended": (0, 246)})

    def test_exhaustive_assignment_confirms_optimal_schedule(self):
        # Enumerate all 5^6 allocations, independently of the planner's memoized search.
        planner = self.planner
        changes = list(planner.changes)
        slots = list(planner.windows)
        best = None
        feasible = 0
        for assignment in product(range(len(slots)), repeat=len(changes)):
            allocation = {wid: [] for wid in slots}
            for change, index in zip(changes, assignment):
                allocation[slots[index]].append(change)
            try:
                planner.validate_proposal(allocation)
            except ValueError:
                continue
            if all(planner.is_safe(wid, tuple(batch)) for wid, batch in allocation.items()):
                feasible += 1
                rank = (len(set(assignment)), max(assignment) + 1)
                best = min(best, rank) if best else rank
        self.assertGreater(feasible, 1)
        self.assertEqual(best, (4, 5))
        self.assertEqual(self.report["search"]["minimum_occupied_windows"], best[0])
        self.assertEqual(self.report["search"]["earliest_finish_window"], slots[best[1] - 1])

    def test_impossible_idle_window_blocks_schedule(self):
        fixture = load_fixture()
        fixture["windows"][2]["samples"][0]["demand"]["api"] = 200
        plan, _ = Planner(fixture).schedule()
        self.assertIsNone(plan)

    def test_wrong_order_and_duplicate_assignment_are_rejected(self):
        fixture = load_fixture()
        proposal = fixture["proposed"]
        proposal["W1"][0], proposal["W4"][1] = proposal["W4"][1], proposal["W1"][0]
        with self.assertRaisesRegex(ValueError, "Operational constraint"):
            self.planner.validate_proposal(proposal)
        proposal = {"W1": ["C01"], "W2": ["C01"]}
        with self.assertRaisesRegex(ValueError, "Invalid change assignment"):
            self.planner.validate_proposal(proposal)

    def test_published_evidence_is_exact_replay(self):
        expected = json.dumps(self.report, ensure_ascii=False, separators=(",", ":")) + "\n"
        self.assertEqual((HERE / "evidence.json").read_bytes(), expected.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
