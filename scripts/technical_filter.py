#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
技术位置过滤器 (Technical Position Filter)
==========================================
识别两类"低风险进场"形态：
  类型 A：右侧第一推动（刚反转 1-5 天）
  类型 B：左侧右半部（深度筑底 6 个月+首次放量）

同时识别"赛道龙头"：行业市值 Top5 或博主提及 ≥3 次

数据源：富途 OpenD + AKShare 双路兜底
"""
from __future__ import annotations
import time
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import Counter

# ==================== 数据结构 ====================

@dataclass
class TechnicalProfile:
    code: str
    name: str = ""
    # 基础行情
    price: float = 0.0
    ma5: float = 0.0
    ma20: float = 0.0
    ma60: float = 0.0
    # 量能
    avg_vol_5d: float = 0.0
    avg_vol_20d: float = 0.0
    volume_ratio: float = 0.0  # 5d均量 / 20d均量
    # 趋势指标
    chg_20d: float = 0.0       # 20日累计涨幅 %
    chg_60d: float = 0.0       # 60日累计涨幅 %
    from_60d_low: float = 0.0  # 距 60日低点反弹幅度 %
    from_60d_high: float = 0.0 # 距 60日高点回落幅度 %
    rsi14: float = 50.0
    ma5_cross_ma20_days: int = -1  # MA5 上穿 MA20 的天数（-1=未金叉或死叉中）
    # 位置分类
    position: str = ""     # "right_early" / "left_late" / "hot" / "cold" / "neutral"
    reasons: list[str] = field(default_factory=list)
    exclusions: list[str] = field(default_factory=list)


# ==================== K 线拉取（双路兜底）====================

def fetch_kline_futu(code: str, days: int = 80) -> list[dict] | None:
    """富途拉 K 线"""
    try:
        from futu import OpenQuoteContext, KLType, KL_FIELD, RET_OK
        quote_ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
        end = datetime.now().strftime('%Y-%m-%d')
        start = (datetime.now() - timedelta(days=int(days*1.6))).strftime('%Y-%m-%d')  # 日历日多拉点
        
        ret, df, _ = quote_ctx.request_history_kline(
            code, start=start, end=end, ktype=KLType.K_DAY, max_count=200,
        )
        quote_ctx.close()
        
        if ret == RET_OK and df is not None and len(df) > 0:
            # 列名: code/time_key/open/close/high/low/volume/turnover
            df = df.tail(days)
            return [
                {"date": str(r.time_key)[:10], "close": float(r.close),
                 "high": float(r.high), "low": float(r.low), "volume": float(r.volume)}
                for _, r in df.iterrows()
            ]
    except Exception as e:
        return None
    return None

def fetch_kline_akshare(code: str, days: int = 80) -> list[dict] | None:
    """AKShare 拉 K 线，支持 A股/港股/美股"""
    try:
        import akshare as ak
        end_date = datetime.now().strftime('%Y%m%d')
        start_date = (datetime.now() - timedelta(days=int(days*1.6))).strftime('%Y%m%d')
        
        if code.startswith(("SH.", "SZ.", "BJ.")):
            # A 股: SH.600519 -> 600519
            code_num = code.split(".")[1]
            df = ak.stock_zh_a_hist(symbol=code_num, period="daily",
                                     start_date=start_date, end_date=end_date, adjust="qfq")
            if df is None or len(df) == 0: return None
            df = df.tail(days)
            return [
                {"date": str(r["日期"])[:10], "close": float(r["收盘"]),
                 "high": float(r["最高"]), "low": float(r["最低"]), "volume": float(r["成交量"])}
                for _, r in df.iterrows()
            ]
        elif code.startswith("HK."):
            code_num = code.split(".")[1]
            df = ak.stock_hk_hist(symbol=code_num, period="daily",
                                   start_date=start_date, end_date=end_date, adjust="qfq")
            if df is None or len(df) == 0: return None
            df = df.tail(days)
            return [
                {"date": str(r["日期"])[:10], "close": float(r["收盘"]),
                 "high": float(r["最高"]), "low": float(r["最低"]), "volume": float(r["成交量"])}
                for _, r in df.iterrows()
            ]
    except Exception as e:
        return None
    return None

def fetch_kline(code: str, days: int = 80) -> list[dict] | None:
    """双路兜底：先富途再 AKShare"""
    data = fetch_kline_futu(code, days)
    if data and len(data) >= 25:
        return data
    data = fetch_kline_akshare(code, days)
    return data


# ==================== 技术指标计算 ====================

def calc_sma(values: list[float], n: int) -> list[float]:
    """简单移动平均"""
    if len(values) < n: return []
    return [sum(values[i-n+1:i+1])/n for i in range(n-1, len(values))]

def calc_rsi(closes: list[float], period: int = 14) -> float:
    """RSI 14，仅返回最新值"""
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i-1]
        gains.append(max(d, 0)); losses.append(abs(min(d, 0)))
    # 简化版：近 period 均值
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0: return 100.0
    rs = avg_gain / avg_loss
    return 100 - 100/(1+rs)

def analyze_technical(code: str, name: str, kline: list[dict]) -> TechnicalProfile:
    """一只票的完整技术画像"""
    prof = TechnicalProfile(code=code, name=name)
    if not kline or len(kline) < 25:
        prof.position = "no_data"
        prof.exclusions.append("K线数据不足")
        return prof
    
    closes = [k["close"] for k in kline]
    highs = [k["high"] for k in kline]
    lows = [k["low"] for k in kline]
    vols = [k["volume"] for k in kline]
    
    prof.price = closes[-1]
    
    # 均线
    ma5_arr = calc_sma(closes, 5)
    ma20_arr = calc_sma(closes, 20)
    ma60_arr = calc_sma(closes, 60) if len(closes) >= 60 else []
    prof.ma5 = ma5_arr[-1] if ma5_arr else 0
    prof.ma20 = ma20_arr[-1] if ma20_arr else 0
    prof.ma60 = ma60_arr[-1] if ma60_arr else 0
    
    # 量能
    if len(vols) >= 20:
        prof.avg_vol_5d = sum(vols[-5:]) / 5
        prof.avg_vol_20d = sum(vols[-20:]) / 20
        prof.volume_ratio = prof.avg_vol_5d / prof.avg_vol_20d if prof.avg_vol_20d > 0 else 0
    
    # 涨跌幅
    if len(closes) >= 21:
        prof.chg_20d = (closes[-1] / closes[-21] - 1) * 100
    if len(closes) >= 61:
        prof.chg_60d = (closes[-1] / closes[-61] - 1) * 100
    
    # 60日位置
    window = min(60, len(closes))
    low_60 = min(lows[-window:])
    high_60 = max(highs[-window:])
    prof.from_60d_low = (closes[-1] / low_60 - 1) * 100 if low_60 > 0 else 0
    prof.from_60d_high = (closes[-1] / high_60 - 1) * 100 if high_60 > 0 else 0
    
    # RSI
    prof.rsi14 = calc_rsi(closes)
    
    # MA5 上穿 MA20 距今天数（-1 表示未金叉或已死叉）
    if len(ma5_arr) >= 10 and len(ma20_arr) >= 10:
        # 对齐末尾
        n = min(len(ma5_arr), len(ma20_arr))
        aligned5 = ma5_arr[-n:]
        aligned20 = ma20_arr[-n:]
        for i in range(len(aligned5)-1, 0, -1):
            # 金叉：前一天 ma5 <= ma20，当天 ma5 > ma20
            if aligned5[i] > aligned20[i] and aligned5[i-1] <= aligned20[i-1]:
                prof.ma5_cross_ma20_days = len(aligned5) - 1 - i
                break
    
    # ========== 位置分类 ==========
    # 硬排除：过热 / 流动性差 / 乖离率过大
    if prof.chg_20d > 30:
        prof.exclusions.append(f"20日累涨 {prof.chg_20d:.1f}% 已过热")
    if prof.rsi14 > 70:
        prof.exclusions.append(f"RSI={prof.rsi14:.0f} 超买区")
    if prof.ma20 > 0 and (prof.price / prof.ma20 - 1) * 100 > 15:
        prof.exclusions.append(f"股价高于MA20 {(prof.price/prof.ma20-1)*100:.1f}% 乖离率过大")
    
    if prof.exclusions:
        prof.position = "hot"
        return prof
    
    # 类型 A：右侧第一推动
    is_right_early = (
        0 <= prof.ma5_cross_ma20_days <= 7 and   # 7天内金叉
        prof.volume_ratio > 1.3 and              # 放量
        5 <= prof.from_60d_low <= 20 and         # 从低点反弹 5-20%
        prof.chg_20d < 25 and                     # 没过热
        prof.rsi14 < 65                           # 还没超买
    )
    if is_right_early:
        prof.position = "right_early"
        prof.reasons.append(f"✅ MA5 金叉 MA20 后第 {prof.ma5_cross_ma20_days+1} 天（≤7天）")
        prof.reasons.append(f"✅ 5日均量 / 20日均量 = {prof.volume_ratio:.2f}（>1.3 放量确认）")
        prof.reasons.append(f"✅ 从60日低点反弹 {prof.from_60d_low:.1f}%（5-20% 初期位置）")
        prof.reasons.append(f"✅ RSI {prof.rsi14:.0f} / 20日涨幅 {prof.chg_20d:+.1f}%（未过热）")
        return prof
    
    # 类型 A-：临近启动（差一步就右侧早期）——纳入观察清单
    is_near_right = (
        0 <= prof.ma5_cross_ma20_days <= 10 and       # 金叉已发生
        5 <= prof.from_60d_low <= 25 and
        prof.chg_20d < 25 and
        prof.rsi14 < 70 and
        # 有量能启动迹象（量比 > 1.1，仅次于 1.3 阈值）
        prof.volume_ratio > 1.1
    )
    if is_near_right:
        prof.position = "near_right"
        prof.reasons.append(f"⏳ 临近启动：金叉 {prof.ma5_cross_ma20_days+1} 天，量比 {prof.volume_ratio:.2f}（需放大至>1.3）")
        prof.reasons.append(f"📊 从60日低点反弹 {prof.from_60d_low:.1f}%，RSI {prof.rsi14:.0f}")
        prof.reasons.append(f"👁️ **观察清单**：若后续 1-3 日量能放大到 20日均量 1.3 倍即进场")
        return prof
    
    # 类型 B：左侧右半部（深度筑底 6 个月+ 首次放量）
    # 近60日波动幅度小（窄幅震荡）+ 距离60日高点跌 > 20% + 近5日首次异常放量
    high_low_range = ((high_60 - low_60) / low_60 * 100) if low_60 > 0 else 0
    first_breakout = False
    # "首次放量"：最近5天最大单日量 > 过去40日平均量的 2 倍，且是过去30天最大值
    if len(vols) >= 45:
        recent5_peak = max(vols[-5:])
        past40_avg = sum(vols[-45:-5]) / 40
        past30_peak = max(vols[-35:-5])
        if recent5_peak > past40_avg * 2 and recent5_peak > past30_peak:
            first_breakout = True
    
    is_left_late = (
        prof.from_60d_high < -20 and              # 从高点跌超 20%（深度回调）
        first_breakout and                         # 首次放量
        prof.chg_20d < 15 and                     # 还没拉起来
        prof.rsi14 < 60 and                       # 没超买
        prof.volume_ratio > 1.5                   # 5日均量异常
    )
    if is_left_late:
        prof.position = "left_late"
        prof.reasons.append(f"✅ 从60日高点已回调 {prof.from_60d_high:.1f}%（深度筑底）")
        prof.reasons.append(f"✅ 近5日首次异常放量（vs 过去40日均量 2x+）")
        prof.reasons.append(f"✅ 5日均量 / 20日均量 = {prof.volume_ratio:.2f}（量能启动信号）")
        prof.reasons.append(f"✅ 20日涨幅 {prof.chg_20d:+.1f}%（尚未拉升，左侧右半部）")
        return prof
    
    # 其他分类
    if prof.from_60d_high < -15 and prof.chg_20d < 5:
        prof.position = "cold"
        prof.exclusions.append(f"深度回调但无启动信号（60日-{abs(prof.from_60d_high):.0f}%）")
    elif prof.ma5_cross_ma20_days > 30 and prof.chg_20d > 10:
        prof.position = "midtrend"
        prof.exclusions.append(f"趋势已运行 {prof.ma5_cross_ma20_days} 天，非早期")
    else:
        prof.position = "neutral"
        prof.exclusions.append("无明确信号（震荡或弱势）")
    
    return prof


# ==================== 赛道龙头识别 ====================

def check_leader_by_industry(code: str, industry: str, market_val_yi: float) -> tuple[bool, str]:
    """
    按行业市值排名判断龙头
    返回 (is_leader, reason)
    """
    if not industry or market_val_yi <= 0:
        return False, ""
    try:
        import pywencai
        # 查"XX行业 市值排名前5"
        industry_short = industry.split("-")[-1] if "-" in industry else industry
        query = f"{industry_short}行业 市值排名前5"
        df = pywencai.get(query=query, loop=False)
        if df is not None and len(df) > 0:
            codes_in_top5 = []
            for _, r in df.head(5).iterrows():
                c = str(r.get("股票代码", "") or "")
                if "." in c:
                    c = f"{c.split('.')[1]}.{c.split('.')[0]}"
                codes_in_top5.append(c)
            if code in codes_in_top5:
                rank = codes_in_top5.index(code) + 1
                return True, f"行业【{industry_short}】市值 Top{rank}"
    except:
        pass
    return False, ""

def check_leader_by_videos(name: str, youtube_videos: list[dict], min_mentions: int = 3) -> tuple[bool, int, list[dict]]:
    """
    按博主视频提及频次判断
    返回 (is_leader, count, matched_videos)
    """
    matched = []
    for v in youtube_videos:
        text = (v.get("title", "") + v.get("desc", ""))
        if name and name in text:
            matched.append(v)
    return (len(matched) >= min_mentions, len(matched), matched[:3])


# ==================== 对外接口：批量过滤 ====================

def filter_candidates(candidates: list[dict], youtube_videos: list[dict]) -> list[dict]:
    """
    输入：opportunity_scanner 筛出的候选（dict 格式，asdict 过的）
    输出：加上技术过滤和龙头标签后的候选
    
    每个 candidate 被加上字段：
      - tech_profile: {position, reasons, exclusions, key_levels}
      - is_leader: bool
      - leader_reason: str
      - video_mentions: int
    """
    print(f"\n🔬 对 {len(candidates)} 个候选做技术过滤 + 龙头判断...")
    
    filtered = []
    for idx, c in enumerate(candidates, 1):
        code = c.get("code", "")
        name = c.get("name", "")
        industry = ""  # 从 reasons 里可能能提取
        for r in c.get("reasons", []):
            if "行业：" in r:
                industry = r.split("行业：")[1].split("·")[0].strip()
                break
        
        print(f"  [{idx}/{len(candidates)}] {code} {name} ...", end="", flush=True)
        
        # 拉 K 线
        t0 = time.time()
        kline = fetch_kline(code, days=80)
        
        if not kline:
            print(f" ✗ 无K线 ({time.time()-t0:.1f}s)")
            c["tech_profile"] = {"position": "no_data", "reasons": [], "exclusions": ["K线数据拉取失败"]}
            c["is_leader"] = False
            c["video_mentions"] = 0
            filtered.append(c)
            continue
        
        # 技术分析
        prof = analyze_technical(code, name, kline)
        c["tech_profile"] = {
            "position": prof.position,
            "reasons": prof.reasons,
            "exclusions": prof.exclusions,
            "price": prof.price,
            "ma5": prof.ma5, "ma20": prof.ma20, "ma60": prof.ma60,
            "rsi14": prof.rsi14,
            "chg_20d": prof.chg_20d, "chg_60d": prof.chg_60d,
            "from_60d_low": prof.from_60d_low,
            "from_60d_high": prof.from_60d_high,
            "volume_ratio": prof.volume_ratio,
            "ma5_cross_ma20_days": prof.ma5_cross_ma20_days,
        }
        
        # 龙头判断（按视频提及 + 行业市值）
        is_leader_video, mention_count, matched_vids = check_leader_by_videos(name, youtube_videos)
        c["video_mentions"] = mention_count
        c["is_leader"] = False
        c["leader_reason"] = ""
        
        if is_leader_video:
            c["is_leader"] = True
            c["leader_reason"] = f"📺 博主提及 {mention_count} 次"
            # 附加视频证据
            if "evidence_links" not in c:
                c["evidence_links"] = []
            for v in matched_vids:
                c["evidence_links"].insert(0, {
                    "type": "video",
                    "title": v.get("title", ""),
                    "url": v.get("url", ""),
                    "channel": v.get("channel", ""),
                    "date": v.get("date", ""),
                })
        # 行业龙头（仅对 A 股，pywencai 支持）
        elif c.get("market") == "A":
            try:
                mv = c.get("market_val", 0)
                if industry and mv > 0:
                    is_leader_ind, reason = check_leader_by_industry(code, industry, mv)
                    if is_leader_ind:
                        c["is_leader"] = True
                        c["leader_reason"] = f"🏆 {reason}"
            except Exception:
                pass
        
        print(f" {prof.position} " + ("🏆龙头" if c["is_leader"] else "") + f" ({time.time()-t0:.1f}s)")
        filtered.append(c)
    
    # 二次精选：right_early + left_late + near_right
    top_picks = [c for c in filtered if c.get("tech_profile", {}).get("position") in ("right_early", "left_late", "near_right")]
    
    # 排序：龙头 > 右侧早期 > 左侧右半部 > 临近启动 > 视频提及多
    pos_priority = {"right_early": 0, "left_late": 1, "near_right": 2}
    top_picks.sort(key=lambda c: (
        0 if c.get("is_leader") else 1,
        pos_priority.get(c.get("tech_profile", {}).get("position", ""), 99),
        -c.get("video_mentions", 0),
    ))
    
    print(f"\n✅ 精选：{len(top_picks)} 个右侧早期/左侧右半部标的")
    for c in top_picks[:5]:
        pos = c.get("tech_profile", {}).get("position", "")
        leader = "🏆" if c.get("is_leader") else ""
        print(f"  [{pos:<12}] {leader} {c['code']} {c['name']}")
    
    return {"all": filtered, "top_picks": top_picks[:5]}


# ==================== 独立测试 ====================

if __name__ == "__main__":
    # 测试几只不同类型的票
    test_codes = [
        ("SH.600519", "贵州茅台"),
        ("SH.688981", "中芯国际"),
        ("HK.00700", "腾讯控股"),
        ("SZ.300750", "宁德时代"),
        ("SH.688807", "优迅股份"),  # 前面pipeline选出来的
    ]
    for code, name in test_codes:
        print(f"\n{'='*60}\n{code} {name}")
        kline = fetch_kline(code, days=80)
        if not kline:
            print("  ❌ K线拉取失败")
            continue
        print(f"  K线条数: {len(kline)}")
        prof = analyze_technical(code, name, kline)
        print(f"  现价: {prof.price:.2f}  MA5: {prof.ma5:.2f}  MA20: {prof.ma20:.2f}")
        print(f"  20日涨幅: {prof.chg_20d:+.1f}%  60日涨幅: {prof.chg_60d:+.1f}%")
        print(f"  从60日低点: +{prof.from_60d_low:.1f}%  从60日高点: {prof.from_60d_high:.1f}%")
        print(f"  RSI: {prof.rsi14:.0f}  量比(5d/20d): {prof.volume_ratio:.2f}")
        print(f"  MA5金叉MA20距今: {prof.ma5_cross_ma20_days} 天")
        print(f"  → 位置: {prof.position}")
        for r in prof.reasons: print(f"    + {r}")
        for e in prof.exclusions: print(f"    - {e}")
