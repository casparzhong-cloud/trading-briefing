#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Broker Plugin Interface
========================
持仓数据源插件化抽象——让 pipeline 对接任意券商。

标准输出格式（每个 broker 必须返回该结构）：
{
  "ok": bool,
  "positions": [
    {
      "code": "HK.00700",     # 统一格式: HK./US./SH./SZ./BJ.
      "name": "腾讯控股",
      "market": "HK",          # HK/US/SH/SZ/BJ
      "qty": 100.0,
      "cost": 500.0,           # 平均成本
      "price": 510.5,          # 现价
      "market_val": 51050.0,
      "pl_ratio": 2.1,         # 盈亏 %
      "pl_val": 1050.0,
      "currency": "HKD",
    },
    ...
  ],
  "quotes_extra": [...],       # 非持仓但需要的指数/标的（美股指数等）
  "elapsed": 3.2,
}

如何添加新 broker:
1. 继承 BaseBroker
2. 实现 fetch_positions() 和 fetch_quotes_extra()
3. 在 get_broker() 工厂函数中注册
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
import time


@dataclass
class Position:
    code: str
    name: str
    market: str
    qty: float
    cost: float
    price: float
    market_val: float
    pl_ratio: float = 0.0
    pl_val: float = 0.0
    currency: str = "CNY"
    
    def to_dict(self) -> dict:
        return self.__dict__.copy()


class BaseBroker(ABC):
    """Broker 接口基类"""
    
    name = "base"
    
    def __init__(self, config: dict = None):
        self.config = config or {}
    
    @abstractmethod
    def fetch_positions(self) -> list[Position]:
        """拉取持仓"""
        raise NotImplementedError
    
    def fetch_quotes_extra(self, codes: list[str]) -> list[dict]:
        """拉扩展标的行情（如美股指数），可选实现"""
        return []
    
    def pull_all(self, extra_codes: list[str] = None) -> dict:
        """统一入口，供 pipeline 调用"""
        t = time.time()
        result = {"ok": False, "positions": [], "quotes_extra": [], "elapsed": 0, "broker": self.name}
        try:
            positions = self.fetch_positions()
            result["positions"] = [p.to_dict() for p in positions]
            result["ok"] = True
        except Exception as e:
            result["error"] = str(e)
        
        if extra_codes:
            try:
                result["quotes_extra"] = self.fetch_quotes_extra(extra_codes)
            except Exception as e:
                result["quotes_extra_error"] = str(e)
        
        result["elapsed"] = time.time() - t
        return result


class ManualBroker(BaseBroker):
    """
    手动配置持仓——config 里提供持仓列表，不依赖任何券商API
    适合：没有富途但想用 pipeline 的用户
    """
    name = "manual"
    
    def fetch_positions(self) -> list[Position]:
        holdings = self.config.get("holdings", [])
        positions = []
        for h in holdings:
            code = h.get("code", "")
            # 根据代码前缀推断 market
            if code.startswith("HK."):
                market = "HK"
            elif code.startswith("US."):
                market = "US"
            elif code.startswith("SH."):
                market = "SH"
            elif code.startswith("SZ."):
                market = "SZ"
            elif code.startswith("BJ."):
                market = "BJ"
            else:
                market = "UNKNOWN"
            
            # 拉实时价（用 AKShare 兜底）
            price = h.get("price", 0) or self._fetch_current_price(code)
            cost = float(h.get("cost", 0))
            qty = float(h.get("qty", 0))
            market_val = price * qty
            pl_ratio = (price / cost - 1) * 100 if cost > 0 else 0
            
            positions.append(Position(
                code=code, name=h.get("name", code), market=market,
                qty=qty, cost=cost, price=price, market_val=market_val,
                pl_ratio=pl_ratio, pl_val=(price - cost) * qty,
                currency=h.get("currency", "CNY"),
            ))
        return positions
    
    def _fetch_current_price(self, code: str) -> float:
        """用 AKShare 查现价"""
        try:
            import akshare as ak
            if code.startswith(("SH.", "SZ.", "BJ.")):
                code_num = code.split(".")[1]
                df = ak.stock_zh_a_spot_em()
                row = df[df["代码"] == code_num]
                if len(row) > 0:
                    return float(row.iloc[0]["最新价"])
            elif code.startswith("HK."):
                code_num = code.split(".")[1]
                df = ak.stock_hk_spot_em()
                row = df[df["代码"] == code_num]
                if len(row) > 0:
                    return float(row.iloc[0]["最新价"])
        except Exception:
            pass
        return 0.0


class FutuBroker(BaseBroker):
    """
    富途证券 broker——通过本地 OpenD 拉真实持仓
    要求：已装 futu-api SDK + 本地运行 OpenD
    """
    name = "futu"
    
    def fetch_positions(self) -> list[Position]:
        from futu import OpenSecTradeContext, TrdEnv, RET_OK
        host = self.config.get("host", "127.0.0.1")
        port = self.config.get("port", 11111)
        trd = OpenSecTradeContext(host=host, port=port)
        try:
            ret, df = trd.position_list_query(trd_env=TrdEnv.REAL)
            positions = []
            if ret == RET_OK and df is not None and len(df) > 0:
                for _, r in df.iterrows():
                    positions.append(Position(
                        code=str(r["code"]),
                        name=str(r["stock_name"]),
                        market=str(r["position_market"]),
                        qty=float(r["qty"]),
                        cost=float(r["average_cost"]),
                        price=float(r["nominal_price"]),
                        market_val=float(r["market_val"]),
                        pl_ratio=float(r["pl_ratio"]),
                        pl_val=float(r["pl_val"]),
                        currency=str(r["currency"]),
                    ))
            return positions
        finally:
            trd.close()
    
    def fetch_quotes_extra(self, codes: list[str]) -> list[dict]:
        """富途拉扩展标的快照"""
        from futu import OpenQuoteContext, RET_OK
        host = self.config.get("host", "127.0.0.1")
        port = self.config.get("port", 11111)
        ctx = OpenQuoteContext(host=host, port=port)
        try:
            ret, snap = ctx.get_market_snapshot(codes)
            result = []
            if ret == RET_OK and snap is not None:
                for _, r in snap.iterrows():
                    result.append({
                        "code": str(r["code"]),
                        "name": str(r.get("name", "")),
                        "price": float(r["last_price"]),
                        "change_pct": float(r.get("change_rate", 0)),
                    })
            return result
        finally:
            ctx.close()


# TODO: ChinaSecuritiesBroker（招商证券）当主人申请了 QMT 之后实现


def get_broker(broker_config: dict) -> BaseBroker:
    """
    工厂函数：根据配置返回对应 broker 实例
    
    broker_config 示例：
      {"type": "futu", "host": "127.0.0.1", "port": 11111}
      {"type": "manual", "holdings": [{"code": "HK.00700", ...}]}
    """
    broker_type = broker_config.get("type", "manual")
    if broker_type == "futu":
        return FutuBroker(config=broker_config)
    elif broker_type == "manual":
        return ManualBroker(config=broker_config)
    else:
        raise ValueError(f"未知 broker 类型: {broker_type}。可选: futu / manual")


if __name__ == "__main__":
    # 测试
    print("=== 测试 ManualBroker ===")
    cfg = {
        "type": "manual",
        "holdings": [
            {"code": "HK.00700", "name": "腾讯", "cost": 500, "qty": 19, "price": 510.5, "currency": "HKD"},
            {"code": "SH.600519", "name": "贵州茅台", "cost": 1500, "qty": 10, "price": 1400, "currency": "CNY"},
        ]
    }
    b = get_broker(cfg)
    r = b.pull_all()
    import json
    print(json.dumps(r, ensure_ascii=False, indent=2))
