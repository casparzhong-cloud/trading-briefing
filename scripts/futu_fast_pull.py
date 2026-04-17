#!/usr/bin/env python3
"""
⚡ 超高性能版：超时保护 + 健康检查 + 自动重试 + 进度落盘

三层防卡机制：
1. connect_check() — 开学前先ping OpenD，挂了立刻报错不等待
2. retry_wrapper()   — 每个API失败自动重试2次，指数退避
3. alarm_timeout()   — 整体强制60s上限（signal.alarm），超时kill
"""
import json, os, sys, time, signal, functools
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeout
from futu import *

OUTPUT_DIR = '/tmp/futu_full_data'
os.makedirs(OUTPUT_DIR, exist_ok=True)

# ============ 全局配置 ============
MAX_TOTAL_SECONDS = 90       # 整体硬超时(秒)
CONNECT_TIMEOUT = 3           # TCP连接超时
RECV_TIMEOUT = 20             # API响应超时  
MAX_RETRIES = 2               # 每个API最大重试次数
RETRY_BACKOFF = 1.5           # 重试退避倍数

# ============ 超时保护（整体） ============
class TimeoutError(Exception):
    pass

def timeout_handler(signum, frame):
    raise TimeoutError(f"⚠️ 整体运行超过 {MAX_TOTAL_SECONDS}s，强制终止")

def start_global_timeout():
    """启动全局超时计时器"""
    signal.signal(signal.SIGALRM, timeout_handler)
    signal.alarm(MAX_TOTAL_SECONDS)

def stop_global_timeout():
    signal.alarm(0)

# ============ OpenD 健康检查 ============
def check_opend_alive(host='127.0.0.1', port=11111):
    """快速检测OpenD是否在线，避免在连接阶段卡死"""
    import socket
    t0 = time.time()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(CONNECT_TIMEOUT)
        result = sock.connect_ex((host, port))
        sock.close()
        elapsed = time.time() - t0
        if result == 0:
            print(f"  ✓ OpenD 在线 (ping {elapsed:.2f}s)")
            return True
        else:
            print(f"  ✗ OpenD 离线 (errno={result}, {elapsed:.2f}s)")
            return False
    except socket.timeout:
        print(f"  ✗ OpenD 无响应 (>{CONNECT_TIMEOUT}s)")
        return False
    except Exception as e:
        print(f"  ✗ 检测异常: {e}")
        return False

# ============ 自动重试装饰器 ============
def retry(max_retries=MAX_RETRIES, backoff=RETRY_BACKOFF):
    """API调用失败自动重试，带指数退避"""
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_error = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_error = e
                    if attempt < max_retries:
                        wait = backoff ** attempt
                        print(f"    ⚠️ {func.__name__} 第{attempt+1}次失败: {e}")
                        print(f"    ↻ {wait:.1f}s后重试...")
                        time.sleep(wait)
                    else:
                        print(f"    ✗ {func.__name__} 重试{max_retries}次均失败: {e}")
            raise last_error
        return wrapper
    return decorator

# ============ 上下文管理（复用连接） ============
class FutuContextManager:
    """统一管理OpenD连接，确保资源释放"""
    def __init__(self):
        self.trd_ctx = None
        
    def get_trd(self):
        if self.trd_ctx is None:
            self.trd_ctx = OpenSecTradeContext(host='127.0.0.1', port=11111)
        return self.trd_ctx
    
    def get_quote(self):
        ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
        ctx.set_connect_timeout(CONNECT_TIMEOUT)
        ctx.set_recv_timeout(RECV_TIMEOUT)
        return ctx
    
    def close(self):
        if self.trd_ctx:
            try:
                self.trd_ctx.close()
            except:
                pass
            self.trd_ctx = None

# ============ 数据拉取函数（全部带重试） ============
@retry()
def pull_orders(mgr):
    t = time.time()
    ctx = mgr.get_trd()
    ret, data = ctx.history_order_list_query(trd_env=TrdEnv.REAL)
    if ret == RET_OK:
        records = data.to_dict('records') if hasattr(data, 'to_dict') else list(data)
        with open(f'{OUTPUT_DIR}/orders.json', 'w') as f:
            json.dump(records, f, ensure_ascii=False, default=str)
        # 同时写进度文件
        _write_progress('orders', len(records), time.time()-t)
        return f"订单 {len(records)}条 ({time.time()-t:.1f}s)"
    raise Exception(f"API返回错误码: {ret}")

@retry()
def pull_fills(mgr):
    t = time.time()
    ctx = mgr.get_trd()
    ret, data = ctx.history_deal_list_query(trd_env=TrdEnv.REAL)
    if ret == RET_OK:
        records = data.to_dict('records') if hasattr(data, 'to_dict') else list(data)
        with open(f'{OUTPUT_DIR}/fills.json', 'w') as f:
            json.dump(records, f, ensure_ascii=False, default=str)
        _write_progress('fills', len(records), time.time()-t)
        return f"成交 {len(records)}条 ({time.time()-t:.1f}s)"
    raise Exception(f"API返回错误码: {ret}")

@retry()
def pull_cashflow(mgr):
    t = time.time()
    ctx = mgr.get_trd()
    # 先获取 acc_id (不需要 trd_env)
    ret_acc, acc_data = ctx.get_acc_list()
    acc_id = None
    if ret_acc == RET_OK and acc_data is not None and len(acc_data) > 0:
        row = acc_data.iloc[0] if hasattr(acc_data, 'iloc') else acc_data[0]
        acc_id = int(row['acc_id']) if hasattr(row, 'acc_id') else None
    
    kwargs = {'trd_env': TrdEnv.REAL}
    if acc_id:
        kwargs['acc_id'] = acc_id
    
    ret, data = ctx.get_acc_cash_flow(**kwargs)
    if ret == RET_OK:
        records = data.to_dict('records') if hasattr(data, 'to_dict') else list(data)
        with open(f'{OUTPUT_DIR}/cashflow.json', 'w') as f:
            json.dump(records, f, ensure_ascii=False, default=str)
        _write_progress('cashflow', len(records), time.time()-t)
        return f"流水 {len(records)}条 ({time.time()-t:.1f}s)"
    raise Exception(f"API返回错误码: {ret}")

@retry()
def pull_accounts(mgr):
    t = time.time()
    ctx = mgr.get_trd()
    ret, data = ctx.get_acc_list()
    if ret == RET_OK:
        records = data.to_dict('records') if hasattr(data, 'to_dict') else list(data)
        with open(f'{OUTPUT_DIR}/accounts.json', 'w') as f:
            json.dump(records, f, ensure_ascii=False, default=str)
        _write_progress('accounts', len(records), time.time()-t)
        return f"账户 {len(records)}个 ({time.time()-t:.1f}s)"
    raise Exception(f"API返回错误码: {ret}")

def pull_quotes(_mgr=None):
    """行情快照（独立连接）"""
    t = time.time()
    quote_ctx = None
    try:
        quote_ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
        
        codes = [
            'HK.00700', 'HK.03625', 'HK.09992', 'HK.06636', 'HK.02050',
            'US.SPY', 'US.QQQ', 'US.IWM',
        ]
        ret, snapshot = quote_ctx.get_market_snapshot(codes)
        result = []
        if ret == RET_OK:
            for _, row in snapshot.iterrows():
                result.append({
                    'code': row['code'],
                    'name': str(row.get('stock_name','')),
                    'price': round(row.get('last_price', 0), 3),
                    'change_pct': round(row.get('change_rate', 0) * 100, 2),
                })
        with open(f'{OUTPUT_DIR}/quotes.json', 'w') as f:
            json.dump(result, f, ensure_ascii=False, default=str)
        _write_progress('quotes', len(result), time.time()-t)
        return f"行情 {len(result)}只 ({time.time()-t:.1f}s)"
    finally:
        if quote_ctx:
            try: quote_ctx.close()
            except: pass

def pull_kline(_mgr=None):
    """K线数据（关键标的30日）"""
    t = time.time()
    quote_ctx = None
    try:
        quote_ctx = OpenQuoteContext(host='127.0.0.1', port=11111)
        
        targets = [('HK.00700','腾讯'), ('HK.03625','傅里叶'), 
                   ('HK.09992','MiniMax'), ('US.SPY','标普500'), ('US.QQQ','纳指100')]
        kline_data = {}
        for code, name in targets:
            ret, df, _page_key = quote_ctx.request_history_kline(
                code, start='2026-03-18', end='2026-04-17',
                ktype=KLType.K_DAY, max_count=None,
                fields=[KL_FIELD.ALL]
            )
            if ret == RET_OK and df is not None and len(df) > 0:
                close = df['close'].astype(float)
                kline_data[code] = {
                    'name': name, 'days': len(df),
                    'latest_close': round(float(close.iloc[-1]), 3),
                    'ma5': round(float(close.iloc[-5:].mean()), 2) if len(df) >= 5 else None,
                    'ma10': round(float(close.iloc[-10:].mean()), 2) if len(df) >= 10 else None,
                    'ma20': round(float(close.iloc[-20:].mean()), 2) if len(df) >= 20 else None,
                    'high_30d': round(float(df['high'].max()), 3),
                    'low_30d': round(float(df['low'].min()), 3),
                    'chg_30d': round((float(close.iloc[-1]) / float(close.iloc[0]) - 1) * 100, 2),
                }
        
        with open(f'{OUTPUT_DIR}/kline.json', 'w') as f:
            json.dump(kline_data, f, ensure_ascii=False, default=str)
        _write_progress('kline', len(kline_data), time.time()-t)
        return f"K线 {len(kline_data)}标的 ({time.time()-t:.1f}s)"
    finally:
        if quote_ctx:
            try: quote_ctx.close()
            except: pass

# ============ 进度追踪（落盘防丢） ============
PROGRESS_FILE = f'{OUTPUT_DIR}/progress.json'

def _write_progress(name, count, elapsed):
    """每完成一个任务就写进度文件，即使中断也能知道哪步完成的"""
    progress = {}
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE) as f:
                progress = json.load(f)
        except: pass
    progress[name] = {'count': count, 'elapsed_sec': round(elapsed, 2), 
                      'time': time.strftime('%H:%M:%S')}
    progress['_updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    with open(PROGRESS_FILE, 'w') as f:
        json.dump(progress, f, indent=2, ensure_ascii=False)

# ============ 主流程 ============
def main():
    total_start = time.time()
    
    print("=" * 55)
    print("  ⚡ 富途全量数据拉取 (超时保护版)")
    print(f"  全局超时: {MAX_TOTAL_SECONDS}s | 重试: {MAX_RETRIES}次 | 退避: {RETRY_BACKOFF}x")
    print("=" * 55)
    
    # 启动全局超时
    start_global_timeout()
    
    try:
        # Phase 1: 健康检查
        print("\n[Phase 1] OpenD 健康检查")
        if not check_opend_alive():
            print("\n❌ OpenD 未响应！请检查:")
            print("  1. FutuOpenD.app 是否已启动")
            print("  2. 终端执行: lsof -i :11111 确认端口监听")
            stop_global_timeout()
            sys.exit(1)
        
        # Phase 2: 交易数据
        print("\n[Phase 2] 交易数据拉取 (连接复用)")
        mgr = FutuContextManager()
        trade_tasks = [pull_orders, pull_fills, pull_cashflow, pull_accounts]
        trade_results = []
        for task in trade_tasks:
            try:
                r = task(mgr)
                trade_results.append(r)
                print(f"  ✓ {r}", flush=True)
            except Exception as e:
                trade_results.append(f"✗ {task.__name__}: {e}")
                print(f"  ✗ {task.__name__}: {str(e)[:60]}", flush=True)
                # 单个失败不影响其他任务
        mgr.close()
        
        # Phase 3: 行情数据（并行）
        print("\n[Phase 3] 行业数据拉取 (并行)")
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {
                pool.submit(pull_quotes): "quotes",
                pool.submit(pull_kline): "kline",
            }
            for future in as_completed(futures, timeout=30):
                name = futures[future]
                try:
                    r = future.result(timeout=15)
                    print(f"  ✓ {r}", flush=True)
                except FuturesTimeout:
                    print(f"  ✗ {name}: 超时", flush=True)
                except Exception as e:
                    print(f"  ✗ {name}: {e}", flush=True)
        
        # 汇总
        stop_global_timeout()
        total_time = time.time() - total_start
        
        print(f"\n{'='*55}")
        print(f"  ✅ 全部完成! 总耗时 {total_time:.1f}s")
        
        # 列出所有产出文件
        files = [(f, os.path.getsize(f'{OUTPUT_DIR}/{f}')) 
                 for f in sorted(os.listdir(OUTPUT_DIR)) if f.endswith('.json')]
        total_size = sum(s for _, s in files)
        for fname, size in files:
            print(f"     {fname:20s} {size/1024:>6.0f} KB")
        print(f"  ── 总计: {total_size/1024:.0f} KB ──")
        
        # 写最终进度
        with open(PROGRESS_FILE, 'w') as f:
            json.dump({
                'status': 'COMPLETE',
                'total_time_sec': round(total_time, 2),
                'files': dict(files),
                'finished_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            }, f, indent=2, ensure_ascii=False)
            
    except TimeoutError as e:
        stop_global_timeout()
        print(f"\n{'='*55}")
        print(f"  ⚠️  {e}")
        print(f"\n  已完成的进度已保存到: {PROGRESS_FILE}")
        print(f"  已保存的数据文件:")
        for f in sorted(os.listdir(OUTPUT_DIR)):
            if f != 'progress.json':
                print(f"    - {f}")
        print(f"\n  排查建议:")
        print(f"  1. 网络是否通畅? 试试: curl -s http://127.0.0.1:11111")
        print(f"  2. OpenD 是否繁忙? 重启 FutuOpenD.app 后再试")
        print(f"  3. 减少查询范围或拆分任务")
        sys.exit(2)
        
    except KeyboardInterrupt:
        stop_global_timeout()
        print(f"\n\n用户中断。已完成的数据保存在 {OUTPUT_DIR}/")
        sys.exit(130)

if __name__ == '__main__':
    main()
