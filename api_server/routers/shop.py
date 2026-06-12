from __future__ import annotations

from fastapi import APIRouter, Depends

from ..app_context import AppState
from ..cache import get_or_create_cache
from ..response_utils import error_response, image_response, text_response
from .utils import feature_enabled, get_app_state

router = APIRouter(prefix="/api", tags=["shop"])

_SHOP_TTL = 3600  # 商店基本不变，可缓存 1 小时


@router.get("/shop")
async def get_shop(
    state: AppState = Depends(get_app_state),
):
    if state.shop is None or not feature_enabled(state.config, "enable_shop"):
        return error_response("商店查询功能未启用", 503)
    prefer_img = (state.config.get("output") or {}).get("prefer_image_for_shop", True)
    cache = await get_or_create_cache("shop", default_ttl_seconds=_SHOP_TTL, max_size=64)
    key = "global|img={0}".format(int(bool(prefer_img)))

    async def _compute():
        method = None
        for name in ("query_shop", "get_shop", "query"):
            candidate = getattr(state.shop, name, None)
            if callable(candidate):
                method = candidate
                break
        if method is None:
            raise RuntimeError("商店模块接口不匹配")
        return await method(render=prefer_img)

    try:
        result = await cache.get_or_compute(key, _compute, ttl_seconds=_SHOP_TTL)
        if prefer_img and getattr(result, "image", None):
            return image_response(result.image, fallback_text="守望先锋商店")
        return text_response("守望先锋商店")
    except Exception as exc:
        return error_response("查询失败：{0}".format(exc), 500)
