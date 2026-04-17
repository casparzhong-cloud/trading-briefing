#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市值剪枝 + 行业黑名单过滤器
============================
1. 市值分层：
   - > 5000亿       ❌ 硬排除（非龙头）
   - 2000-5000亿    ⚠️ 降级
   - 100-2000亿     🟢 甜蜜区
   - 50-100亿       🟡 正常
   - < 50亿         ⚠️ 降级（流动性风险）
   - 赛道龙头 5000亿内都保留

2. 行业黑名单（申万一级 · 3年表现自动识别）：
   - 跌幅 > 30%       🔴 硬排除
   - 跑输大盘 > 15%   🟡 降级标记
   - 跑赢大盘 > 30%   🟢 加分
"""
from __future__ import annotations
import time, json
from datetime import datetime, timedelta
from pathlib import Path

CACHE_DIR = Path("/tmp/market_filter_cache")
CACHE_DIR.mkdir(exist_ok=True)

# ==================== 市值剪枝 ====================

MARKET_CAP_RULES = {
    # (下限亿, 上限亿): (等级, 说明)
    "huge":    (5000, float("inf")),   # > 5000亿
    "large":   (2000, 5000),            # 2000-5000亿
    "sweet":   (100, 2000),             # 100-2000亿
    "mid":     (50, 100),                # 50-100亿
    "small":   (0, 50),                  # < 50亿
}

def classify_market_cap(mv_yi: float) -> tuple[str, str]:
    """
    返回 (等级, 说明)
    等级: huge/large/sweet/mid/small
    """
    if mv_yi >= 5000:
        return "huge", f"巨型股（{mv_yi:.0f}亿）"
    elif mv_yi >= 2000:
        return "large", f"大盘股（{mv_yi:.0f}亿）"
    elif mv_yi >= 100:
        return "sweet", f"🟢 甜蜜区（{mv_yi:.0f}亿）"
    elif mv_yi >= 50:
        return "mid", f"中小盘（{mv_yi:.0f}亿）"
    else:
        return "small", f"⚠️ 小盘股（{mv_yi:.0f}亿）"

def market_cap_verdict(mv_yi: float, is_leader: bool = False) -> tuple[bool, str]:
    """
    返回 (是否保留, 原因)
    """
    tier, _desc = classify_market_cap(mv_yi)
    
    if tier == "huge":
        if is_leader:
            return True, f"市值 {mv_yi:.0f}亿（巨型股，因赛道龙头通融）"
        return False, f"❌ 市值 {mv_yi:.0f}亿 > 5000亿（空间有限），非龙头排除"
    
    if tier == "large":
        return True, f"⚠️ 市值 {mv_yi:.0f}亿 偏大，弹性一般"
    
    if tier == "sweet":
        return True, f"🟢 市值 {mv_yi:.0f}亿（甜蜜区）"
    
    if tier == "mid":
        return True, f"🟡 市值 {mv_yi:.0f}亿（中小盘，需看流动性）"
    
    if tier == "small":
        if is_leader:
            return True, f"⚠️ 市值 {mv_yi:.0f}亿（小盘），因龙头+流动性保留"
        return False, f"❌ 市值 {mv_yi:.0f}亿 < 50亿，流动性和波动风险过高"
    
    return True, ""


# ==================== 行业黑名单（申万一级 · 3年表现）====================

INDUSTRY_CACHE_FILE = CACHE_DIR / "industry_3y_ranking.json"
CACHE_TTL_SECONDS = 86400 * 3  # 3 天缓存，不用每天跑

# 申万一级行业代码（31 个）
SW_FIRST_LEVEL = [
    ("801010", "农林牧渔"), ("801030", "基础化工"), ("801040", "钢铁"),
    ("801050", "有色金属"), ("801080", "电子"), ("801110", "家用电器"),
    ("801120", "食品饮料"), ("801130", "纺织服饰"), ("801140", "轻工制造"),
    ("801150", "医药生物"), ("801160", "公用事业"), ("801170", "交通运输"),
    ("801180", "房地产"), ("801200", "商贸零售"), ("801210", "社会服务"),
    ("801230", "综合"), ("801710", "建筑材料"), ("801720", "建筑装饰"),
    ("801730", "电力设备"), ("801740", "国防军工"), ("801750", "计算机"),
    ("801760", "传媒"), ("801770", "通信"), ("801780", "银行"),
    ("801790", "非银金融"), ("801880", "汽车"), ("801890", "机械设备"),
    ("801950", "煤炭"), ("801960", "石油石化"), ("801970", "环保"),
    ("801980", "美容护理"),
]

# 沪深300作为基准
BENCHMARK_CODE = "000300"  # 沪深300

def compute_industry_performance() -> dict:
    """
    计算申万 31 个一级行业过去 3 年的表现：
    返回 {
        "industries": [{name, code, chg_3y, vs_benchmark, verdict, rank}, ...],
        "benchmark_3y": 沪深300 3 年涨幅,
        "blacklist": [...],  # 硬排除
        "warnlist": [...],   # 降级标记
        "whitelist": [...],  # 加分
        "updated_at": iso_time,
    }
    """
    # 检查缓存
    if INDUSTRY_CACHE_FILE.exists():
        age = time.time() - INDUSTRY_CACHE_FILE.stat().st_mtime
        if age < CACHE_TTL_SECONDS:
            try:
                data = json.loads(INDUSTRY_CACHE_FILE.read_text())
                print(f"  ♻️ 使用缓存（{age/3600:.1f}小时前），{len(data.get('industries', []))} 个行业")
                return data
            except: pass
    
    import akshare as ak
    
    print(f"  🔄 拉取申万一级行业 3 年数据（31 个行业 + 基准）...", flush=True)
    t0 = time.time()
    
    # 1. 基准：沪深300 3 年涨幅
    benchmark_chg = 0.0
    try:
        end_date = datetime.now().strftime('%Y%m%d')
        start_date = (datetime.now() - timedelta(days=3*365+10)).strftime('%Y%m%d')
        # 两种方式兜底
        try:
            df_hs300 = ak.index_zh_a_hist(symbol=BENCHMARK_CODE, period='daily',
                                           start_date=start_date, end_date=end_date)
        except:
            df_hs300 = ak.stock_zh_index_daily(symbol='sh000300')
        
        if df_hs300 is not None and len(df_hs300) > 100:
            # 字段兜底
            close_col = '收盘' if '收盘' in df_hs300.columns else 'close'
            # 取 3 年前的数据点
            three_years_ago = datetime.now().date() - timedelta(days=3*365)
            date_col = '日期' if '日期' in df_hs300.columns else 'date'
            # 把日期转为 date 格式
            import pandas as pd
            df_hs300[date_col] = pd.to_datetime(df_hs300[date_col]).dt.date
            df_3y = df_hs300[df_hs300[date_col] >= three_years_ago]
            if len(df_3y) < 50:
                df_3y = df_hs300.tail(700)
            benchmark_chg = (df_3y.iloc[-1][close_col] / df_3y.iloc[0][close_col] - 1) * 100
            print(f"  ✓ 沪深300 3年涨幅: {benchmark_chg:+.1f}%")
    except Exception as e:
        print(f"  ⚠ 沪深300 拉取失败: {str(e)[:60]}，基准用 0")
    
    # 2. 逐个行业
    industries = []
    for code, name in SW_FIRST_LEVEL:
        try:
            df = ak.index_hist_sw(symbol=code, period='day')
            if df is None or len(df) < 100:
                continue
            # 取 3 年前的数据
            three_years_ago = datetime.now().date() - timedelta(days=3*365)
            df_3y = df[df['日期'] >= three_years_ago]
            if len(df_3y) < 100:
                df_3y = df.tail(700)  # 兜底：最后 700 个交易日 ≈ 3 年
            
            start_price = df_3y.iloc[0]['收盘']
            end_price = df_3y.iloc[-1]['收盘']
            chg_3y = (end_price / start_price - 1) * 100
            vs_bench = chg_3y - benchmark_chg
            
            industries.append({
                "name": name,
                "code": code,
                "chg_3y": round(chg_3y, 1),
                "vs_benchmark": round(vs_bench, 1),
            })
        except Exception as e:
            print(f"    ✗ {name}: {str(e)[:40]}")
            continue
    
    # 3. 排序 + 分类
    industries.sort(key=lambda x: x["chg_3y"], reverse=True)
    for i, ind in enumerate(industries):
        ind["rank"] = i + 1
        
        if ind["chg_3y"] < -30:
            ind["verdict"] = "blacklist"
            ind["verdict_reason"] = f"3年跌 {abs(ind['chg_3y']):.1f}% → 硬排除"
        elif ind["vs_benchmark"] < -15:
            ind["verdict"] = "warnlist"
            ind["verdict_reason"] = f"跑输大盘 {abs(ind['vs_benchmark']):.1f}% → 降级"
        elif ind["vs_benchmark"] > 30:
            ind["verdict"] = "whitelist"
            ind["verdict_reason"] = f"跑赢大盘 {ind['vs_benchmark']:+.1f}% → 加分"
        else:
            ind["verdict"] = "neutral"
            ind["verdict_reason"] = ""
    
    result = {
        "industries": industries,
        "benchmark_3y": round(benchmark_chg, 1),
        "blacklist": [i["name"] for i in industries if i["verdict"] == "blacklist"],
        "warnlist": [i["name"] for i in industries if i["verdict"] == "warnlist"],
        "whitelist": [i["name"] for i in industries if i["verdict"] == "whitelist"],
        "updated_at": datetime.now().isoformat(),
        "updated_ts": int(time.time()),
    }
    
    INDUSTRY_CACHE_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    elapsed = time.time() - t0
    print(f"  ✓ 完成，耗时 {elapsed:.1f}s")
    print(f"    硬排除 ({len(result['blacklist'])} 个): {', '.join(result['blacklist']) or '无'}")
    print(f"    降级 ({len(result['warnlist'])} 个):    {', '.join(result['warnlist']) or '无'}")
    print(f"    加分 ({len(result['whitelist'])} 个):   {', '.join(result['whitelist']) or '无'}")
    
    return result


def industry_verdict(industry_full: str, perf_data: dict = None) -> tuple[str, str]:
    """
    判断一个行业的处置：
    industry_full: 类似"电子-半导体-数字芯片设计"（同花顺行业）或简单名称
    返回 (verdict: pass/warn/block, reason)
    """
    if not industry_full:
        return "pass", ""
    
    if perf_data is None:
        perf_data = compute_industry_performance()
    
    # 匹配申万一级（取同花顺行业的第一段，或直接匹配）
    industry_first = industry_full.split("-")[0] if "-" in industry_full else industry_full
    
    # 跨名匹配映射（同花顺 → 申万）
    alias = {
        "电子": "电子",
        "机械设备": "机械设备",
        "基础化工": "基础化工",
        "电力设备": "电力设备",
        "医药生物": "医药生物", "医药": "医药生物",
        "食品饮料": "食品饮料", "食品": "食品饮料",
        "农林牧渔": "农林牧渔", "农业": "农林牧渔",
        "房地产": "房地产",
        "传媒": "传媒",
        "计算机": "计算机",
        "通信": "通信",
        "汽车": "汽车",
        "有色金属": "有色金属",
        "钢铁": "钢铁",
        "煤炭": "煤炭",
        "石油石化": "石油石化", "石油": "石油石化",
        "纺织服饰": "纺织服饰", "纺织": "纺织服饰",
        "家用电器": "家用电器",
        "国防军工": "国防军工", "军工": "国防军工",
        "非银金融": "非银金融", "券商": "非银金融",
        "银行": "银行",
        "公用事业": "公用事业",
        "交通运输": "交通运输",
        "商贸零售": "商贸零售",
        "社会服务": "社会服务",
        "轻工制造": "轻工制造",
        "美容护理": "美容护理",
        "建筑材料": "建筑材料",
        "建筑装饰": "建筑装饰",
        "环保": "环保",
    }
    
    sw_name = alias.get(industry_first, industry_first)
    
    for ind in perf_data.get("industries", []):
        if ind["name"] == sw_name:
            verdict = ind.get("verdict", "neutral")
            reason_base = ind.get("verdict_reason", "")
            ranking = f"（{sw_name}：3年{ind['chg_3y']:+.0f}%，申万排名 {ind['rank']}/{len(perf_data['industries'])}）"
            if verdict == "blacklist":
                return "block", f"🔴 行业黑名单 {ranking} {reason_base}"
            elif verdict == "warnlist":
                return "warn", f"🟡 弱势行业 {ranking} {reason_base}"
            elif verdict == "whitelist":
                return "bonus", f"🟢 强势行业 {ranking} {reason_base}"
            else:
                return "pass", f"🔵 中性行业 {ranking}"
    
    # 未匹配到申万一级，默认通过
    return "pass", f"（{industry_first} 未在申万一级列表）"


# ==================== 对外接口：对候选列表做两层过滤 ====================

def apply_filters(candidates: list, verbose: bool = True) -> dict:
    """
    对 opportunity_scanner 产出的候选做：
    1. 市值剪枝
    2. 行业黑名单过滤
    
    candidates 可以是 dataclass Candidate 或 dict
    
    返回：
    {
      "kept": [符合条件的候选（原对象，加上 .filter_verdicts）],
      "dropped": [被剔除的（dict 格式，带 drop_reason）],
      "industry_data": 行业表现数据,
    }
    """
    if verbose:
        print("\n🔍 开始市值 + 行业过滤...")
    
    # 获取行业表现数据（3天缓存）
    perf = compute_industry_performance()
    
    def _get(c, key, default=None):
        """兼容 dataclass / dict 访问"""
        if hasattr(c, key):
            return getattr(c, key, default)
        if isinstance(c, dict):
            return c.get(key, default)
        return default
    
    def _set(c, key, value):
        if hasattr(c, "__dataclass_fields__"):
            # dataclass，尝试赋值（非冻结类）
            try: setattr(c, key, value)
            except: pass
        elif isinstance(c, dict):
            c[key] = value
    
    kept = []
    dropped = []
    
    for c in candidates:
        mv = _get(c, "market_val", 0) or 0
        is_leader = _get(c, "is_leader", False)
        market = _get(c, "market", "")
        code = _get(c, "code", "")
        name = _get(c, "name", "")
        reasons = _get(c, "reasons", []) or []
        sector = _get(c, "sector", "") or ""
        
        # 提取行业
        industry = ""
        for r in reasons:
            if "行业：" in r:
                industry = r.split("行业：")[1].split("·")[0].strip()
                break
        if not industry:
            industry = sector.split("/")[0].replace("【涨停热】", "")
        
        verdicts = []
        should_drop = False
        drop_reason = ""
        
        # 1. 市值过滤（仅 A 股）
        if market == "A" and mv > 0:
            keep_mv, mv_reason = market_cap_verdict(mv, is_leader)
            verdicts.append(mv_reason)
            if not keep_mv:
                should_drop = True
                drop_reason = mv_reason
        
        # 2. 行业过滤
        if not should_drop and industry and market == "A":
            ind_verdict, ind_reason = industry_verdict(industry, perf)
            verdicts.append(ind_reason)
            if ind_verdict == "block":
                should_drop = True
                drop_reason = ind_reason
        
        _set(c, "filter_verdicts", verdicts)
        
        if should_drop:
            _set(c, "drop_reason", drop_reason)
            # dropped 存 dict 方便序列化
            dropped.append({
                "code": code, "name": name, "market": market,
                "market_val": mv, "industry": industry,
                "drop_reason": drop_reason, "verdicts": verdicts,
            })
        else:
            kept.append(c)
    
    if verbose:
        print(f"  保留 {len(kept)} / 剔除 {len(dropped)}")
        for d in dropped:
            print(f"    ❌ {d['code']} {d['name']}: {d['drop_reason']}")
    
    return {
        "kept": kept,
        "dropped": dropped,
        "industry_data": perf,
    }


# ==================== 独立测试 ====================

if __name__ == "__main__":
    print("=== 测试申万行业表现 ===")
    perf = compute_industry_performance()
    print(f"\n基准（沪深300）3年涨幅: {perf['benchmark_3y']:+.1f}%")
    print(f"\n🔴 硬排除行业 ({len(perf['blacklist'])}): {perf['blacklist']}")
    print(f"🟡 降级行业 ({len(perf['warnlist'])}): {perf['warnlist']}")
    print(f"🟢 加分行业 ({len(perf['whitelist'])}): {perf['whitelist']}")
    
    print("\n=== Top 10 行业 ===")
    for i in perf["industries"][:10]:
        print(f"  {i['rank']:>2}. {i['name']:<8s} 3年{i['chg_3y']:+7.1f}%  vs基准 {i['vs_benchmark']:+7.1f}%  {i.get('verdict_reason','')}")
    
    print("\n=== Bottom 10 行业 ===")
    for i in perf["industries"][-10:]:
        print(f"  {i['rank']:>2}. {i['name']:<8s} 3年{i['chg_3y']:+7.1f}%  vs基准 {i['vs_benchmark']:+7.1f}%  {i.get('verdict_reason','')}")
    
    print("\n=== 市值分层测试 ===")
    for mv in [50000, 8000, 3000, 1500, 500, 150, 80, 30]:
        t, d = classify_market_cap(mv)
        k, r = market_cap_verdict(mv, is_leader=False)
        k2, r2 = market_cap_verdict(mv, is_leader=True)
        print(f"  {mv:>6}亿 → {t:<6s} 非龙头: {'✓' if k else '✗'} {r[:40]}")
