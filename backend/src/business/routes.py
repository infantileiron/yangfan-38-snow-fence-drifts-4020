from fastapi import APIRouter, Depends, HTTPException

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.models.account import Account
from src.routes.dependencies import current_account
from src.schemas.requests import CsvReturnRequest, ReturnBatchRequest, SupplementReturnRequest
from src.services import exports, reviews, runs, supplements

from .dispatch import work_packets

router = APIRouter()


@router.get("/domain/snow-transect-packets/{run_id}", summary="读取样线补测次序与已签发走线")
def read_transect_packets(run_id: str):
    with Session() as db:
        run = runs.require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "计算完成后才能读取样线补测包。")
        review = reviews.lookup(db, run_id)
        approved = review.samples if review and review.decision == Decision.APPROVE.value else []
        # 已签未回的点沿用上一轮原走线与原分流任务，不参与本轮重新分流。
        inherited = supplements.inherited_route_points(db, run)
        packets = work_packets(run.result["rows"], approved, inherited)
        return {"run_id": run.id, **packets, "inherited_signed": inherited}


# ---------------------------------------------------------------- 补测单

@router.get("/supplement-orders", summary="已发补测单列表（按签发时间倒序）")
def list_supplement_orders():
    return supplements.list_orders()


@router.get("/supplement-orders/{order_id}", summary="补测单详情：已签点逐点回传状态与批次")
def get_supplement_order(order_id: str):
    return supplements.order_detail(order_id)


@router.get("/supplement-orders/{order_id}/batches", summary="读取补测单的分批回传记录")
def list_return_batches(order_id: str):
    return supplements.list_batches(order_id)


@router.get("/supplement-orders/{order_id}/returns", summary="读取补测单的回传批次（同 /batches）")
def list_order_returns(order_id: str):
    return supplements.list_batches(order_id)


@router.post("/supplement-orders/{order_id}/returns", status_code=201,
             summary="补测队分批交回已签点雪深（幂等重试，同点异深拦截）")
def submit_order_returns(
    order_id: str,
    body: ReturnBatchRequest,
    account: Account = Depends(current_account),
):
    return supplements.submit_batch(order_id, body, account.email)


@router.post("/supplement-orders/{order_id}/returns/csv", status_code=201,
             summary="以 sample_id,depth_cm CSV 分批交回雪深")
def submit_order_returns_csv(
    order_id: str,
    body: CsvReturnRequest,
    account: Account = Depends(current_account),
):
    return supplements.submit_csv_batch(
        order_id, body.csv, account.email, body.resolved_idempotency_key()
    )


@router.get("/supplement-orders/{order_id}/handoff.csv",
            summary="导出已发补测单交接明细（含已回传深度）")
def supplement_order_handoff(order_id: str):
    return exports.order_handoff_download(order_id)


# 不带补测单路径的提交入口：请求体中给出 order_id。
@router.post("/supplement-returns", status_code=201, summary="按补测单编号交回一批雪深")
def submit_supplement_return(
    body: SupplementReturnRequest,
    account: Account = Depends(current_account),
):
    order_id = body.resolved_order_id()
    if not order_id:
        raise HTTPException(422, "请求体需要 order_id。")
    return supplements.submit_batch(order_id, body, account.email)


@router.post("/return-batches", status_code=201, summary="登记一个回传批次（请求体含 order_id）")
def submit_return_batch_alias(
    body: SupplementReturnRequest,
    account: Account = Depends(current_account),
):
    order_id = body.resolved_order_id()
    if not order_id:
        raise HTTPException(422, "请求体需要 order_id。")
    return supplements.submit_batch(order_id, body, account.email)


# 以计算单为入口：一张已签发计算单对应唯一补测单。
@router.post("/runs/{run_id}/returns", status_code=201, summary="对计算单对应的补测单交回雪深")
def submit_run_returns(
    run_id: str,
    body: ReturnBatchRequest,
    account: Account = Depends(current_account),
):
    with Session() as db:
        order = supplements.require_order_for_run(db, run_id)
        order_id = order.id
    return supplements.submit_batch(order_id, body, account.email)


@router.post("/runs/{run_id}/backfill", status_code=201, summary="回填该计算单已签点的雪深")
def submit_run_backfill(
    run_id: str,
    body: ReturnBatchRequest,
    account: Account = Depends(current_account),
):
    with Session() as db:
        order = supplements.require_order_for_run(db, run_id)
        order_id = order.id
    return supplements.submit_batch(order_id, body, account.email)


@router.get("/runs/{run_id}/supplement-order", summary="读取计算单对应的已发补测单")
def get_run_supplement_order(run_id: str):
    return supplements.order_for_run_view(run_id)


# ---------------------------------------------------------------- 等价路径别名
# 不同接入方可能使用 survey/orders/backfill 等命名，同一组处理函数挂到等价路径。

for alias_prefix in ("/survey-orders", "/orders", "/backfill-orders"):
    router.add_api_route(alias_prefix, list_supplement_orders, methods=["GET"])
    router.add_api_route(f"{alias_prefix}/{{order_id}}", get_supplement_order, methods=["GET"])
    router.add_api_route(
        f"{alias_prefix}/{{order_id}}/returns",
        submit_order_returns, methods=["POST"], status_code=201,
    )
    router.add_api_route(
        f"{alias_prefix}/{{order_id}}/returns",
        list_order_returns, methods=["GET"],
    )
    router.add_api_route(
        f"{alias_prefix}/{{order_id}}/batches",
        submit_order_returns, methods=["POST"], status_code=201,
    )
    router.add_api_route(
        f"{alias_prefix}/{{order_id}}/batches",
        list_return_batches, methods=["GET"],
    )

for alias_suffix in ("/return-batches", "/batch-returns", "/return"):
    router.add_api_route(
        f"/supplement-orders/{{order_id}}{alias_suffix}",
        submit_order_returns, methods=["POST"], status_code=201,
    )
for alias_suffix in ("/return-batches", "/batch-returns"):
    router.add_api_route(
        f"/supplement-orders/{{order_id}}{alias_suffix}",
        list_return_batches, methods=["GET"],
    )
