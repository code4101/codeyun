"""公共基础参考数据，只读缓存；首次/过期数据在响应后补采，不阻塞费用展示。"""
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import JSONResponse
from backend.core.reference_data.exchange_rates import (
    ExchangeRateUnavailable, exchange_rate_store, get_exchange_rates, refresh_exchange_rates_if_due,
)

router = APIRouter()


@router.get('')
def read_exchange_rates(background_tasks: BackgroundTasks, base: str = Query('USD', pattern=r'^[A-Za-z]{3}$')):
    if exchange_rate_store().due():
        background_tasks.add_task(refresh_exchange_rates_if_due)
    try:
        return get_exchange_rates(base)
    except ExchangeRateUnavailable as exc:
        return JSONResponse(status_code=503, content={'detail': str(exc)}, background=background_tasks)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
