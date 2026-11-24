"""公共基础参考数据，只读缓存；首次/过期数据在响应后补采，不阻塞费用展示。"""
import logging
from math import isfinite

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from backend.core.reference_data.exchange_rates import (
    ExchangeRateUnavailable, exchange_rate_store, get_exchange_rates, refresh_exchange_rates_if_due,
)
from backend.core.runtime.exchange_rate_projection import node_projection_port

router = APIRouter()
logger = logging.getLogger(__name__)


def _node_projection(base: str) -> dict | None:
    """启用候选服务时，由 Node 基于 Python 提供的快照生成响应。"""
    port = node_projection_port()
    if port is None:
        return None

    payload = {**exchange_rate_store().projection_input(), 'base': base.upper()}
    try:
        with requests.Session() as client:
            client.trust_env = False
            response = client.post(f'http://127.0.0.1:{port}/project', json=payload,
                                   timeout=(0.25, 0.75), allow_redirects=False)
            if response.status_code != 200:
                return None
            result = response.json()
    except (requests.RequestException, ValueError):
        logger.debug('Exchange rate Node projection unavailable', exc_info=True)
        return None

    if not isinstance(result, dict) or result.get('protocol') != 1 or not isinstance(result.get('body'), dict):
        return None
    body = result['body']
    if result.get('status') == 404 and body.get('detail') == f'不支持的币种：{payload["base"]}':
        raise HTTPException(404, body['detail'])
    rates = body.get('rates')
    if (result.get('status') == 200 and body.get('base') == payload['base'] and isinstance(rates, dict)
            and rates and all(type(rate) in (int, float) and isfinite(rate) for rate in rates.values())):
        return body
    return None


@router.get('')
def read_exchange_rates(background_tasks: BackgroundTasks, response: Response, base: str = Query('USD', pattern=r'^[A-Za-z]{3}$')):
    if exchange_rate_store().due():
        background_tasks.add_task(refresh_exchange_rates_if_due)
    try:
        projected = _node_projection(base)
        response.headers['X-CodeYun-Exchange-Rates-Projection'] = 'typescript' if projected is not None else 'python'
        return projected if projected is not None else get_exchange_rates(base)
    except ExchangeRateUnavailable as exc:
        return JSONResponse(status_code=503, content={'detail': str(exc)}, background=background_tasks)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
