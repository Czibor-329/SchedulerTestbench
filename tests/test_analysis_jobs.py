"""测试组后台分析任务回归测试。"""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from app.backend.analysis_jobs import (
    create_test_group_analysis_job,
    read_test_group_analysis_job,
)


class AnalysisJobTests(unittest.TestCase):
    """验证分析任务能够报告进度并返回所选指标结果。"""

    def _run_job(self, payload: dict, saved_results: dict) -> dict:
        """创建后台任务并等待终态快照，统一各用例的轮询和超时处理。"""
        with patch(
            "app.backend.analysis_jobs.read_result",
            side_effect=lambda result_id: saved_results.get(result_id),
        ):
            job = create_test_group_analysis_job(payload)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                snapshot = read_test_group_analysis_job(job["id"])
                if snapshot and snapshot["status"] not in {"queued", "running"}:
                    return snapshot
                time.sleep(0.01)
        self.fail("分析任务未在预期时间内结束")

    def test_job_completes_selected_metrics_without_reference_comparison(self) -> None:
        """任务应读取运行制品、限制指标，并且不再生成相对参考差异。"""
        saved_results = {
            "r1": {
                "MoveList": [{"MoveType": 9, "ModuleName": "PM1", "StartTime": 0, "EndTime": 10}],
                "RunMetricsMetadata": {"cpuTimeMs": 5, "recomputeCount": 1},
            },
            "r2": {
                "MoveList": [{"MoveType": 9, "ModuleName": "PM1", "StartTime": 0, "EndTime": 12}],
                "RunMetricsMetadata": {"cpuTimeMs": 7, "recomputeCount": 1},
            },
        }
        payload = {
            "device": {"Stations": {"PM1": {"Type": "ProcessChamber"}}, "Robots": {}},
            "routes": [],
            "metricIds": ["makespan", "average_recompute_time"],
            "timeBudgetSeconds": 10,
            "cases": [
                {"id": "one", "name": "一", "status": "succeeded", "validation": "passed", "makespan": 10, "resultId": "r1", "rounds": [], "comparisonKey": "same"},
                {"id": "two", "name": "二", "status": "succeeded", "validation": "passed", "makespan": 12, "resultId": "r2", "rounds": [], "comparisonKey": "same"},
            ],
        }

        snapshot = self._run_job(payload, saved_results)

        self.assertEqual("completed", snapshot["status"])
        self.assertEqual(100, snapshot["progress"])
        self.assertEqual(["basic"], snapshot["result"]["selectedMetricGroups"])
        self.assertEqual(
            ["makespan", "average_recompute_time"],
            snapshot["result"]["selectedMetricIds"],
        )
        self.assertEqual(6, snapshot["result"]["medianAverageRecomputeTimeMs"])
        self.assertNotIn("referenceCaseId", snapshot["result"])
        self.assertNotIn("referenceDeltas", snapshot["result"]["cases"][1])
        self.assertNotIn("referenceComparable", snapshot["result"]["cases"][1])
        self.assertEqual(12, snapshot["result"]["cases"][1]["makespan"])

    def test_legacy_resource_utilization_metric_maps_to_bottleneck(self) -> None:
        """旧“资源利用率”请求应与本版瓶颈利用率同口径，并与瓶颈指标合并为一项。"""
        saved_results = {
            "r1": {
                "MoveList": [{"MoveType": 9, "ModuleName": "PM1", "StartTime": 0, "EndTime": 10}],
                "RunMetricsMetadata": {"cpuTimeMs": 5, "recomputeCount": 1},
            },
        }
        for metric_ids in (
            ["resource_utilization"],
            ["resource_utilization", "bottleneck_candidates"],
            ["bottleneck_candidates", "resource_utilization"],
        ):
            with self.subTest(metric_ids=metric_ids):
                payload = {
                    "device": {"Stations": {"PM1": {"Type": "ProcessChamber"}}, "Robots": {}},
                    "routes": [],
                    "metricIds": metric_ids,
                    "timeBudgetSeconds": 10,
                    "cases": [{
                        "id": "one", "name": "一", "status": "succeeded", "validation": "passed",
                        "makespan": 10, "resultId": "r1", "rounds": [], "comparisonKey": "same",
                    }],
                }

                snapshot = self._run_job(payload, saved_results)

                self.assertEqual(["bottleneck_candidates"], snapshot["result"]["selectedMetricIds"])
                self.assertEqual(["basic", "bottleneck"], snapshot["result"]["selectedMetricGroups"])

    def test_resource_metric_recovers_frozen_recipe_and_requests_throughput(self) -> None:
        """只选达成率也自动计算产能，且不采用请求中缺少加工时间的共享路径。"""
        from tests.support.resource_capacity_fixtures import resource_capacity_recording, resource_capacity_moves
        recording = resource_capacity_recording()
        snapshot = self._run_job({
            "device": {"Stations": {}, "Robots": {}}, "routes": [],
            "metricIds": ["resource_capacity_attainment"], "timeBudgetSeconds": 10,
            "cases": [{"id": "resource", "resultId": "resource-frozen", "rounds": [],
                       "status": "succeeded", "validation": "passed"}],
        }, {"resource-frozen": {"MoveList": resource_capacity_moves(), "ReplayContext": recording}})
        self.assertEqual("completed", snapshot["status"])
        self.assertEqual(["basic", "resource_capacity", "throughput"], snapshot["result"]["selectedMetricGroups"])
        metric = snapshot["result"]["cases"][0]["resourceCapacity"]
        self.assertAlmostEqual(.88, metric["attainmentRatio"])


if __name__ == "__main__":
    unittest.main()
