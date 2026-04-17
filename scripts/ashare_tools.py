#!/usr/bin/env python3
"""
A股数据一键查询工具库
=======================

基于 AKShare + pywencai 的常用查询封装

用法:
    # 1. 北向资金流向
    python ashare_tools.py northbound
    python ashare_tools.py northbound --individual  # 个股北向
    
    # 2. 龙虎榜
    python ashare_tools.py lhb                      # 最近5日
    python ashare_tools.py lhb --days 10
    
    # 3. 机构重仓股
    python ashare_tools.py institute
    
    # 4. 融资融券
    python ashare_tools.py margin
    
    # 5. 涨停板
    python ashare_tools.py limit-up
    
    # 6. 自然语言选股 (i问财)
    python ashare_tools.py wencai "北向连续3日净流入 PE<30 ROE>15"
    
    # 7. 个股快速扫描
    python ashare_tools.py stock 600519             # 贵州茅台
    
    # 8. 宏观数据速报
    python ashare_tools.py macro
"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

try:
    import akshare as ak
    import pandas as pd
except ImportError:
    print("缺少 akshare，运行: pip install akshare pandas")
    sys.exit(1)

CACHE_DIR = Path.home() / '.workbuddy' / 'cache' / 'ashare'
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# ============ 工具函数 ============
def print_header(title):
    print(f"\n{'='*65}")
    print(f"  {title}")
    print('='*65)

def fmt_num(n, unit='亿'):
    try:
        if unit == '亿': return f"{n/1e8:+,.2f}亿"
        if unit == '万': return f"{n/1e4:+,.0f}万"
        return f"{n:+,.0f}"
    except: return str(n)

def save_df(df, name):
    if df is not None and len(df) > 0:
        out = CACHE_DIR / f'{name}_{datetime.now().strftime("%Y%m%d")}.csv'
        df.to_csv(out, index=False, encoding='utf-8-sig')
        return out
    return None

# ============ 1. 北向资金 ============
def cmd_northbound(args):
    print_header("🇨🇳 北向资金流向（外资动向）")
    try:
        # 当日汇总 (官方数据，2024年后唯一可用接口)
        print("\n📊 当日资金流向汇总:")
        df_sum = ak.stock_hsgt_fund_flow_summary_em()
        if df_sum is not None and len(df_sum) > 0:
            print(df_sum.to_string(index=False))
        
        # 北向持股 TOP 20
        print(f"\n\n📈 北向持股 TOP 20（按持股数量排序）:")
        df = ak.stock_hsgt_hold_stock_em(market="北向", indicator="今日排行")
        cols_to_show = [c for c in ['序号','代码','名称','今日收盘价','今日涨跌幅','今日持股-股数','今日持股-市值','今日持股-占流通股比','今日持股-占总股本比'] if c in df.columns]
        print(df[cols_to_show].head(20).to_string(index=False))
        save_df(df, 'northbound_hold')
        
    except Exception as e:
        print(f"❌ 失败: {e}")
        print("\n说明：2024年8月起港交所限制了北向资金实时公开数据。")
        print("当前可用指标：持股市值排行 + 当日成交净买额汇总。")

# ============ 2. 龙虎榜 ============
def cmd_lhb(args):
    print_header(f"📈 龙虎榜（最近{args.days}日）")
    end_date = datetime.now().strftime('%Y%m%d')
    start_date = (datetime.now() - timedelta(days=args.days)).strftime('%Y%m%d')
    try:
        df = ak.stock_lhb_detail_em(start_date=start_date, end_date=end_date)
        if len(df) == 0:
            print("  暂无数据")
            return
        # 按上榜原因和买入金额排序
        print(f"\n共 {len(df)} 条上榜记录，按净买额排序 TOP 15:")
        cols = ['上榜日', '代码', '名称', '涨跌幅', '换手率', '龙虎榜净买额', '龙虎榜买入额', '龙虎榜卖出额', '上榜原因']
        available = [c for c in cols if c in df.columns]
        # 按净买额降序
        if '龙虎榜净买额' in df.columns:
            df = df.sort_values('龙虎榜净买额', ascending=False)
        print(df[available].head(15).to_string(index=False))
        save_df(df, 'lhb')
    except Exception as e:
        print(f"❌ 失败: {e}")

# ============ 3. 机构重仓股 ============
def cmd_institute(args):
    print_header("🏦 机构重仓股（基金持仓）")
    try:
        # 机构持仓明细
        df = ak.stock_institute_hold(symbol="20252")  # 2025 Q2
        print(f"\n2025年中报机构持仓 TOP 20:")
        print(df.head(20).to_string(index=False))
        save_df(df, 'institute_hold')
    except Exception as e:
        # 换个角度：基金重仓
        try:
            df = ak.fund_portfolio_hold_em(symbol="000001", date="2025")
            print(f"\n基金持仓数据:")
            print(df.head(20).to_string(index=False))
        except Exception as e2:
            print(f"❌ 失败: {e} / {e2}")

# ============ 4. 融资融券 ============
def cmd_margin(args):
    print_header("💰 融资融券（杠杆水平）")
    try:
        df_sh = ak.stock_margin_sse()
        df_sz = ak.stock_margin_szse(date=datetime.now().strftime('%Y%m%d'))
        
        print("\n沪市融资融券（最近10日）:")
        print(df_sh.tail(10).to_string(index=False))
        
        print(f"\n深市融资融券（当日）:")
        print(df_sz.head(5).to_string(index=False))
        save_df(df_sh, 'margin_sse')
    except Exception as e:
        print(f"❌ 失败: {e}")

# ============ 5. 涨停板 ============
def cmd_limit_up(args):
    print_header("🔥 涨停板复盘（昨日）")
    try:
        yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y%m%d')
        df = ak.stock_zt_pool_em(date=yesterday)
        if df is None or len(df) == 0:
            yesterday = (datetime.now() - timedelta(days=2)).strftime('%Y%m%d')
            df = ak.stock_zt_pool_em(date=yesterday)
        
        print(f"\n{yesterday} 涨停共 {len(df)} 只:")
        cols = ['代码','名称','涨跌幅','成交额','流通市值','换手率','连板数','封板资金','首次封板时间','所属行业']
        avail = [c for c in cols if c in df.columns]
        # 按连板数 + 封板资金
        if '连板数' in df.columns:
            df = df.sort_values(['连板数','封板资金'], ascending=False)
        print(df[avail].head(20).to_string(index=False))
        save_df(df, 'limit_up')
    except Exception as e:
        print(f"❌ 失败: {e}")

# ============ 6. 自然语言选股 ============
def cmd_wencai(args):
    print_header(f"🤖 i问财查询: {args.query}")
    try:
        import pywencai
        df = pywencai.get(query=args.query, loop=True)
        if df is None or len(df) == 0:
            print("  无结果")
            return
        print(f"\n共 {len(df)} 只股票:")
        # 只显示前20列避免刷屏
        show_cols = df.columns[:12].tolist()
        print(df[show_cols].head(30).to_string(index=False))
        save_df(df, 'wencai')
    except Exception as e:
        print(f"❌ 失败: {e}")
        print("提示：i问财偶尔会反爬，可以换个查询措辞重试")

# ============ 7. 个股扫描 ============
def cmd_stock(args):
    code = args.code
    print_header(f"📊 个股快速扫描: {code}")
    
    # 加交易所后缀
    if not '.' in code:
        if code.startswith('6'):
            full_code = f"{code}.SH"
        elif code.startswith(('0','3')):
            full_code = f"{code}.SZ"
        else:
            full_code = code
    else:
        full_code = code
    
    try:
        # 实时行情
        df = ak.stock_zh_a_spot_em()
        row = df[df['代码'] == code]
        if len(row) > 0:
            r = row.iloc[0]
            print(f"\n💹 {r['名称']} ({code})")
            print(f"   最新价: {r['最新价']}  涨跌: {r['涨跌幅']:+.2f}%  成交额: {r['成交额']/1e8:.2f}亿")
            print(f"   换手率: {r['换手率']}%  市盈率: {r.get('市盈率-动态','N/A')}")
            print(f"   市净率: {r.get('市净率','N/A')}  总市值: {r.get('总市值',0)/1e8:.1f}亿")
    except Exception as e:
        print(f"❌ 行情获取失败: {e}")
    
    # 研报
    try:
        print(f"\n📄 机构研报 TOP 5:")
        rep = ak.stock_research_report_em(symbol=code)
        for _, r in rep.head(5).iterrows():
            print(f"   [{r.get('日期','')}] {r.get('机构','')[:15]} - {r.get('报告名称','')[:50]}")
    except Exception as e:
        print(f"   (研报获取失败: {e})")
    
    # 北向持股
    try:
        print(f"\n🇨🇳 北向资金持股:")
        nb = ak.stock_hsgt_individual_em(stock=code)
        print(nb.head(10).to_string(index=False))
    except Exception as e:
        print(f"   (北向数据失败)")

# ============ 8. 宏观数据 ============
def cmd_macro(args):
    print_header("🌐 宏观数据速报")
    try:
        print("\n📊 PMI（制造业采购经理指数）最近12月:")
        pmi = ak.macro_china_pmi()
        # 按日期升序取最新
        date_col = [c for c in pmi.columns if '日期' in c or '月份' in c or 'date' in c.lower()]
        if date_col:
            pmi = pmi.sort_values(date_col[0], ascending=True)
        print(pmi.tail(12).to_string(index=False))
    except Exception as e:
        print(f"  PMI 失败: {e}")
    
    try:
        print("\n📊 CPI（居民消费价格指数）最近12月:")
        cpi = ak.macro_china_cpi_yearly()
        # 已经是升序
        print(cpi.tail(12).to_string(index=False))
    except Exception as e:
        print(f"  CPI 失败: {e}")
    
    try:
        print("\n📊 LPR（贷款市场报价利率）最近6次:")
        lpr = ak.macro_china_lpr()
        print(lpr.tail(6).to_string(index=False))
    except Exception as e:
        print(f"  LPR 失败: {e}")
    
    try:
        print("\n📊 M2（广义货币供应量）最近12月:")
        m2 = ak.macro_china_supply_of_money()
        # 按时间升序
        m2 = m2.sort_values('统计时间', ascending=True)
        cols = ['统计时间','货币和准货币（广义货币M2）','货币和准货币（广义货币M2）同比增长','货币(狭义货币M1)','货币(狭义货币M1)同比增长']
        avail = [c for c in cols if c in m2.columns]
        print(m2[avail].tail(12).to_string(index=False))
    except Exception as e:
        print(f"  M2 失败: {e}")


def main():
    parser = argparse.ArgumentParser(description='A股数据一键查询')
    sp = parser.add_subparsers(dest='cmd', required=True)
    
    p_nb = sp.add_parser('northbound', aliases=['nb','北向'], help='北向资金')
    p_nb.add_argument('--individual', action='store_true', help='查看个股北向')
    
    p_lhb = sp.add_parser('lhb', help='龙虎榜')
    p_lhb.add_argument('--days', type=int, default=5)
    
    sp.add_parser('institute', help='机构重仓股')
    sp.add_parser('margin', help='融资融券')
    sp.add_parser('limit-up', aliases=['zt','涨停'], help='涨停板复盘')
    sp.add_parser('macro', help='宏观数据')
    
    p_wc = sp.add_parser('wencai', aliases=['ask'], help='i问财自然语言查询')
    p_wc.add_argument('query')
    
    p_st = sp.add_parser('stock', help='个股扫描')
    p_st.add_argument('code')
    
    args = parser.parse_args()
    cmd_name = args.cmd.replace('-','_')
    # 处理别名
    aliases = {'nb':'northbound','北向':'northbound','zt':'limit_up','涨停':'limit_up','ask':'wencai'}
    cmd_name = aliases.get(cmd_name, cmd_name)
    globals()[f'cmd_{cmd_name}'](args)


if __name__ == '__main__':
    main()
