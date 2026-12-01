from .priorities import CONFIRMED_DRIFT, ROUTINE, prioritize
from .surface import audit_surface, fit_surface, predict_intervals
from .survey import map_points

BLIND_MAE_LABEL = "独立样线盲测 MAE（cm）"
BASELINE_MAE_LABEL = "中位数基线 MAE（cm）"
COVERAGE_LABEL = "独立样线 95% 区间覆盖率"
BLIND_METRIC_LABELS = (BLIND_MAE_LABEL, BASELINE_MAE_LABEL, COVERAGE_LABEL)


def analyze(rows, parameter, carried_metrics=None):
    training, holdout, candidates = map_points(rows)
    if carried_metrics:
        # 补测回传并入后重拟合：盲测门槛只在首算时评定一次，成绩沿用首算。
        mae = float(carried_metrics["mae"])
        median_mae = float(carried_metrics["median_mae"])
        coverage = float(carried_metrics["coverage"])
    else:
        model = fit_surface(training)
        mae, median_mae, coverage = audit_surface(model, holdout, training)
    # The untouched transects above measure generalization before reusing all observations.
    surface = fit_surface(training + holdout)
    output = [
        prioritize(row, interval, parameter)
        for row, interval in zip(candidates, predict_intervals(surface, candidates))
    ]
    prioritized = sum(point["decision"] != ROUTINE for point in output)
    notes = [
        "先在独立样线评价固定各向异性核的雪深预测误差和区间覆盖，过门槛后以全体实测点重建此轮雪深图。",
        "输出 95% 模型区间包括拟设测量噪声，雪深显示截断至零。阈值跨越与宽区间优先做实测补充。",
        "同轮模拟导雪栅数据用于演示。现场走线只消费已签的排程样点。",
    ]
    if carried_metrics:
        notes.insert(
            0,
            "补测队回传读数已并入实测点重新拟合雪深场；独立样线盲测 MAE、中位数基线与 95% 区间覆盖率沿用首算结果。",
        )
    return {
        "summary": f"{len(output)} 个网格候选中 {prioritized} 个需要走廊核验或补测。",
        "rows": output,
        "metrics": [
            {"label": BLIND_MAE_LABEL, "value": round(mae, 4)},
            {"label": BASELINE_MAE_LABEL, "value": round(median_mae, 4)},
            {"label": COVERAGE_LABEL, "value": round(coverage, 4)},
            {"label": "拟合与盲测通过后汇入的实测点", "value": len(training) + len(holdout)},
            {"label": "深雪下界达到阈值的候选点", "value": sum(point["decision"] == CONFIRMED_DRIFT for point in output)},
        ],
        "notes": notes,
    }
