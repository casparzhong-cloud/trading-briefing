#!/usr/bin/env python3
"""
每日早盘市场速递
================
自动生成每日早晨（6:00）的市场速递报告，整合：
- 富途持仓行情 + 涨跌
- 北向资金（A股外资动向）
- 涨停板复盘（前一交易日）
- Polymarket 关键赌盘
- 财联社电报

输出到：~/WorkBuddy/20260417174913/reports/morning_briefing_YYYYMMDD.md
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

REPORT_DIR = Path('/Users/casparzhong/WorkBuddy/20260417174913/reports')
REPORT_DIR.mkdir(parents=True, exist_ok=True)

TODAY = datetime.now().strftime('%Y-%m-%d')
OUT_FILE = REPORT_DIR / f'morning_briefing_{datetime.now().strftime("%Y%m%d")}.md'


def section_futu():
    """富途持仓实时行情"""
    try:
        sys.path.insert(0, '/Users/casparzhong/WorkBuddy/20260417174913')
        from futu import OpenQuoteContext
        ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
        codes = ['HK.00700','HK.03625','HK.09992','HK.06636','HK.02050','US.SPY','US.QQQ']
        ret, snap = ctx.get_market_snapshot(codes)
        ctx.close()
        if ret != 0:
            return "## 💼 持仓行情\n\n❌ OpenD 未连接\n"
        md = "## 💼 持仓 + 指数行情\n\n| 代码 | 名称 | 最新价 | 涨跌% |\n|------|------|--------|--------|\n"
        for _, r in snap.iterrows():
            code = r['code']
            name = r.get('stock_name','') or '-'
            price = r.get('last_price',0)
            chg = r.get('change_rate',0) * 100
            emoji = '🔴' if chg > 0 else '🟢' if chg < 0 else '⚪'  # A股习惯
            md += f"| {code} | {name} | {price:.2f} | {emoji} {chg:+.2f}% |\n"
        return md
    except Exception as e:
        return f"## 💼 持仓行情\n\n❌ 失败: {e}\n"


def section_northbound():
    """北向资金"""
    try:
        import akshare as ak
        df = ak.stock_hsgt_fund_flow_summary_em()
        if df is None or len(df) == 0:
            return "## 🇨🇳 北向资金\n\n暂无数据\n"
        md = "## 🇨🇳 北向资金（昨日）\n\n| 类型 | 板块 | 资金方向 | 成交净买额(亿) |\n|------|------|----------|----------------|\n"
        for _, r in df.iterrows():
            net = r.get('成交净买额', 0)
            md += f"| {r['类型']} | {r['板块']} | {r['资金方向']} | {net:+.2f} |\n"
        return md
    except Exception as e:
        return f"## 🇨🇳 北向资金\n\n❌ {e}\n"


def section_limit_up():
    """昨日涨停板"""
    try:
        import akshare as ak
        for days_back in range(1, 5):
            date = (datetime.now() - timedelta(days=days_back)).strftime('%Y%m%d')
            try:
                df = ak.stock_zt_pool_em(date=date)
                if df is not None and len(df) > 0:
                    break
            except: continue
        
        if df is None or len(df) == 0:
            return "## 🔥 涨停板\n\n暂无数据\n"
        
        total = len(df)
        # 按连板数
        max_lb = df['连板数'].max() if '连板数' in df.columns else 1
        df_top = df.sort_values(['连板数','封板资金'], ascending=False).head(10)
        
        md = f"## 🔥 昨日涨停板复盘（{date}）\n\n"
        md += f"**共 {total} 只涨停**，最高 {max_lb} 连板\n\n"
        md += "| 代码 | 名称 | 连板 | 涨幅 | 成交额(亿) | 行业 |\n|------|------|------|------|-------------|------|\n"
        for _, r in df_top.iterrows():
            code = r['代码']
            name = r['名称']
            lb = int(r.get('连板数', 1))
            chg = r.get('涨跌幅', 0)
            amt = r.get('成交额', 0) / 1e8
            ind = r.get('所属行业','')[:4]
            md += f"| {code} | {name} | {lb}板 | {chg:.1f}% | {amt:.2f} | {ind} |\n"
        return md
    except Exception as e:
        return f"## 🔥 涨停板\n\n❌ {e}\n"


def section_polymarket():
    """Polymarket 关键信号"""
    try:
        import urllib.request, json
        url = 'https://gamma-api.polymarket.com/events?active=true&closed=false&limit=50&order=volume24hr&ascending=false&tag_slug=politics'
        req = urllib.request.Request(url, headers={'User-Agent':'casparzhong/1.0'})
        events = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
        
        # 提取关键话题
        key_topics = ['Fed', 'Trump', 'China', 'Fed Chair']
        md = "## 🎰 Polymarket 市场共识\n\n| 事件 | Yes概率 | 24h成交($) |\n|------|---------|-------------|\n"
        shown = 0
        for e in events:
            title = e.get('title','')
            vol = e.get('volume24hr',0) or 0
            if vol < 50000: continue
            
            # 提取最高 Yes 概率
            top_yes = 0
            top_q = ''
            for m in e.get('markets',[]):
                try:
                    outs = json.loads(m.get('outcomes','[]'))
                    prices = json.loads(m.get('outcomePrices','[]'))
                    for i, o in enumerate(outs):
                        if i < len(prices) and o.lower() == 'yes':
                            if float(prices[i]) > top_yes:
                                top_yes = float(prices[i])
                                top_q = m.get('question','')
                except: pass
            
            if top_yes > 0:
                md += f"| {title[:50]} | {top_yes*100:.1f}% | ${vol:,.0f} |\n"
                shown += 1
                if shown >= 8: break
        return md
    except Exception as e:
        return f"## 🎰 Polymarket\n\n❌ {e}\n"


def section_cls():
    """财联社快讯"""
    try:
        import akshare as ak
        df = ak.stock_info_global_cls()
        if df is None or len(df) == 0:
            return "## 📰 财联社快讯\n\n暂无数据\n"
        md = "## 📰 财联社电报（TOP 10）\n\n"
        for _, r in df.head(10).iterrows():
            ts = str(r.get('发布日期',''))[:10] + ' ' + str(r.get('发布时间',''))[:5]
            content = r.get('内容','')[:150]
            md += f"- **[{ts}]** {content}\n"
        return md
    except Exception as e:
        return f"## 📰 财联社\n\n❌ {e}\n"


def main():
    t0 = time.time()
    print(f"📝 生成每日早盘速递... {TODAY}")
    
    sections = []
    for name, fn in [
        ('富途行情', section_futu),
        ('北向资金', section_northbound),
        ('涨停复盘', section_limit_up),
        ('Polymarket', section_polymarket),
        ('财联社', section_cls),
    ]:
        t = time.time()
        try:
            md = fn()
            sections.append(md)
            print(f"  ✓ {name} ({time.time()-t:.1f}s)")
        except Exception as e:
            sections.append(f"## {name}\n\n❌ {e}\n")
            print(f"  ✗ {name}: {e}")
    
    # 拼接报告
    header = f"""# 📊 每日早盘速递 · {TODAY}

> 生成时间：{datetime.now().strftime('%H:%M:%S')}  
> 用时：{time.time()-t0:.1f}s

---
"""
    content = header + '\n\n---\n\n'.join(sections)
    OUT_FILE.write_text(content)
    
    # 也更新一个固定链接
    latest = REPORT_DIR / 'morning_briefing_latest.md'
    if latest.exists(): latest.unlink()
    latest.write_text(content)
    
    print(f"\n✅ 完成! 总耗时 {time.time()-t0:.1f}s")
    print(f"📄 保存: {OUT_FILE}")
    return str(OUT_FILE)


if __name__ == '__main__':
    main()
