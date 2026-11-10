"""研究用确定性扫描入口：只读取命令行教学参数，把数值见证写入 .tmp/。

研究核归属 app.backend.theory_capacity，不加载设备主数据，不修改生产调度。
从仓库根运行 python -m prototypes.vacuum_cleaning_research.scan_periodic_policies。
默认扫描 m=1..3、p=20/60/120、C=0/20/120/600、K=2/5/25。
"""
import argparse
import json
from itertools import product
from pathlib import Path
from time import perf_counter

from app.backend.theory_capacity.vacuum_cleaning_model import Parameters, enumerate_candidates


def main():
    """执行显式参数笛卡尔积；失败报错，输出文件必须处于仓库 .tmp/ 内。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--m", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--p", type=int, nargs="+", default=[20, 60, 120])
    parser.add_argument("--C", type=int, nargs="+", default=[0, 20, 120, 600])
    parser.add_argument("--K", type=int, nargs="+", default=[2, 5, 25])
    parser.add_argument("--a", type=int, default=5)
    parser.add_argument("--d", type=int, default=2)
    parser.add_argument("--delays", type=int, nargs="+")
    parser.add_argument("--all-skip-masks", action="store_true", help="枚举非空 PM 补片掩码，而非只在所有腔到期时跳过补片")
    parser.add_argument("--compact", action="store_true", help="非基线/最优候选仅保留证书、来源和校验结果；完整见证可由来源重建")
    parser.add_argument("--output", default=".tmp/vacuum-cleaning-research/scan.json")
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    output = Path(args.output).resolve()
    if not output.is_relative_to(repository/".tmp"):
        parser.error("研究输出必须位于仓库 .tmp/ 内")
    started, rows = perf_counter(), []
    for m, p, cleaning, threshold in product(args.m, args.p, args.C, args.K):
        parameters = Parameters(m=m, p=p, C=cleaning, K=threshold, a=args.a, d=args.d)
        masks = list(range(1, 1 << m)) if args.all_skip_masks else None
        result = enumerate_candidates(parameters, delays=args.delays, skip_masks=masks)
        if args.compact:
            for candidate in result["candidates"]:
                if candidate["id"] not in {result["baselineId"], result["bestId"]}:
                    for field in ("witness", "services", "serviceStartSeconds"):
                        candidate.pop(field)
                    candidate["witnessOmitted"] = "compact-output-regenerate-from-sources"
        rows.append(result)
        print(json.dumps({"parameters": result["parameters"], "bestWph": result["bestWph"], "improvementPercent": result["improvementPercent"], "candidates": result["enumeration"]["uniqueWords"]}, ensure_ascii=False), flush=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"schemaVersion": 1, "deterministic": True, "elapsedSeconds": perf_counter()-started, "compact": args.compact, "rows": rows}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "rows": len(rows), "elapsedSeconds": report["elapsedSeconds"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
