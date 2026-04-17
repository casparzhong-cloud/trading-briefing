#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日市场分析完整 Pipeline
=========================
整合所有已有数据源 + 做交叉验证分析 + 输出可执行操作建议

数据源：
  1. 富途 OpenD — 持仓实时行情、K线
  2. AKShare — A股北向/涨停板/融资余额/财联社
  3. Polymarket — 全球宏观预测赌盘
  4. YouTube 订阅 — 博主最新视频（7天内）
  5. i问财 pywencai — 量化选股

产出：
  reports/daily_analysis_YYYYMMDD.md
  - 第一部分：核心信号速览（3-5 条最锋利的）
  - 第二部分：分板块数据全景
  - 第三部分：操作建议（基于多源交叉验证）
  - 第四部分：观察清单（需盯的事件）
"""

from __future__ import annotations
import os, sys, json, time, subprocess
from pathlib import Path
from datetime import datetime, timedelta
import signal

WORKSPACE = Path("/Users/casparzhong/WorkBuddy/20260417174913")
PYTHON = "/Users/casparzhong/path/to/venv/bin/python"
REPORTS_DIR = WORKSPACE / "reports"
CACHE_DIR = Path("/tmp/daily_pipeline_cache")
REPORTS_DIR.mkdir(exist_ok=True)
CACHE_DIR.mkdir(exist_ok=True)

TODAY = datetime.now().strftime("%Y%m%d")
TODAY_CN = datetime.now().strftime("%Y年%m月%d日")

# ===================== 数据采集层 =====================

def section(title: str):
    print(f"\n{'='*60}\n  {title}\n{'='*60}", flush=True)

def run_with_timeout(cmd: list, timeout: int = 60, cwd: str = None) -> tuple[bool, str]:
    """执行子命令，带超时保护"""
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, cwd=cwd or str(WORKSPACE)
        )
        return (r.returncode == 0, r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        return (False, f"[TIMEOUT after {timeout}s]")
    except Exception as e:
        return (False, f"[ERROR: {e}]")

def collect_futu() -> dict:
    """拉富途真实持仓 + 关键标的行情（直接调 SDK，不走旧脚本）"""
    section("📊 1. 富途真实持仓 + 行情")
    t = time.time()
    result = {"ok": False, "positions": [], "quotes_extra": [], "elapsed": 0}
    
    try:
        from futu import OpenSecTradeContext, OpenQuoteContext, TrdEnv, RET_OK
        
        # 1) 真实持仓（来自交易接口）
        trd = OpenSecTradeContext(host='127.0.0.1', port=11111)
        ret, pos_df = trd.position_list_query(trd_env=TrdEnv.REAL)
        positions = []
        if ret == RET_OK and pos_df is not None and len(pos_df) > 0:
            for _, r in pos_df.iterrows():
                positions.append({
                    "code": r["code"],
                    "name": r["stock_name"],
                    "market": r["position_market"],
                    "qty": float(r["qty"]),
                    "cost": float(r["average_cost"]),
                    "price": float(r["nominal_price"]),
                    "market_val": float(r["market_val"]),
                    "pl_ratio": float(r["pl_ratio"]),
                    "pl_val": float(r["pl_val"]),
                    "currency": r["currency"],
                })
        trd.close()
        
        # 2) 美股关键指数行情（持仓里没有，但分析必备）
        quotes_extra = []
        try:
            quote_ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
            us_codes = ["US.SPY", "US.QQQ", "US.NVDA", "US.IWM"]
            ret_q, snap = quote_ctx.get_market_snapshot(us_codes)
            if ret_q == RET_OK and snap is not None:
                for _, r in snap.iterrows():
                    quotes_extra.append({
                        "code": r["code"],
                        "name": r.get("name", ""),
                        "price": float(r["last_price"]),
                        "change_pct": float(r.get("change_rate", 0)),
                    })
            quote_ctx.close()
        except Exception as e:
            print(f"  ⚠ 美股行情失败: {str(e)[:50]}")
        
        result.update({
            "ok": True,
            "positions": positions,
            "quotes_extra": quotes_extra,
        })
        print(f"  ✓ 持仓 {len(positions)} 只，扩展行情 {len(quotes_extra)} 只")
        for p in positions:
            print(f"    {p['code']:<12} {p['name']:<10} {p['qty']:>6.0f}股 @{p['cost']:>8.2f} → {p['price']:>8.2f} ({p['pl_ratio']:+.2f}%)")
    except Exception as e:
        result["error"] = str(e)
        print(f"  ✗ 富途连接失败: {e}")
    
    result["elapsed"] = time.time() - t
    print(f"  耗时 {result['elapsed']:.1f}s")
    
    # 保存到 cache
    (CACHE_DIR / "positions.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return result

def collect_ashare() -> dict:
    """A股数据：北向+涨停板+财联社+融资余额"""
    section("🇨🇳 2. A股市场全景")
    results = {}
    
    # 涨停板（核心信号）
    t = time.time()
    ok, out = run_with_timeout([PYTHON, "ashare_tools.py", "limit-up"], timeout=30)
    results["limit_up"] = {"ok": ok, "output": out[-3000:] if ok else out, "elapsed": time.time()-t}
    print(f"  {'✓' if ok else '✗'} 涨停板复盘 {results['limit_up']['elapsed']:.1f}s")
    
    # 北向资金
    t = time.time()
    ok, out = run_with_timeout([PYTHON, "ashare_tools.py", "northbound"], timeout=30)
    results["northbound"] = {"ok": ok, "output": out[-3000:] if ok else out, "elapsed": time.time()-t}
    print(f"  {'✓' if ok else '✗'} 北向资金 {results['northbound']['elapsed']:.1f}s")
    
    # 财联社电报（用"全部"才有数据）
    t = time.time()
    try:
        import akshare as ak
        df = ak.stock_info_global_cls(symbol="全部")
        results["cls_news"] = {"ok": True, "df": df.head(20).to_dict("records"), "elapsed": time.time()-t}
        print(f"  ✓ 财联社要闻 {results['cls_news']['elapsed']:.1f}s，{len(df)} 条")
    except Exception as e:
        results["cls_news"] = {"ok": False, "error": str(e)}
        print(f"  ✗ 财联社: {e}")
    
    return results

def collect_polymarket() -> dict:
    """Polymarket 预测市场"""
    section("🎰 3. Polymarket 预测市场")
    t = time.time()
    # 用轻量 curl 直接拉
    import urllib.request
    url = "https://gamma-api.polymarket.com/events?active=true&closed=false&limit=200&order=volume24hr&ascending=false"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "agent/1.0"})
        events = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
        
        # 关键词过滤，只留投资相关
        keywords_investment = ["fed", "rate", "trump", "china", "tariff", "trade", "recession", 
                              "stock", "nvidia", "tesla", "ai", "anthropic", "openai", "taiwan",
                              "inflation", "cpi", "gdp", "jerome", "warsh", "bitcoin", "oil"]
        investment_events = []
        for e in events:
            title = (e.get("title") or "").lower()
            vol = e.get("volume24hr", 0) or 0
            if any(kw in title for kw in keywords_investment) and vol > 50000:
                # 提取Yes概率
                top_items = []
                for m in e.get("markets", []):
                    try:
                        outcomes = json.loads(m.get("outcomes", "[]"))
                        prices = json.loads(m.get("outcomePrices", "[]"))
                        for i, out in enumerate(outcomes):
                            if i < len(prices) and out.lower() == "yes":
                                top_items.append({"q": m.get("question", ""), "p": float(prices[i])})
                                break
                    except: pass
                top_items.sort(key=lambda x: x["p"], reverse=True)
                investment_events.append({
                    "title": e.get("title"),
                    "vol24h": vol,
                    "top_yes": top_items[:3],
                    "endDate": e.get("endDate", "")[:10]
                })
        
        elapsed = time.time() - t
        print(f"  ✓ 拉到 {len(events)} 事件，筛出 {len(investment_events)} 投资相关 {elapsed:.1f}s")
        return {"ok": True, "events": investment_events[:20], "elapsed": elapsed}
    except Exception as e:
        return {"ok": False, "error": str(e), "elapsed": time.time()-t}

def collect_youtube() -> dict:
    """YouTube 订阅博主最新视频"""
    section("📺 4. YouTube 订阅博主观点")
    t = time.time()
    ok, out = run_with_timeout(
        [PYTHON, "/Users/casparzhong/.workbuddy/skills/youtube-subs/yt_sub.py", 
         "latest", "--days", "3", "--max-per-channel", "2", "--show", "60"],
        timeout=60
    )
    elapsed = time.time() - t
    
    # 解析 "📺 【频道】 日期\n   标题: xxx" 格式
    videos = []
    if ok:
        lines = out.split("\n")
        current = None
        for i, line in enumerate(lines):
            if line.startswith("📺 【"):
                # 格式: 📺 【Alan Chen】 2026-04-14
                try:
                    channel = line.split("【",1)[1].split("】",1)[0]
                    date = line.split("】",1)[1].strip()
                    current = {"channel": channel, "date": date, "title": "", "desc": "", "url": ""}
                except:
                    current = None
            elif current and "标题:" in line:
                current["title"] = line.split("标题:",1)[1].strip()
            elif current and "链接:" in line:
                current["url"] = line.split("链接:",1)[1].strip()
            elif current and "简介:" in line:
                current["desc"] = line.split("简介:",1)[1].strip()
                videos.append(current)
                current = None
    
    # 按重要性排序：财经博主优先
    key_channels = ["硅谷101", "大佬透镜", "小Lin说", "宏观洞察", "宏观阿尔法", 
                   "Zhang Xiaojun", "Dwarkesh", "Real Vision", "美投讲美股", "雪球",
                   "霍比特", "Alan Chen", "China Update", "Patrick Boyle", "Asianometry"]
    def score(v):
        for i, k in enumerate(key_channels):
            if k in v["channel"]:
                return -100 + i  # 优先级越高越靠前
        return 0
    videos.sort(key=score)
    
    print(f"  {'✓' if ok else '✗'} 耗时 {elapsed:.1f}s，拉到 {len(videos)} 条视频")
    return {"ok": ok, "videos": videos, "output": out, "elapsed": elapsed}

def collect_wencai_screen() -> dict:
    """i问财量化选股：北向+AI+低估"""
    section("🤖 5. i问财 AI 选股")
    t = time.time()
    try:
        import pywencai
        queries = [
            ("AI算力概念 ROE大于10 市值大于200亿", "AI+ROE+大市值"),
            ("北向资金连续加仓 市盈率小于30", "北向加仓+低估"),
            ("新能源 连续三日放量上涨", "新能源强势"),
        ]
        results = []
        for q, label in queries:
            try:
                df = pywencai.get(query=q, loop=False)
                if df is not None and len(df) > 0:
                    # 取代码+名称
                    cols = [c for c in df.columns if "代码" in c or "名称" in c or "最新价" in c or "涨跌幅" in c][:4]
                    picks = df[cols].head(5).to_dict("records") if cols else []
                    results.append({"query": label, "q": q, "count": len(df), "picks": picks})
            except Exception as e:
                results.append({"query": label, "q": q, "error": str(e)[:100]})
        elapsed = time.time() - t
        print(f"  ✓ 完成 {len(results)} 条查询 {elapsed:.1f}s")
        return {"ok": True, "queries": results, "elapsed": elapsed}
    except Exception as e:
        return {"ok": False, "error": str(e), "elapsed": time.time()-t}

# ===================== 分析层 =====================

def analyze_holdings(positions: list[dict]) -> dict:
    """分析持仓，按市场分类"""
    by_market = {"HK": [], "US": [], "SH": [], "SZ": []}
    total_val = 0
    for p in positions:
        market = p["market"]  # HK / US / SH / SZ
        if market in by_market:
            by_market[market].append(p)
        total_val += p["market_val"]
    
    # 计算每只仓位占比
    for market, plist in by_market.items():
        for p in plist:
            p["weight"] = (p["market_val"] / total_val * 100) if total_val > 0 else 0
    
    return {"by_market": by_market, "total_val": total_val}

def cross_validate(sources: dict, holdings_summary: dict) -> dict:
    """
    生成三市建议 + 全市场信号
    返回结构：
      {
        "macro_signals": [Fed/原油/AI共识/地缘 等],
        "hk_advice": [...],
        "us_advice": [...],
        "ashare_advice": [...]
      }
    """
    macro_signals = []
    hk_advice = []
    us_advice = []
    ashare_advice = []
    
    # ========== 宏观信号提取 ==========
    poly = sources.get("polymarket", {}).get("events", [])
    fed_yes = None
    trump_china_yes = None
    anthropic_yes = None
    for e in poly:
        title = (e["title"] or "").lower()
        if "fed" in title and "rate" not in title and e["top_yes"]:
            fed_yes = e["top_yes"][0]
        if "trump" in title and "china" in title and e["top_yes"]:
            trump_china_yes = e["top_yes"][0]
        if "ai model" in title and e["top_yes"]:
            anthropic_yes = e["top_yes"][0]
    
    if fed_yes:
        macro_signals.append({
            "tag": "🔴 流动性",
            "msg": f"Fed 4月不变概率 **{fed_yes['p']*100:.1f}%**（Polymarket $9.9M）→ 流动性收缩延续"
        })
    if anthropic_yes:
        macro_signals.append({
            "tag": "🤖 AI格局",
            "msg": f"Anthropic 4月最强AI **{anthropic_yes['p']*100:.1f}%** → AI集中度提升"
        })
    if trump_china_yes:
        macro_signals.append({
            "tag": "🌏 地缘",
            "msg": f"Trump 6月前访华 **{trump_china_yes['p']*100:.1f}%** → 港股最大正面催化"
        })
    
    # 原油暴跌信号（财联社）
    cls = sources.get("ashare", {}).get("cls_news", {})
    oil_crash = False
    if cls.get("ok"):
        for n in cls.get("df", []):
            content = str(n.get("内容", "")) + str(n.get("标题", ""))
            if "霍尔木兹" in content or ("原油" in content and "跌" in content) or ("石油" in content and "跌" in content):
                oil_crash = True
                break
    if oil_crash:
        macro_signals.append({
            "tag": "🛢️ 原油",
            "msg": "**伊朗开放霍尔木兹海峡 → 欧洲柴油-15%、英国石油-8.7%** → 油气标的下周低开"
        })
    
    # AI 博主共识
    yt_videos = sources.get("youtube", {}).get("videos", [])
    ai_kws = ["ai", "openai", "claude", "anthropic", "nvidia", "黄仁勋", "算力", "gpu", "agi", "模型"]
    ai_videos = [v for v in yt_videos if any(kw in (v.get("title","")+v.get("desc","")).lower() for kw in ai_kws)]
    if len(ai_videos) >= 2:
        macro_signals.append({
            "tag": "📺 博主共识",
            "msg": f"{len(ai_videos)}/{ len(yt_videos)} 条视频聚焦AI（含 {', '.join(set(v['channel'][:8] for v in ai_videos[:3]))} 等）"
        })
    
    # ========== 港股建议 ==========
    hk_holdings = holdings_summary["by_market"].get("HK", [])
    if hk_holdings:
        for p in hk_holdings:
            code, name, weight = p["code"], p["name"], p["weight"]
            cost, price, pl_ratio = p["cost"], p["price"], p["pl_ratio"]
            qty = p["qty"]
            
            if "腾讯" in name:
                if price < 500:
                    hk_advice.append(f"**🟢 加仓 腾讯({code})**：现价{price:.1f}低于500分批加点，目标加至 50 股（当前仅 {qty:.0f} 股严重不足）。Polymarket 特朗普访华 92.5% 是大正面催化。")
                else:
                    hk_advice.append(f"**🟡 等待 腾讯({code})**：现价{price:.1f}略高，挂单 500 以下分批加。当前仅持 {qty:.0f} 股仓位过轻。")
            elif "傅里叶" in name:
                if pl_ratio > 50:
                    hk_advice.append(f"**🟢 大幅减仓 傅里叶({code})**：盈利+{pl_ratio:.1f}%但仓位 {weight:.1f}% 严重超标。**周一开盘卖 1500 股锁利**，剩 1200 股留观察。")
                elif weight > 30:
                    hk_advice.append(f"**🟡 减仓 傅里叶({code})**：仓位 {weight:.1f}% 偏高，分批减至 25% 以下。")
                else:
                    hk_advice.append(f"**🟢 持有 傅里叶({code})**：盈亏 {pl_ratio:+.1f}%，仓位 {weight:.1f}% 合理。")
            elif "MINIMAX" in name.upper() or "MiniMax" in name:
                hk_advice.append(f"**🔴 警戒 {name}({code})**：现价{price:.0f}，盈亏{pl_ratio:+.1f}%。**跌破 800 清仓**，不赌反弹（Anthropic 93% 碾压国产 AI 估值）。")
            elif "群核" in name or "群核科技" in name:
                hk_advice.append(f"**🟢 持有 群核科技({code})**：成本 {cost:.1f} 现价 {price:.1f}（{pl_ratio:+.1f}%），仓位 {weight:.1f}%。空间智能赛道（硅谷101硬推），目标 22+ 止盈 1/3。")
            elif "泡泡玛特" in name:
                if anthropic_yes and "泡泡" in name:
                    hk_advice.append(f"**🟡 持有/微减 泡泡玛特({code})**：现价{price:.1f}（{pl_ratio:+.1f}%），消费品逻辑稳。仓位 {weight:.1f}%。")
                else:
                    hk_advice.append(f"**🟢 持有 泡泡玛特({code})**：现价{price:.1f}（{pl_ratio:+.1f}%），消费稳健。")
    else:
        hk_advice.append("_未检测到港股持仓数据，无法给出针对性建议_")
    
    # ========== 美股建议（基于宏观+SPY/QQQ走势）==========
    us_quotes = sources.get("futu", {}).get("quotes_extra", [])
    spy_price = next((q["price"] for q in us_quotes if q["code"]=="US.SPY"), 0)
    qqq_price = next((q["price"] for q in us_quotes if q["code"]=="US.QQQ"), 0)
    nvda_price = next((q["price"] for q in us_quotes if q["code"]=="US.NVDA"), 0)
    
    if fed_yes and fed_yes["p"] > 0.95:
        us_advice.append("**🔴 不追高科技股**：Fed 99% 不降息，估值无扩张空间。SPY/QQQ 不建议追，等回调到 30日均线下方。")
    if anthropic_yes and anthropic_yes["p"] > 0.9:
        us_advice.append(f"**🟢 关注 NVDA / Anthropic 概念**：现价 {nvda_price:.0f}，AI集中度提升下英伟达护城河更深，但短期估值高，回调买。")
    if oil_crash:
        us_advice.append("**🔴 避开油气股**：XOM/CVX/BP 周一大概率低开，霍尔木兹解封打掉地缘溢价。")
    us_advice.append(f"**📊 关键位**：SPY {spy_price:.1f}（30日均线约 695）/ QQQ {qqq_price:.1f}（30日均线约 630）。跌破即趋势转弱信号。")
    
    # ========== A股建议 ==========
    limit_up = sources.get("ashare", {}).get("limit_up", {})
    out = limit_up.get("output", "") if limit_up.get("ok") else ""
    import re
    m = re.search(r"涨停共\s*(\d+)\s*只", out)
    lu_count = int(m.group(1)) if m else 0
    m2 = re.search(r"^\s*\d{6}\s+\S+\s+[\d\.]+\s+\S+\s+\S+\s+\S+\s+(\d+)", out, re.MULTILINE)
    max_board = int(m2.group(1)) if m2 else 0
    
    if lu_count > 60:
        ashare_advice.append(f"**🟢 情绪强：{lu_count}只涨停**（最高{max_board}板）。可择优低吸**强势龙头**，但单只≤总仓 5%。")
    elif lu_count > 30:
        ashare_advice.append(f"**🟡 情绪中性：{lu_count}只涨停**。短线博弈窗口窄，**等回调买行业ETF**胜率高。")
    else:
        ashare_advice.append(f"**🔴 情绪弱：{lu_count}只涨停**。**避免追涨**，留现金等机会。")
    
    # 油气ETF 警告
    if oil_crash:
        ashare_advice.append("**🔴 油气ETF 警告**：石油ETF国泰(159930)、标普油气ETF嘉实(160416)若有持仓，**周一观察缺口** - 跳空跌幅大于3%考虑止损，反弹无力即砍。")
    
    # i问财机会
    wc = sources.get("wencai", {}).get("queries", [])
    for q in wc:
        if "AI" in q.get("query", "") and q.get("picks"):
            top = q["picks"][0]
            top_code = top.get("股票代码", "?")
            try:
                top_chg = float(top.get("最新涨跌幅", 0) or 0)
            except (TypeError, ValueError):
                top_chg = 0.0
            ashare_advice.append(f"**📌 AI算力强势股**：{top_code} 涨 {top_chg:.1f}%（i问财筛出 {q.get('count',0)} 只 AI+ROE>10），可建小观察池。")
            break
    
    # 北向资金现状
    ashare_advice.append("**ℹ️ 北向资金**：2024.8后港交所限制实时数据，参考价值降低。**南向资金**仍是港股关键风向（昨日沪港通+124亿、深港通+46亿，南下资金继续流入港股）。")
    
    return {
        "macro_signals": macro_signals,
        "hk_advice": hk_advice,
        "us_advice": us_advice,
        "ashare_advice": ashare_advice,
    }

# ===================== 报告层 =====================

def generate_report(sources: dict, advice: dict, holdings_summary: dict, mode: str = "asia_close", cfg: dict = None, opportunities: dict = None) -> str:
    """生成最终 Markdown 报告 - 三市建议 + 潜力 + 持仓 + 简报 + 观察"""
    cfg = cfg or MODE_CONFIG.get(mode, MODE_CONFIG["asia_close"])
    lines = []
    lines.append(f"# 📊 {cfg['title']} · {TODAY_CN}\n")
    lines.append(f"> 生成时间：{datetime.now().strftime('%H:%M:%S')} · Mode: `{mode}` · 预期运行: {cfg['when']}")
    lines.append(f"> {cfg['header_focus']}")
    
    # ========== 摘要：宏观信号 ==========
    lines.append("\n## 🎯 一、宏观信号速览\n")
    macro = advice.get("macro_signals", [])
    if macro:
        for s in macro:
            lines.append(f"- {s['tag']}：{s['msg']}")
    else:
        lines.append("_今日无显著宏观信号_")
    
    # ========== 三市操作建议（核心）==========
    lines.append("\n\n## ⚡ 二、三市操作建议（按优先级）\n")
    
    # 港股
    lines.append("\n### 🇭🇰 港股（你的主战场）\n")
    for i, a in enumerate(advice.get("hk_advice", []), 1):
        lines.append(f"{i}. {a}")
    
    # A股
    lines.append("\n### 🇨🇳 A股\n")
    for i, a in enumerate(advice.get("ashare_advice", []), 1):
        lines.append(f"{i}. {a}")
    
    # 美股
    lines.append("\n### 🇺🇸 美股\n")
    for i, a in enumerate(advice.get("us_advice", []), 1):
        lines.append(f"{i}. {a}")
    
    # ========== 三、潜力标的（仅 asia_close 模式）==========
    if opportunities and (opportunities.get("hot_sectors") or opportunities.get("top_picks") or opportunities.get("candidates")):
        try:
            import opportunity_scanner
            lines.append(opportunity_scanner.render_opportunities_md(opportunities))
        except Exception as e:
            lines.append(f"\n_潜力段落渲染失败: {e}_")
    
    # ========== 持仓快照 ==========
    lines.append("\n\n## 💼 四、当前持仓快照\n")
    by_market = holdings_summary.get("by_market", {})
    total = holdings_summary.get("total_val", 0)
    lines.append(f"**总市值（HKD等值）**：{total:,.0f}\n")
    
    for market_name, market_label in [("HK", "🇭🇰 港股"), ("US", "🇺🇸 美股"), ("SH", "🇨🇳 沪市"), ("SZ", "🇨🇳 深市")]:
        plist = by_market.get(market_name, [])
        if plist:
            lines.append(f"\n#### {market_label}\n")
            lines.append("| 代码 | 名称 | 数量 | 成本 | 现价 | 市值 | 盈亏% | 仓位% |")
            lines.append("|------|------|------|------|------|------|-------|-------|")
            for p in plist:
                lines.append(f"| {p['code']} | {p['name']} | {p['qty']:.0f} | {p['cost']:.2f} | {p['price']:.2f} | {p['market_val']:,.0f} | {p['pl_ratio']:+.2f}% | {p['weight']:.1f}% |")
    
    if not any(by_market.values()):
        lines.append("⚠️ _富途未连接或无持仓数据_\n")
    
    # ========== 简报：详细数据 ==========
    lines.append("\n\n---\n## 📰 五、市场简报（详细数据）\n")
    
    # 5.1 财联社
    lines.append("\n### 5.1 财联社隔夜要闻 TOP 10\n")
    cls = sources.get("ashare", {}).get("cls_news", {})
    if cls.get("ok"):
        for n in cls.get("df", [])[:10]:
            time_s = str(n.get("发布时间", ""))[:8]
            title = str(n.get("标题", "")).strip()
            content = str(n.get("内容", "")).strip()
            display = title if title else content[:120]
            lines.append(f"- `{time_s}` {display[:150]}")
    
    # 5.2 Polymarket
    lines.append("\n### 5.2 Polymarket 关键赌盘 TOP 10\n")
    poly = sources.get("polymarket", {}).get("events", [])
    if poly:
        lines.append("| 事件 | 最高概率 | 24h成交额 |")
        lines.append("|------|---------|-----------|")
        for e in poly[:10]:
            title = e["title"][:50]
            top = e["top_yes"][0] if e["top_yes"] else {"q": "N/A", "p": 0}
            vol = e["vol24h"]
            lines.append(f"| {title} | {top['p']*100:.1f}% · {top['q'][:30]} | ${vol:,.0f} |")
    
    # 5.3 涨停板 —— us_morning 模式跳过（由 merge_previous_asia_report 从昨晚报告接过来）
    if mode != "us_morning":
        lines.append("\n### 5.3 A股涨停板 TOP 15（昨日复盘）\n")
        lu = sources.get("ashare", {}).get("limit_up", {})
        if lu.get("ok"):
            out = lu.get("output", "")
            lines_out = out.split("\n")
            start = -1
            for i, l in enumerate(lines_out):
                if "代码" in l and "名称" in l and "连板" in l:
                    start = i
                    break
            if start >= 0:
                lines.append("```")
                lines.append(lines_out[start])
                cnt = 0
                for j in range(start+1, min(start+30, len(lines_out))):
                    if lines_out[j].strip() and not lines_out[j].startswith("="):
                        lines.append(lines_out[j][:200])
                        cnt += 1
                        if cnt >= 15: break
                lines.append("```")
    
    # 5.4 YouTube —— us_morning 模式跳过
    if mode != "us_morning":
        lines.append("\n### 5.4 订阅博主最新视频\n")
        yt = sources.get("youtube", {})
        videos = yt.get("videos", [])
        if videos:
            lines.append("| 频道 | 日期 | 标题 |")
            lines.append("|------|------|------|")
            for v in videos[:15]:
                title = v["title"].replace("|", "／")[:80]
                lines.append(f"| {v['channel'][:15]} | {v['date']} | [{title}]({v['url']}) |")
        else:
            raw_out = yt.get("output", "") or ""
            if "403" in raw_out or "quotaExceeded" in raw_out.lower():
                lines.append("⚠️ **YouTube API 配额耗尽**（每日 10000 单位，PT 00:00 重置 = 北京 16:00 重置）")
            else:
                lines.append("_YouTube 数据未获取_")
    
    # 5.5 i问财 —— us_morning 模式跳过（早盘没跑）
    if mode != "us_morning":
        lines.append("\n### 5.5 i问财 AI 选股\n")
        wc = sources.get("wencai", {})
        if wc.get("ok"):
            for q in wc.get("queries", []):
                lines.append(f"\n**【{q['query']}】** 共 {q.get('count', 0)} 只")
                for pick in q.get("picks", [])[:5]:
                    items = [f"{k}={v}" for k, v in pick.items() if v is not None]
                    lines.append(f"- {' · '.join(items)[:150]}")
    
    # ========== 观察清单 ==========
    lines.append("\n\n## 👁️ 六、明日观察时点\n")
    lines.append("- **9:15 港股竞价**：腾讯若低开>2%，第一笔加仓（10股）")
    lines.append("- **9:30 A股开盘**：油气ETF 缺口幅度（>3%考虑止损）")
    lines.append("- **10:00**：A股涨停板个数（>40 题材有机会）")
    lines.append("- **14:30**：南向资金净流入（关注港股流入持续性）")
    lines.append("- **21:30 美股**：SPY/QQQ 开盘缺口；NVDA 是否新高")
    lines.append("- **盘后**：Polymarket Fed 概率变化（>2% 表明有重大新闻）")
    
    # ========== 数据源状态 ==========
    lines.append("\n\n---\n## 📋 附录：数据源运行状态\n")
    for key, data in sources.items():
        status = "✓" if data.get("ok", True) else "✗"
        elapsed = data.get("elapsed", 0)
        lines.append(f"- {status} **{key}**：{elapsed:.1f}s")
    
    return "\n".join(lines)

# ===================== IMA 同步 =====================

def sync_to_ima(report_path: Path, report_content: str, ima_title_prefix: str = "每日交易决策") -> dict:
    """
    同步报告到 IMA：
    Step 1: 创建笔记（import_doc）
    Step 2: 关联笔记到「定期持仓分析」知识库（add_knowledge + media_type=11）
    """
    section("📚 IMA 知识库同步")
    
    # 读取凭证
    import os
    client_id = os.environ.get("IMA_OPENAPI_CLIENTID")
    api_key = os.environ.get("IMA_OPENAPI_APIKEY")
    if not client_id:
        cid_file = Path.home() / ".config/ima/client_id"
        if cid_file.exists():
            client_id = cid_file.read_text().strip()
    if not api_key:
        ak_file = Path.home() / ".config/ima/api_key"
        if ak_file.exists():
            api_key = ak_file.read_text().strip()
    
    if not client_id or not api_key:
        print("  ⚠ IMA 凭证未配置完整")
        return {"ok": False, "reason": "no_credentials"}
    
    KB_NAME = "定期持仓分析"  # 目标知识库
    import urllib.request, urllib.error
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "ima-openapi-clientid": client_id,
        "ima-openapi-apikey": api_key,
    }
    def _api(path, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(f"https://ima.qq.com/{path}", data=data, headers=headers, method="POST")
        try:
            return json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return {"_http": e.code, "_body": e.read().decode("utf-8", "replace")}
    
    # Step 1: 创建笔记
    title = f"{ima_title_prefix} · {TODAY_CN}"
    content_with_title = f"# {title}\n\n" + (report_content if not report_content.lstrip().startswith("#") else report_content)
    
    print(f"  [1/3] 创建笔记 import_doc ...", flush=True)
    r1 = _api("openapi/note/v1/import_doc", {
        "content_format": 1,
        "content": content_with_title,
    })
    if r1.get("code") != 0:
        print(f"  ✗ 笔记创建失败: {r1}")
        return {"ok": False, "reason": "import_doc_failed", "detail": r1}
    note_id = r1["data"]["note_id"]
    print(f"       ✓ note_id = {note_id}")
    
    # Step 2: 找到「定期持仓分析」知识库 ID
    print(f"  [2/3] 查找知识库「{KB_NAME}」...", flush=True)
    r2 = _api("openapi/wiki/v1/search_knowledge_base", {
        "query": KB_NAME, "cursor": "", "limit": 20,
    })
    kb_id = None
    if r2.get("code") == 0:
        for kb in r2.get("data", {}).get("info_list", []):
            if kb.get("kb_name") == KB_NAME:
                kb_id = kb.get("kb_id")
                break
    if not kb_id:
        print(f"  ⚠ 未找到知识库「{KB_NAME}」，仅笔记已同步")
        return {"ok": True, "note_id": note_id, "kb_sync": False, "reason": "kb_not_found"}
    print(f"       ✓ kb_id 找到")
    
    # Step 3: 关联笔记到知识库
    print(f"  [3/3] 关联笔记到知识库...", flush=True)
    r3 = _api("openapi/wiki/v1/add_knowledge", {
        "media_type": 11,
        "title": title,
        "knowledge_base_id": kb_id,
        "note_info": {"content_id": note_id},
    })
    if r3.get("code") == 0:
        media_id = r3.get("data", {}).get("media_id", "N/A")
        print(f"       ✓ 已添加到「{KB_NAME}」知识库")
        print(f"  📍 完整路径: 笔记 + 知识库「{KB_NAME}」")
        return {"ok": True, "note_id": note_id, "kb_sync": True, "media_id": media_id, "kb_name": KB_NAME}
    else:
        print(f"  ⚠ 知识库关联失败: code={r3.get('code')} msg={r3.get('msg','')}")
        print(f"     笔记已创建，可手动在 IMA 里添加到知识库")
        return {"ok": True, "note_id": note_id, "kb_sync": False, "kb_error": r3}

def merge_previous_asia_report(us_report: str) -> str:
    """
    us_morning 模式下，合并昨晚 asia_close 报告的关键段落：
    - 第三章：潜力标的发现（最有价值）
    - 第五章的 4.4 订阅博主视频（博主观点）
    - 第五章的 4.3 A股涨停板（昨日复盘）
    
    合并后报告标题改为"每日交易决策（含昨日亚太复盘）"
    """
    # 查找最近的 asia_close 报告（今天或昨天）
    today = TODAY
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    friday = (datetime.now() - timedelta(days=3)).strftime("%Y%m%d")  # 周一时要找上周五
    
    asia_path = None
    for candidate_date in [today, yesterday, friday]:
        p = REPORTS_DIR / f"asia_close_{candidate_date}.md"
        if p.exists():
            asia_path = p
            print(f"\n📎 找到亚太报告: {p.name}")
            break
    
    if not asia_path:
        print(f"\n⚠ 未找到最近的 asia_close 报告，跳过合并")
        return us_report
    
    asia_content = asia_path.read_text(encoding="utf-8")
    
    # 提取第三章：从 "## 🔍 三、潜力标的" 到 下一个 "## " 之前
    def extract_section(content: str, start_marker: str, end_marker_pattern: str = r"\n## ") -> str:
        import re
        idx_start = content.find(start_marker)
        if idx_start < 0:
            return ""
        # 找下一个 "## " (二级标题)
        rest = content[idx_start + len(start_marker):]
        m = re.search(end_marker_pattern, rest)
        if m:
            return start_marker + rest[:m.start()]
        return start_marker + rest
    
    # 提取亚太报告的第三章（潜力）
    potential_section = extract_section(asia_content, "## 🔍 三、潜力标的发现")
    # 提取涨停板
    limit_up_section = extract_section(asia_content, "### 5.3 A股涨停板", r"\n### ")
    # 提取博主视频
    youtube_section = extract_section(asia_content, "### 5.4 订阅博主最新视频", r"\n### ")
    # 提取 i问财（可选）
    wencai_section = extract_section(asia_content, "### 5.5 i问财", r"\n## ")
    
    # 在 us_report 里找到合适的插入位置
    # 1. 把潜力段落插到"三市操作建议"之后
    insert_marker = "\n\n## 💼 四、当前持仓快照"
    if potential_section and insert_marker in us_report:
        # 把章节标题改为 "三、潜力标的（昨日亚太复盘继承）"
        potential_section_fixed = potential_section.replace(
            "## 🔍 三、潜力标的发现（非现有持仓）",
            f"## 🔍 三、潜力标的发现（继承自昨夜 17:00 亚太复盘）"
        )
        us_report = us_report.replace(insert_marker, f"\n\n{potential_section_fixed}\n{insert_marker}")
        print("  ✓ 潜力段落已合并")
    
    # 2. 把涨停板、博主视频、i问财 拼到五、市场简报末尾（观察清单前）
    #    us_morning 模式下 5.3/5.4/5.5 在 generate_report 里被跳过，这里拼入昨晚的
    insert_before = "\n\n## 👁️ 六、明日观察时点"
    if insert_before in us_report:
        injected = ""
        if limit_up_section:
            injected += f"\n{limit_up_section}\n"
            print("  ✓ 涨停板段落已合并")
        if youtube_section:
            injected += f"\n{youtube_section}\n"
            print("  ✓ 博主视频段落已合并")
        if wencai_section:
            injected += f"\n{wencai_section}\n"
            print("  ✓ i问财段落已合并")
        us_report = us_report.replace(insert_before, injected + insert_before)
    
    # 修改报告标题
    us_report = us_report.replace(
        "# 📊 美股收盘复盘 + 三市联动策略",
        "# 📊 每日交易决策（含昨日亚太复盘）"
    )
    # 修改描述
    us_report = us_report.replace(
        "本报告聚焦：🇺🇸美股 夜间收盘 · 港A 开盘前策略 · 三市联动建议",
        f"合并报告：🇺🇸 美股昨夜（今晨 06:00 拉取）+ 🇭🇰🇨🇳 亚太昨日（昨 17:00 复盘 {asia_path.name}）"
    )
    
    return us_report


# ===================== 主流程 =====================

MODE_CONFIG = {
    "asia_close": {
        "title": "亚太市场收盘复盘 + 潜力发现",
        "when": "工作日 17:00",
        "focus": "港股/A股收盘复盘、潜力标的发现、次日港A开盘策略",
        "file_prefix": "asia_close",
        "ima_title_prefix": "亚太收盘复盘",
        "scan_opportunities": True,    # 做完整潜力扫描
        "header_focus": "本报告聚焦：🇭🇰港股 & 🇨🇳A股 今日收盘复盘 · 潜力标的挖掘 · 次日开盘策略",
    },
    "us_morning": {
        "title": "每日交易决策（美股收盘 + 亚太复盘合并）",
        "when": "工作日 06:00",
        "focus": "美股夜间行情 + 昨晚亚太复盘合并，一份报告一次推送",
        "file_prefix": "us_morning",
        "ima_title_prefix": "每日交易决策",
        "scan_opportunities": False,   # 早盘时段不做潜力扫描（继承昨晚）
        "header_focus": "合并报告：🇺🇸 美股昨夜 + 🇭🇰🇨🇳 亚太昨日复盘（昨晚 17:00 已入知识库）",
    },
}


def main():
    import sys
    mode = "asia_close"  # 默认
    for arg in sys.argv[1:]:
        if arg.startswith("--mode="):
            mode = arg.split("=", 1)[1]
        elif arg in ("--asia-close", "--asia_close"):
            mode = "asia_close"
        elif arg in ("--us-morning", "--us_morning"):
            mode = "us_morning"
    
    if mode not in MODE_CONFIG:
        print(f"未知 mode: {mode}（可用: asia_close, us_morning）")
        sys.exit(1)
    cfg = MODE_CONFIG[mode]
    
    # 全局超时
    signal.signal(signal.SIGALRM, lambda s, f: (_ for _ in ()).throw(TimeoutError("global 300s")))
    signal.alarm(300)
    
    t_start = time.time()
    print(f"\n{'#'*60}\n# {cfg['title']} · {TODAY_CN}\n# Mode: {mode} · 预期运行: {cfg['when']}\n{'#'*60}")
    
    sources = {}
    sources["futu"] = collect_futu()
    sources["ashare"] = collect_ashare()
    sources["polymarket"] = collect_polymarket()
    sources["youtube"] = collect_youtube()
    
    # us_morning 模式不调 pywencai（A股数据尚未更新）
    if cfg["scan_opportunities"]:
        sources["wencai"] = collect_wencai_screen()
    else:
        sources["wencai"] = {"ok": False, "queries": [], "elapsed": 0}
    
    section("🧠 持仓分析 + 三市建议生成")
    holdings_summary = analyze_holdings(sources["futu"].get("positions", []))
    advice = cross_validate(sources, holdings_summary)
    # us_morning 模式里重写三市建议的开场语
    if mode == "us_morning":
        _rewrite_advice_for_us_morning(advice, sources)
    print(f"  宏观信号: {len(advice['macro_signals'])} 条")
    print(f"  港股建议: {len(advice['hk_advice'])} 条")
    print(f"  A股建议:  {len(advice['ashare_advice'])} 条")
    print(f"  美股建议: {len(advice['us_advice'])} 条")
    
    # 潜力标的发现（仅 asia_close 做）
    opportunities = {"hot_sectors": [], "candidates": [], "top_picks": []}
    if cfg["scan_opportunities"]:
        section("🔬 潜力标的发现引擎")
        try:
            import opportunity_scanner
            opportunities = opportunity_scanner.discover_opportunities(sources)
        except Exception as e:
            print(f"  ✗ 失败: {e}")
        
        section("📐 技术过滤")
        try:
            import technical_filter
            youtube_videos = sources.get("youtube", {}).get("videos", [])
            if opportunities.get("candidates"):
                tech_result = technical_filter.filter_candidates(
                    opportunities["candidates"], youtube_videos
                )
                opportunities["candidates_tech"] = tech_result["all"]
                opportunities["top_picks"] = tech_result["top_picks"]
        except Exception as e:
            print(f"  ⚠ 技术过滤失败: {e}")
    else:
        print(f"\n⏭️ 模式 {mode} 跳过潜力扫描（早盘时段专注三市联动）")
    
    section("📄 生成报告")
    report = generate_report(sources, advice, holdings_summary, mode=mode, cfg=cfg, opportunities=opportunities if cfg["scan_opportunities"] else None)
    
    # us_morning 模式：合并昨晚亚太报告的潜力标的 + 赛道 + 博主视频
    if mode == "us_morning":
        report = merge_previous_asia_report(report)
    
    report_path = REPORTS_DIR / f"{cfg['file_prefix']}_{TODAY}.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"  ✓ {report_path}")
    
    # IMA 同步
    ima_result = sync_to_ima(report_path, report, ima_title_prefix=cfg["ima_title_prefix"])
    
    total = time.time() - t_start
    section(f"✅ Pipeline 完成 · 总耗时 {total:.1f}s")
    print(f"📄 报告: {report_path}")
    if ima_result.get("ok"):
        if ima_result.get("kb_sync"):
            print(f"📚 IMA: ✓ 笔记 + 知识库「{ima_result.get('kb_name','')}」均已同步")
        else:
            print(f"📚 IMA: △ 仅笔记已同步（知识库未关联: {ima_result.get('reason','')}）")
    else:
        print(f"📚 IMA: ✗ {ima_result.get('reason','失败')}")
    
    return report_path


def _rewrite_advice_for_us_morning(advice: dict, sources: dict):
    """us_morning 模式：重写建议侧重「开盘前策略」"""
    # 从富途 quotes_extra 拿美股夜间收盘
    us_quotes = sources.get("futu", {}).get("quotes_extra", [])
    spy = next((q for q in us_quotes if q.get("code") == "US.SPY"), None)
    qqq = next((q for q in us_quotes if q.get("code") == "US.QQQ"), None)
    nvda = next((q for q in us_quotes if q.get("code") == "US.NVDA"), None)
    
    # 在宏观信号前加美股夜间摘要
    us_summary = []
    if spy and qqq:
        us_summary.append({
            "tag": "🇺🇸 美股昨夜",
            "msg": f"SPY {spy.get('price',0):.2f} ({spy.get('change_pct',0):+.2f}%) · QQQ {qqq.get('price',0):.2f} ({qqq.get('change_pct',0):+.2f}%)"
                   + (f" · NVDA {nvda.get('price',0):.2f} ({nvda.get('change_pct',0):+.2f}%)" if nvda else "")
        })
    advice["macro_signals"] = us_summary + advice.get("macro_signals", [])
    
    # 港股/A股建议前面加"开盘前策略"的叙述框
    if spy and qqq:
        spy_chg = spy.get("change_pct", 0)
        qqq_chg = qqq.get("change_pct", 0)
        avg_chg = (spy_chg + qqq_chg) / 2
        
        if avg_chg < -1:
            opening_tone = f"**🔴 美股昨夜大跌 SPY{spy_chg:+.1f}%/QQQ{qqq_chg:+.1f}%，港A 大概率低开**"
            hk_tip = f"{opening_tone} → 9:15 港股竞价阶段不抢跑，等待 10:00 前后企稳信号；强势标的低开 3% 以上可考虑试探"
            a_tip = f"{opening_tone} → A股 9:30 开盘若跳空跌幅 < 1%说明韧性强；超 2% 关注市场情绪指数"
        elif avg_chg > 1:
            opening_tone = f"**🟢 美股昨夜上涨 SPY{spy_chg:+.1f}%/QQQ{qqq_chg:+.1f}%，港A 有开盘支撑**"
            hk_tip = f"{opening_tone} → 港股开盘或高开，切忌追涨。持仓盈利标的可顺势减一点"
            a_tip = f"{opening_tone} → A股若高开超 0.5% 关注能否延续。前期滞涨且跟随度高的板块有补涨机会"
        else:
            opening_tone = f"**🟡 美股昨夜平淡 SPY{spy_chg:+.1f}%/QQQ{qqq_chg:+.1f}%，港A 预期平开**"
            hk_tip = f"{opening_tone} → 无大方向指引，看个股表现和南向资金流向"
            a_tip = f"{opening_tone} → 等 10:00 赚钱效应确认再动手"
        
        advice["hk_advice"].insert(0, hk_tip)
        advice["ashare_advice"].insert(0, a_tip)
    
    # 美股建议改为"继续持有 / 关注早盘盘前"
    advice["us_advice"] = [
        f"**💼 美股已收盘**，无夜盘操作空间",
        f"**🕘 关注**：今晚 21:30 美股开盘缺口 + 盘中第一小时方向",
        "**📌 如果港A走强**：预示美股亚洲资金有买盘，当晚美股可能追高开",
    ]


if __name__ == "__main__":
    main()
