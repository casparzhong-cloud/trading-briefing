#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
潜力标的发现模块 (Opportunity Scanner)
=====================================
三层漏斗：
  1. 赛道雷达：从博主视频+涨停板+财联社提取本周最热赛道
  2. 标的筛选：i问财+AKShare 找赛道内的优质候选（港股>A股>美股）
  3. 证据补齐：公司简介+最新研报+YouTube视频+新闻催化

输出：3-5 个精选标的，每个带触发条件
"""
from __future__ import annotations
import json, re, time, urllib.request, urllib.parse
from pathlib import Path
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta

CACHE_DIR = Path("/tmp/opportunity_cache")
CACHE_DIR.mkdir(exist_ok=True)

# ==================== 数据结构 ====================

@dataclass
class Sector:
    name: str               # 赛道名（如 "空间智能"）
    keywords: list[str]     # 关联关键词
    score: int = 0          # 热度评分
    evidence: list[str] = field(default_factory=list)  # 证据来源

@dataclass
class Candidate:
    code: str               # 股票代码（HK.xxxxx / SH.xxxxxx / SZ.xxxxxx / US.xxx）
    name: str               # 名称
    market: str             # HK / A / US / ETF
    sector: str             # 所属赛道
    price: float = 0.0
    market_val: float = 0.0  # 市值（亿）
    recent_chg: float = 0.0  # 近期涨幅
    reasons: list[str] = field(default_factory=list)  # 推荐理由
    risks: list[str] = field(default_factory=list)    # 风险
    trigger: str = ""       # 触发条件
    observe: str = ""       # 观察线
    evidence_links: list[dict] = field(default_factory=list)  # {type, title, url}

# ==================== 第一层：赛道雷达 ====================

# 赛道词典——用来识别视频/新闻涉及哪个赛道
SECTOR_KEYWORDS = {
    "空间智能/具身智能": ["空间智能", "具身智能", "机器人", "宇树", "群核", "spatial intelligence", "embodied", "humanoid"],
    "AI算力/国产替代": ["算力", "昇腾", "华为", "gpu", "芯片", "英伟达", "nvidia", "出口管制", "国产替代", "寒武纪", "海光"],
    "AI模型/应用": ["大模型", "llm", "openai", "anthropic", "claude", "gpt", "deepseek", "minimax", "kimi", "豆包"],
    "固态电池/新能源": ["固态电池", "电池", "锂电", "储能", "动力电池", "宁德时代", "比亚迪"],
    "创新药/医疗": ["创新药", "医药", "biotech", "gle", "glp-1", "司美格鲁肽", "医疗器械"],
    "消费/出海": ["消费", "出海", "泡泡玛特", "名创优品", "安踏", "蜜雪"],
    "半导体/设备": ["半导体", "设备", "光刻", "中芯", "北方华创", "asml"],
    "金融/红利": ["银行", "保险", "券商", "红利", "高股息", "分红"],
    "地缘/军工": ["军工", "国防", "航天", "俄乌", "台海", "伊朗"],
    "原油/能源": ["原油", "油气", "石油", "opec", "霍尔木兹", "新能源金属"],
    "金银/贵金属": ["黄金", "白银", "贵金属", "gold", "避险"],
}


def score_sectors_from_youtube(videos: list[dict]) -> dict[str, Sector]:
    """从 YouTube 视频计算赛道热度"""
    sectors = {name: Sector(name=name, keywords=kws) for name, kws in SECTOR_KEYWORDS.items()}
    for v in videos:
        text = (v.get("title", "") + " " + v.get("desc", "")).lower()
        for sname, sdata in sectors.items():
            for kw in sdata.keywords:
                if kw.lower() in text:
                    sdata.score += 10  # 视频权重高
                    sdata.evidence.append(f"📺 《{v.get('title','')[:40]}》({v.get('channel','')})")
                    break  # 一个视频只加一次分
    return sectors

def score_sectors_from_limit_up(limit_up_output: str, sectors: dict[str, Sector]) -> dict[str, Sector]:
    """从涨停板行业统计加分"""
    # 涨停板输出里有"所属行业"列
    industries = Counter()
    for line in limit_up_output.split("\n"):
        line = line.strip()
        if not line or line.startswith("=") or "序号" in line or "代码" in line or "涨停" in line:
            continue
        # 行格式: 002580 圣阳股份 10.00 ... 电池
        # 取最后一个非数字字段作为行业
        parts = line.split()
        if len(parts) >= 3:
            industry = parts[-1]
            if not industry.replace(".","").replace("-","").isdigit() and len(industry) <= 8:
                industries[industry] += 1
    
    # 行业匹配赛道
    for ind, count in industries.items():
        for sname, sdata in sectors.items():
            for kw in sdata.keywords:
                if kw in ind or ind in kw:
                    sdata.score += count * 3  # 每只涨停加 3 分
                    sdata.evidence.append(f"🔥 涨停板 {ind}（{count} 只）")
                    break
    
    # 对"热门但未匹配"的行业单独成为新赛道
    for ind, count in industries.items():
        if count >= 3:  # 至少 3 只涨停才算热
            matched = False
            for sdata in sectors.values():
                if any(kw in ind or ind in kw for kw in sdata.keywords):
                    matched = True; break
            if not matched:
                key = f"【涨停热】{ind}"
                if key not in sectors:
                    sectors[key] = Sector(name=key, keywords=[ind], score=count*5)
                    sectors[key].evidence.append(f"🔥 涨停板 {ind}（{count} 只）- 未被预设赛道覆盖")
    return sectors

def score_sectors_from_news(cls_news: list[dict], sectors: dict[str, Sector]) -> dict[str, Sector]:
    """从财联社要闻加分"""
    for n in cls_news[:30]:
        text = (str(n.get("标题", "")) + str(n.get("内容", ""))).lower()
        for sname, sdata in sectors.items():
            for kw in sdata.keywords:
                if kw.lower() in text:
                    sdata.score += 2
                    break
    return sectors

def rank_sectors(sources: dict) -> list[Sector]:
    """综合排序出本周最热赛道"""
    videos = sources.get("youtube", {}).get("videos", [])
    limit_up = sources.get("ashare", {}).get("limit_up", {})
    cls_news = sources.get("ashare", {}).get("cls_news", {}).get("df", []) if sources.get("ashare", {}).get("cls_news", {}).get("ok") else []
    
    sectors = score_sectors_from_youtube(videos)
    sectors = score_sectors_from_limit_up(limit_up.get("output", "") if limit_up.get("ok") else "", sectors)
    sectors = score_sectors_from_news(cls_news, sectors)
    
    # 过滤出有分的
    ranked = sorted([s for s in sectors.values() if s.score > 0], key=lambda x: x.score, reverse=True)
    return ranked[:5]

# ==================== 第二层：标的筛选 ====================

def _retry(fn, max_retry=2, delay=2):
    """简单重试"""
    last_err = None
    for i in range(max_retry + 1):
        try:
            return fn()
        except Exception as e:
            last_err = e
            if i < max_retry:
                time.sleep(delay)
    raise last_err

def find_hk_candidates(hot_sectors: list[Sector], youtube_videos: list[dict]) -> list[Candidate]:
    """
    港股候选：优先从 YouTube 博主视频里直接提取博主提到的港股标的
    （因为 AKShare 港股接口夜间常不稳定，博主的推荐本身就是最高质量的证据）
    """
    candidates = []
    
    # Step 1: 从视频里提取博主提到的港股（包括 5 位代码 + 公司名）
    hk_code_pattern = re.compile(r'\b(?:HK\.|HK)?0*(\d{4,5})\b')
    hk_name_keywords = {
        "腾讯": "HK.00700", "小米": "HK.01810", "美团": "HK.03690",
        "快手": "HK.01024", "阿里": "HK.09988", "京东": "HK.09618",
        "比亚迪": "HK.01211", "药明": "HK.02269", "泡泡玛特": "HK.09992",
        "群核": "HK.00068", "傅里叶": "HK.03625", "宇树": "HK.??",
        "蜜雪": "HK.02097", "名创优品": "HK.09896", "安踏": "HK.02020",
        "网易": "HK.09999", "bilibili": "HK.09626", "b站": "HK.09626",
        "地平线": "HK.09660", "商汤": "HK.00020", "holdings": "",
    }
    
    hot_sector_kws = set()
    for s in hot_sectors[:5]:
        hot_sector_kws.update(s.keywords[:5])
    
    # 持仓已有，排除
    existing_codes = {"HK.00700", "HK.03625", "HK.09992", "HK.00068", "HK.00100"}
    
    for v in youtube_videos:
        text = v.get("title", "") + " " + v.get("desc", "")
        text_lower = text.lower()
        
        # 命中赛道才继续
        matched_sector = None
        for s in hot_sectors[:5]:
            for kw in s.keywords:
                if kw.lower() in text_lower:
                    matched_sector = s
                    break
            if matched_sector: break
        if not matched_sector: continue
        
        # 提取港股代码（按公司名匹配）
        for name, code in hk_name_keywords.items():
            if name in text and code and code not in existing_codes:
                cand = Candidate(
                    code=code, name=name, market="HK", sector=matched_sector.name,
                )
                cand.reasons.append(f"📺 博主《{v.get('channel','')}》在《{v.get('title','')[:40]}》中讨论")
                cand.reasons.append(f"命中赛道：{matched_sector.name}")
                cand.evidence_links.append({
                    "type": "video",
                    "title": v.get("title", ""),
                    "url": v.get("url", ""),
                    "channel": v.get("channel", ""),
                    "date": v.get("date", ""),
                })
                candidates.append(cand)
                existing_codes.add(code)  # 防重
    
    return candidates[:5]

def find_ashare_candidates(hot_sectors: list[Sector]) -> list[Candidate]:
    """A股候选：用 pywencai 自然语言查询"""
    candidates = []
    try:
        import pywencai
    except:
        return []
    
    for s in hot_sectors[:3]:
        # 对每个热门赛道构造查询——取第一个真实关键词（去掉斜杠、中文符号）
        sector_kw = s.keywords[0] if s.keywords else s.name.split("/")[0].replace("【涨停热】","")
        query = f"{sector_kw}概念 ROE大于10 近20日涨幅"
        try:
            df = pywencai.get(query=query, loop=False)
            if df is not None and len(df) > 0:
                for _, r in df.head(3).iterrows():
                    try:
                        code_raw = str(r.get("股票代码", ""))
                        if "." in code_raw:
                            code_num, market = code_raw.split(".")
                            code = f"{market}.{code_num}"
                        else:
                            code = code_raw
                        name = str(r.get("股票简称", "") or "")
                        
                        # 解析数值（pywencai 返回可能是 str 也可能是 float）
                        def _num(v, default=0):
                            if v is None: return default
                            try: return float(v)
                            except: 
                                try: return float(str(v).strip())
                                except: return default
                        
                        price = _num(r.get("最新价"))
                        chg = _num(r.get("最新涨跌幅"))
                        mv = _num(r.get("a股市值(不含限售股)[20260417]"))
                        roe = _num(r.get("净资产收益率roe(加权,公布值)[20251231]"))
                        industry = str(r.get("所属同花顺行业", ""))
                        
                        # pywencai 市值返回单位是元，转亿
                        mv_yi = mv / 1e8 if mv > 1e8 else mv  # 容错：如果已经是亿就不再除
                        
                        cand = Candidate(
                            code=code, name=name, market="A", sector=s.name,
                            price=price, recent_chg=chg,
                            market_val=mv_yi,
                        )
                        # 丰富理由
                        cand.reasons.append(f"i问财筛出【{s.name.replace('【涨停热】','')}】赛道 ROE>10 优质股")
                        if roe > 0:
                            cand.reasons.append(f"ROE {roe:.1f}% · 市值 {mv_yi:.0f}亿 · 行业：{industry}")
                        if chg:
                            cand.reasons.append(f"最新涨幅 {chg:+.1f}%")
                        candidates.append(cand)
                    except Exception as e:
                        continue
        except Exception as e:
            print(f"  i问财查询 '{sector_kw}' 失败: {str(e)[:60]}")
    
    return candidates[:6]

def find_etf_candidates(hot_sectors: list[Sector]) -> list[Candidate]:
    """ETF 候选：拉 ETF 规模榜 + 按赛道关键词匹配"""
    candidates = []
    try:
        import akshare as ak
        # 加重试
        df = _retry(lambda: ak.fund_etf_spot_em(), max_retry=2, delay=3)
        if df is None or len(df) == 0:
            return []
        
        for s in hot_sectors[:5]:
            # 按 ETF 名称匹配赛道
            for _, r in df.iterrows():
                name = str(r.get("名称", ""))
                # 匹配赛道关键词
                for kw in s.keywords[:3]:
                    kw_clean = kw.replace("【涨停热】", "")
                    if kw_clean in name and len(name) < 25:
                        try:
                            code = str(r.get("代码", ""))
                            price = float(r.get("最新价", 0) or 0)
                            chg = float(r.get("涨跌幅", 0) or 0)
                            vol = float(r.get("成交额", 0) or 0)
                            
                            # 过滤：成交额 > 5000万，避免买不到
                            if vol < 5e7:
                                continue
                            
                            market_prefix = "SH" if code.startswith("5") else "SZ"
                            cand = Candidate(
                                code=f"{market_prefix}.{code}",
                                name=name, market="ETF", sector=s.name,
                                price=price, recent_chg=chg,
                            )
                            cand.reasons.append(f"【{s.name.replace('【涨停热】','')}】赛道 ETF")
                            cand.reasons.append(f"当日涨幅 {chg:+.2f}% · 成交额 {vol/1e8:.1f}亿")
                            candidates.append(cand)
                            break
                        except: continue
        
        # 去重
        seen = set()
        dedup = []
        for c in candidates:
            if c.code not in seen:
                seen.add(c.code)
                dedup.append(c)
        return dedup[:6]
    except Exception as e:
        print(f"  ETF 拉取失败: {str(e)[:80]}")
        return []

# ==================== 第三层：证据补齐 ====================

def enrich_with_evidence(cand: Candidate, youtube_videos: list[dict]) -> Candidate:
    """为候选补上：视频链接 + 研报链接 + 触发条件 + 风险"""
    # 1. YouTube 视频匹配
    for v in youtube_videos[:30]:
        text = (v.get("title", "") + v.get("desc", "")).lower()
        if (cand.name and cand.name.lower() in text) or \
           any(kw.lower() in text for kw in cand.sector.split("/")):
            cand.evidence_links.append({
                "type": "video",
                "title": v.get("title", ""),
                "url": v.get("url", ""),
                "channel": v.get("channel", ""),
                "date": v.get("date", ""),
            })
            if len(cand.evidence_links) >= 2:
                break
    
    # 2. 研报/行业分析链接（固定资源 + 搜索引擎构造）
    # 东方财富研报搜索（A股）+ 雪球（港股）+ Seeking Alpha（美股）
    if cand.market == "A":
        # 东方财富数据中心个股研报
        code_only = cand.code.split(".")[1] if "." in cand.code else cand.code
        cand.evidence_links.append({
            "type": "research",
            "title": f"东方财富 - {cand.name} 研报/公告",
            "url": f"https://emweb.securities.eastmoney.com/PC_HSF10/NewsBulletin/Index?type=web&code={code_only}",
        })
        # 雪球讨论（A股格式）
        sh_sz = "SH" if cand.code.startswith("SH") else "SZ"
        cand.evidence_links.append({
            "type": "community",
            "title": f"雪球 - {cand.name} 讨论",
            "url": f"https://xueqiu.com/S/{sh_sz}{code_only}",
        })
        # 同花顺问财赛道搜索（行业分析）
        sector_clean = cand.sector.replace("【涨停热】","").split("/")[0]
        cand.evidence_links.append({
            "type": "sector",
            "title": f"同花顺 - {sector_clean} 行业分析",
            "url": f"https://www.iwencai.com/unifiedwap/result?w={urllib.parse.quote(sector_clean+'行业分析最新')}",
        })
    elif cand.market == "HK":
        code_only = cand.code.split(".")[1] if "." in cand.code else cand.code
        cand.evidence_links.append({
            "type": "research",
            "title": f"富途牛牛 - {cand.name} ({cand.code})",
            "url": f"https://www.futunn.com/stock/{code_only}-HK",
        })
        cand.evidence_links.append({
            "type": "community",
            "title": f"雪球 - {cand.name} 港股讨论",
            "url": f"https://xueqiu.com/S/{cand.code.replace('.','')}",
        })
    elif cand.market == "ETF":
        code_only = cand.code.split(".")[1]
        cand.evidence_links.append({
            "type": "research",
            "title": f"天天基金 - {cand.name} 资金流向",
            "url": f"https://fund.eastmoney.com/{code_only}.html",
        })
    
    # 3. 触发条件（基于 recent_chg 智能生成）
    if cand.price <= 0:
        cand.trigger = "数据待确认（开盘后重查）"
        cand.observe = "—"
    elif cand.recent_chg > 5:
        cand.trigger = f"📉 回调至 {cand.price*0.97:.2f} 以下（-3%）分批建仓"
        cand.observe = f"🎯 突破 {cand.price*1.08:.2f}（+8%）放量再加"
    elif cand.recent_chg < -3:
        cand.trigger = f"📈 站上 {cand.price*1.02:.2f}（+2%）反弹确认后轻仓试探"
        cand.observe = f"⚠️ 跌破 {cand.price*0.93:.2f}（-7%）放弃"
    else:
        cand.trigger = f"🎯 突破 {cand.price*1.03:.2f}（+3%）且放量"
        cand.observe = f"⚠️ 跌破 {cand.price*0.95:.2f}（-5%）不买"
    
    # 4. 通用风险（可以后续按赛道细化）
    if cand.market == "HK":
        cand.risks.append("港股流动性差，小盘股波动大")
    if cand.market == "A" or cand.market == "ETF":
        cand.risks.append("A股情绪主导，热点切换快")
    if cand.recent_chg > 15:
        cand.risks.append(f"近期累计涨幅 {cand.recent_chg:.1f}%，追高风险高，等回调")
    if cand.market_val and cand.market_val < 50:
        cand.risks.append(f"小盘股（市值 {cand.market_val:.0f}亿），流动性和波动风险")
    
    return cand

# ==================== 主入口 ====================

def discover_opportunities(sources: dict) -> dict:
    """
    入参：daily_pipeline 的 sources dict（含 youtube/ashare/polymarket/wencai）
    产出：{"hot_sectors": [...], "candidates": [...]}
    """
    print("\n🔬 潜力标的发现引擎启动")
    t = time.time()
    
    # 第一层：赛道雷达
    hot_sectors = rank_sectors(sources)
    print(f"\n🌡️ 热门赛道 TOP {len(hot_sectors)}:")
    for i, s in enumerate(hot_sectors, 1):
        print(f"  {i}. {s.name}  得分 {s.score}")
    
    if not hot_sectors:
        return {"hot_sectors": [], "candidates": []}
    
    # 第二层：按市场优先级筛选（港股 > A股 > ETF）
    print(f"\n🎯 开始按市场筛选候选标的...")
    candidates = []
    youtube_videos = sources.get("youtube", {}).get("videos", [])
    
    print("  [1/3] 港股候选（从博主视频提取）...")
    hk_cands = find_hk_candidates(hot_sectors, youtube_videos)
    candidates.extend(hk_cands)
    
    print("  [2/3] A股候选（i问财）...")
    a_cands = find_ashare_candidates(hot_sectors)
    candidates.extend(a_cands)
    
    print("  [3/3] ETF 候选（AKShare）...")
    etf_cands = find_etf_candidates(hot_sectors)
    candidates.extend(etf_cands)
    
    print(f"  ✓ 合计 {len(candidates)} 个候选")
    
    # 市值 + 行业黑名单过滤（A 股）
    try:
        import market_filter
        filter_result = market_filter.apply_filters(candidates, verbose=True)
        candidates = filter_result["kept"]
        dropped = filter_result["dropped"]
        industry_data = filter_result.get("industry_data", {})
    except Exception as e:
        print(f"  ⚠ 市值/行业过滤失败: {e}")
        dropped = []
        industry_data = {}
    
    # 第三层：证据补齐 + 精选
    for c in candidates:
        enrich_with_evidence(c, youtube_videos)
    
    # 精选：每个赛道至多 2 个，总共 ≤ 5 个
    # 优先级：港股 > A股 > ETF，同市场内按 evidence_links 多的优先
    sector_count = Counter()
    market_priority = {"HK": 0, "A": 1, "ETF": 2, "US": 3}
    candidates.sort(key=lambda c: (
        market_priority.get(c.market, 99),
        -len(c.evidence_links),
        -c.recent_chg,
    ))
    
    selected = []
    for c in candidates:
        if sector_count[c.sector] < 2 and len(selected) < 5:
            selected.append(c)
            sector_count[c.sector] += 1
    
    elapsed = time.time() - t
    print(f"\n✅ 发现 {len(selected)} 个精选标的，耗时 {elapsed:.1f}s")
    for i, c in enumerate(selected, 1):
        print(f"  {i}. [{c.market}] {c.code} {c.name}（{c.sector}）")
    
    # 保存
    out = {
        "hot_sectors": [asdict(s) for s in hot_sectors],
        "candidates": [asdict(c) for c in selected],
        "dropped_candidates": dropped,          # 被市值/行业过滤掉的
        "industry_blacklist": industry_data,    # 申万行业 3 年表现数据
        "timestamp": datetime.now().isoformat(),
    }
    (CACHE_DIR / f"opportunities_{datetime.now().strftime('%Y%m%d_%H%M')}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2, default=str)
    )
    return out

# ==================== 报告渲染 ====================

def render_opportunities_md(opp: dict) -> str:
    """渲染成 Markdown 段落"""
    lines = []
    lines.append("\n## 🔍 三、潜力标的发现（非现有持仓）\n")
    
    # 赛道雷达
    hot_sectors = opp.get("hot_sectors", [])
    if hot_sectors:
        lines.append("### 🌡️ 本周热门赛道（热度排序）\n")
        for i, s in enumerate(hot_sectors, 1):
            lines.append(f"**{i}. {s['name']}** · 热度分 {s['score']}")
            if s.get("evidence"):
                for ev in s["evidence"][:3]:
                    lines.append(f"   - {ev}")
            lines.append("")
    
    # ⭐⭐ 技术过滤后的精选（右侧早期/左侧右半部/临近启动）
    top_picks = opp.get("top_picks", [])
    position_label = {
        "right_early": "🟢 右侧第一推动",
        "left_late": "🟡 左侧右半部（深度筑底首次放量）",
        "near_right": "⏳ 临近启动（观察清单）",
    }
    
    if top_picks:
        lines.append(f"\n### 💎 精选低风险进场点（{len(top_picks)} 个）\n")
        lines.append("> 基于技术位置筛选：刚进右侧或深度筑底，避开追高")
        lines.append("")
        market_emoji = {"HK": "🇭🇰", "A": "🇨🇳", "ETF": "📈", "US": "🇺🇸"}
        for i, c in enumerate(top_picks, 1):
            emo = market_emoji.get(c["market"], "📊")
            tp = c.get("tech_profile", {})
            pos = tp.get("position", "")
            pos_badge = position_label.get(pos, pos)
            leader_badge = " 🏆 **赛道龙头**" if c.get("is_leader") else ""
            
            lines.append(f"\n#### ⭐ {i}. {emo} {c['code']} {c['name']}{leader_badge}")
            lines.append(f"> **位置**：{pos_badge} · **赛道**：{c['sector'].replace('【涨停热】','')}")
            if c.get("leader_reason"):
                lines.append(f"> **龙头证据**：{c['leader_reason']}")
            
            # 技术指标快照
            lines.append(f"\n**📊 技术指标快照**：")
            lines.append(f"- 现价 {tp.get('price',0):.2f} · MA5 {tp.get('ma5',0):.2f} · MA20 {tp.get('ma20',0):.2f}")
            lines.append(f"- 20日涨幅 {tp.get('chg_20d',0):+.1f}% · 60日涨幅 {tp.get('chg_60d',0):+.1f}%")
            lines.append(f"- 距60日低点 +{tp.get('from_60d_low',0):.1f}% · RSI {tp.get('rsi14',0):.0f} · 量比 {tp.get('volume_ratio',0):.2f}")
            
            # 位置信号
            if tp.get("reasons"):
                lines.append(f"\n**📈 位置信号**：")
                for r in tp["reasons"]:
                    lines.append(f"- {r}")
            
            # 推荐理由
            if c.get("reasons"):
                lines.append(f"\n**💡 推荐理由**：")
                for r in c["reasons"]:
                    lines.append(f"- {r}")
            
            # 操作路径（位置相关）
            price = tp.get("price", 0)
            ma20 = tp.get("ma20", 0)
            if pos == "right_early" and price > 0:
                lines.append(f"\n**📈 操作路径**：")
                lines.append(f"- 🟢 **进场**：现价 {price:.2f} 分批建仓（右侧已启动，不等回调）")
                lines.append(f"- ➕ **加仓**：突破 {price*1.05:.2f}（+5%）且放量继续加")
                if ma20 > 0:
                    lines.append(f"- 🔴 **止损**：跌破 MA20 = {ma20:.2f}（-{(1-ma20/price)*100:.1f}%）全部清仓")
            elif pos == "left_late" and price > 0:
                lines.append(f"\n**📈 操作路径**：")
                lines.append(f"- 🟡 **试探仓**：现价 {price:.2f} 轻仓 1/3（左侧筑底，右侧未确认）")
                lines.append(f"- ➕ **加仓**：MA5 金叉 MA20 且量能继续放大再加 2/3")
                lines.append(f"- 🔴 **止损**：跌破 60日低点全部清仓")
            elif pos == "near_right" and price > 0:
                lines.append(f"\n**📈 操作路径**：")
                lines.append(f"- 👁️ **观察**：暂不进场，每日查量比是否 > 1.3")
                lines.append(f"- 🟢 **触发**：一旦量比 > 1.3 且 RSI < 70 即按右侧早期进场")
                lines.append(f"- ⏰ **过期**：若 2 周内未放量，退出观察")
            
            # 风险
            if c.get("risks"):
                lines.append(f"\n**⚠️ 风险**：")
                for r in c["risks"]:
                    lines.append(f"- {r}")
            
            # 证据链接
            links = c.get("evidence_links", [])
            if links:
                lines.append(f"\n**🔗 相关资料**：")
                type_emoji = {"video":"📺","research":"📊","community":"💬","sector":"🏭"}
                type_label_map = {"video":"视频","research":"研报/行情","community":"社区讨论","sector":"行业分析"}
                for link in links[:5]:
                    t = link.get("type", "other")
                    e_ = type_emoji.get(t, "🔗")
                    lb = type_label_map.get(t, "其他")
                    if t == "video":
                        lines.append(f"- {e_} **{lb}** [{link.get('title','')[:55]}]({link.get('url','')}) · {link.get('channel','')} · {link.get('date','')}")
                    else:
                        lines.append(f"- {e_} **{lb}** [{link.get('title','')[:60]}]({link.get('url','')})")
    else:
        lines.append(f"\n### 💎 精选低风险进场点\n")
        lines.append("⚠️ **今日无符合'右侧早期/左侧右半部'的标的**")
        lines.append("")
        lines.append("这不是坏消息——说明当前市场要么已经过热（追高风险高），要么还在下跌中（左侧难坚持）。")
        lines.append("**最好的机会往往在没人讨论时出现**。静待启动信号比强行入场好。")
    
    # 原始候选池（降级展示）
    all_cands = opp.get("candidates", [])
    if all_cands:
        lines.append(f"\n### 📋 原始候选池（未经技术过滤，仅供参考）")
        lines.append(f"\n| 代码 | 名称 | 赛道 | 现价 | 涨幅 | 技术位置 |")
        lines.append(f"|------|------|------|------|------|----------|")
        candidates_tech = opp.get("candidates_tech", all_cands)
        for c in candidates_tech[:10]:
            tp = c.get("tech_profile", {})
            pos = tp.get("position", "-")
            pos_emo = {"right_early":"🟢","left_late":"🟡","near_right":"⏳","hot":"🔴","cold":"❄️","neutral":"🔵","no_data":"❌"}.get(pos, "—")
            lines.append(f"| {c['code']} | {c['name']} | {c['sector'].replace('【涨停热】','')[:12]} | {c.get('price',0):.2f} | {c.get('recent_chg',0):+.1f}% | {pos_emo} {pos} |")
    
    # 已剔除清单（透明度）
    dropped = opp.get("dropped_candidates", [])
    if dropped:
        lines.append(f"\n### 🚫 被过滤掉的候选（市值/行业黑名单 · 透明展示）")
        lines.append(f"\n| 代码 | 名称 | 被剔除原因 |")
        lines.append(f"|------|------|------------|")
        for d in dropped[:10]:
            lines.append(f"| {d.get('code','')} | {d.get('name','')} | {d.get('drop_reason','')[:80]} |")
    
    # 行业表现榜（附带）
    ind_data = opp.get("industry_blacklist", {})
    if ind_data and ind_data.get("industries"):
        inds = ind_data["industries"]
        lines.append(f"\n### 📊 申万一级行业 3 年表现（过滤依据）")
        lines.append(f"\n> 沪深300 3年涨幅: {ind_data.get('benchmark_3y', 0):+.1f}% · 更新时间: {ind_data.get('updated_at','')[:16]}")
        lines.append(f"\n**🟢 强势行业（加分）**：{', '.join(ind_data.get('whitelist', [])) or '无'}")
        lines.append(f"**🟡 弱势行业（降级）**：{', '.join(ind_data.get('warnlist', [])) or '无'}")
        lines.append(f"**🔴 硬排除行业**：{', '.join(ind_data.get('blacklist', [])) or '无'}")
    
    lines.append("\n---")
    lines.append("> 📌 **免责声明**：以上为算法筛选结果，非投资建议。重大决策请结合自身情况和专业意见。")
    return "\n".join(lines)

# ==================== 独立测试 ====================

if __name__ == "__main__":
    # 加载上次的 sources 缓存作为测试输入
    print("独立测试模式：用 daily_pipeline 的最近缓存")
    import sys
    # 模拟 sources（简化版，实际用时由 pipeline 传入）
    import akshare as ak
    
    sources = {"youtube": {"videos": []}, "ashare": {"cls_news": {"ok": False}}, "polymarket": {}, "wencai": {}}
    
    # 拉涨停板作为输入
    try:
        df = ak.stock_zt_pool_em(date=datetime.now().strftime("%Y%m%d"))
        # 格式化成字符串
        output = f"涨停共 {len(df)} 只:\n{df.to_string(index=False)}"
        sources["ashare"]["limit_up"] = {"ok": True, "output": output}
    except Exception as e:
        print(f"涨停板失败: {e}")
        sources["ashare"]["limit_up"] = {"ok": False}
    
    # 拉财联社
    try:
        df = ak.stock_info_global_cls(symbol="全部")
        sources["ashare"]["cls_news"] = {"ok": True, "df": df.head(30).to_dict("records")}
    except: pass
    
    opp = discover_opportunities(sources)
    print("\n" + "="*60)
    print("渲染结果预览")
    print("="*60)
    print(render_opportunities_md(opp))
