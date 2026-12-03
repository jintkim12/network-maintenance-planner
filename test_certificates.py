import copy
import unittest

from verify_evidence import CutOracle


class RoutingCertificateTests(unittest.TestCase):
    def setUp(self):
        nodes = [{"id": name, "kind": kind} for name, kind in
                 [("p", "pod"), ("s", "spine"), ("g", "gateway")]]
        links = [{"id": name, "from": start, "to": end, "capacity": cap}
                 for name, start, end, cap in [("ps", "p", "s", 8), ("sg", "s", "g", 4)]]
        self.oracle = CutOracle({"nodes": nodes, "links": links})
        self.trace = dict(demand=6, served=4, shortfall=2, headroom=-2, offline=[],
                          flows={"ps": 4, "sg": 4}, cut_nodes=["p", "s"], cut_pods=["p"],
                          cut=["sg"], cut_capacity=4, cut_demand=6, unserved={"p": 2})

    def test_valid_routing_and_cut(self):
        self.oracle.check(self.trace, {"p": 6}, set())

    def test_feasible_but_nonmaximal_flow_fails(self):
        trace = dict(self.trace, served=3, shortfall=3, unserved={"p": 3}, flows={"ps": 3, "sg": 3})
        with self.assertRaisesRegex(ValueError, "maximum-flow"):
            self.oracle.check(trace, {"p": 6}, set())

    def test_plausible_but_nonbinding_cut_fails(self):
        trace = dict(self.trace, cut_nodes=["p"], cut=["ps"], cut_capacity=8)
        with self.assertRaisesRegex(ValueError, "more restrictive"):
            self.oracle.check(trace, {"p": 6}, set())

    def test_rejects_overloaded_link(self):
        trace = copy.deepcopy(self.trace)
        trace["flows"]["sg"] = 5
        with self.assertRaisesRegex(ValueError, "capacity exceeded"):
            self.oracle.check(trace, {"p": 6}, set())
