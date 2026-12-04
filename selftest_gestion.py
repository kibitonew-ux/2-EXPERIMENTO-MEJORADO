"""Prueba de mecanica con datos sinteticos: 1) la variante base == backtest.simulate  2) ruido: ~0 antes de costes  3) funciona de punta a punta"""
import sys, time, io, contextlib
import numpy as np
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from strategy import Params, run_trend, cost_r
from backtest import simulate as bt_sim
from gestion import Cfg, simulate, VARIANTS
import comparar_gestion as cg
from bingx import to_df

class Fake:
    def __init__(s, n_sym=20, bars=3600, phi=0.0, seed=3): s.n_sym, s.bars, s.phi, s.rng = n_sym, bars, phi, np.random.default_rng(seed)
    def contracts(s): return [{"symbol": f"S{i:02d}-USDT", "status": 1} for i in range(s.n_sym)]
    def tickers(s): return [{"symbol": f"S{i:02d}-USDT", "quoteVolume": 1e9} for i in range(s.n_sym)]
    def klines_hist(s, symbol, interval, total):
        rng, n, tf = s.rng, s.bars, 4*3600*1000
        lv = np.zeros(n)
        for i in range(1, n): lv[i] = 0.97*lv[i-1] + 0.15*rng.standard_normal()
        sig = 0.012*np.exp(lv); r = np.zeros(n)
        for i in range(1, n): r[i] = s.phi*r[i-1] + sig[i]*rng.standard_normal()
        o = np.empty(n); c = np.empty(n); px = 100.0
        for i in range(n): o[i] = px; c[i] = px*np.exp(r[i]); px = c[i]
        h = np.maximum(o, c)*np.exp(np.abs(rng.standard_normal(n))*0.4*sig); l = np.minimum(o, c)*np.exp(-np.abs(rng.standard_normal(n))*0.4*sig)
        t0 = int(time.time()*1000) - (n+2)*tf; t0 -= t0 % tf
        return [dict(time=t0+i*tf, open=o[i], high=h[i], low=l[i], close=c[i], volume=1.0) for i in range(n)]

# 1) equivalencia con el simulador del bot
bx = Fake(8, 3000, 0.0, 5)
p = Params(**dict(config.STRATEGY)); base = VARIANTS[0]
diff = cnt = 0
for s in [x["symbol"] for x in bx.contracts()]:
    df = to_df(bx.klines_hist(s, "4h", 3000), 4*3600*1000)
    o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
    r = run_trend(df, p)
    busy = -1
    for sg in r["signals"]:
        if sg["bar"] <= busy: continue
        g1, n1, nb1, res1, j1 = bt_sim(sg, o, h, l, c, r["atr"], 600, 0.05, 0.03)
        x = simulate(sg, o, h, l, c, r["atr"], base, 0.05, 0.03, 600)
        busy = j1; cnt += 1
        if abs(g1 - x["gross"]) > 1e-9 or abs(n1 - x["net"]) > 1e-9 or nb1 != x["bars"]: diff += 1
print(f"1) equivalencia base vs backtest.simulate: {cnt} operaciones, {diff} diferencias")

# 2/3) de punta a punta con ruido y con momentum inyectado
for name, phi in (("RUIDO", 0.0), ("MOMENTUM phi=0.25", 0.25)):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cg.main(["--symbols", "20", "--days", "560", "--out", "selftest_gestion_tmp.csv"], bx=Fake(20, 3600, phi, 11))
    print(f"\n--- {name} ---")
    print("\n".join(buf.getvalue().splitlines()[2:16]))
