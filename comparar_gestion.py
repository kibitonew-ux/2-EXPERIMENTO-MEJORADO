"""
comparar_gestion.py - compara COMO entrar y COMO gestionar la posicion con las mismas señales del bot (momentum 4h por defecto).

  python comparar_gestion.py                              # 4h · 60 monedas · 540 dias · todas las variantes de gestion.py
  python comparar_gestion.py --symbols 100 --days 730 --out gestion_trades.csv
  python analiza_csv.py --file gestion_trades.csv --variant "pullback 1 ATR (espera 6)"     # informe completo de una variante

Protocolo (igual que analiza_csv.py): el primer 60 % del periodo es TRAIN y el ultimo 40 % TEST. Lo que cuenta es el TEST, con t
agrupado por semana. Las variantes estan fijadas en gestion.py ANTES de mirar resultados; con N variantes cabe esperar por azar
alguna con t > 2 (el script lo calcula). Una variante solo merece pasar a papel si mejora a la base en TRAIN y TEST, con costes x2.

Ademas simula la CUENTA con topes reales: maximo de posiciones abiertas, maximo por direccion (las señales llegan en oleadas del
mismo lado: 8-12 largos a la vez son UNA sola apuesta repetida) y riesgo fijo por operacion; ante varias señales, entra la mas fuerte.
"""
import argparse
import csv
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import config
from analiza_csv import MS_DAY, stats
from backtest import pick_symbols
from bingx import BingX, to_df
from gestion import VARIANTS, simulate
from strategy import Params, cost_r, run_trend

CSV_COLS = ["tf", "variant", "min_score", "symbol", "dir", "score", "bar", "bar_time", "entry", "sl",
            "R_bruto", "R_neto", "velas", "resultado", "split_ms"]


def load(bx, tf, syms, days, warm):
    tfs = config.TF_SECONDS[tf]

    def fetch(s):
        try:
            df = to_df(bx.klines_hist(s, tf, int(days * 86400 / tfs) + warm), tfs * 1000)
            return s, (df if len(df) >= warm + 50 else None)
        except Exception:  # noqa
            return s, None
    with ThreadPoolExecutor(max_workers=config.WORKERS) as ex:
        return {s: df for s, df in ex.map(fetch, syms) if df is not None}


def portfolio(ev, tfms, max_open, max_dir, risk_pct):
    """ev: dicts t_in, t_out, R, dir, brk. Mas fuerte primero; topes totales y por direccion; interes compuesto."""
    if not ev:
        return dict(ret=0.0, dd=0.0, taken=0)
    ev = sorted(ev, key=lambda e: (e["t_in"], -e["brk"]))
    eq, peak, mdd, taken, op = 1.0, 1.0, 0.0, 0, []
    for e in ev:
        done = sorted(p for p in op if p[0] <= e["t_in"])
        for p in done:
            eq *= 1 + p[1]
            peak = max(peak, eq)
            mdd = min(mdd, eq / peak - 1)
        op = [p for p in op if p[0] > e["t_in"]]
        if len(op) >= max_open or sum(1 for p in op if p[2] == e["dir"]) >= max_dir:
            continue
        op.append((e["t_out"], risk_pct / 100.0 * e["R"], e["dir"]))
        taken += 1
    for p in sorted(op):
        eq *= 1 + p[1]
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    return dict(ret=eq - 1, dd=mdd, taken=taken)


def run(a, bx=None):
    bx = bx or BingX()
    tf = a.tf
    tfms = config.TF_SECONDS[tf] * 1000
    p = Params(**dict(config.STRATEGY))
    warm = max(p.warmup, 260)
    syms = pick_symbols(bx, a.symbols)
    t0 = time.time()
    data = load(bx, tf, syms, a.days, warm)
    print(f"{len(data)}/{len(syms)} monedas descargadas en {time.time() - t0:.0f}s · {tf} · {a.days} dias · "
          f"señal {p.name} {p.lookback} velas > {p.thr:g} ATR · fee {a.fee}%/lado + slip {a.slip}%/lado")
    if not data:
        sys.exit("Sin datos.")

    tmin = min(int(df["time"].iloc[warm]) for df in data.values())
    tmax = max(int(df["time"].iloc[-1]) for df in data.values())
    cut = tmin + a.split_frac * (tmax - tmin)
    sig = {s: run_trend(df, p) for s, df in data.items()}

    rows, csv_rows = [], []
    for v in VARIANTS:
        trades, ev = [], []
        for s, df in data.items():
            r = sig[s]
            o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
            tm = df["time"].values
            busy = -1
            for sg in r["signals"]:
                if sg["bar"] <= busy:
                    continue
                if cost_r(sg["entry"], sg["sl"], a.fee, a.slip) > a.max_cost_r:
                    continue
                x = simulate(sg, o, h, l, c, r["atr"], v, a.fee, a.slip, a.max_bars)
                if x is None:
                    continue                                  # orden limite no llenada: no hay operacion, la moneda sigue libre
                busy = x["exit_idx"]
                bt = int(tm[sg["bar"]])
                trades.append(dict(symbol=s, dir=sg["dir"], bar_time=bt, entry=x["entry"], sl=x["sl0"], gross=x["gross"],
                                   net=x["net"], velas=x["bars"], res=x["res"], bar=sg["bar"]))
                ev.append(dict(t_in=int(tm[x["in_idx"]]) + (tfms if v.entry == "mercado" else 0),
                               t_out=int(tm[x["exit_idx"]]) + tfms, R=x["net"], dir=sg["dir"], brk=sg["brk"], bar_time=bt))
        if not trades:
            continue
        g = pd.DataFrame(trades).rename(columns={"net": "R_neto", "gross": "R_bruto"})
        tr, te = g[g["bar_time"] < cut], g[g["bar_time"] >= cut]
        g2 = te.assign(R_neto=te["R_bruto"] - 2 * (te["R_bruto"] - te["R_neto"]))          # costes x2
        st_tr, st_te, st_2 = stats(tr, 7), stats(te, 7), stats(g2, 7)
        pf = portfolio([e for e in ev if e["bar_time"] >= cut], tfms, a.max_open, a.max_dir, a.risk)
        rows.append(dict(v=v.name, n_tr=st_tr["n"], r_tr=st_tr["avg"], n_te=st_te["n"], r_te=st_te["avg"], t_te=st_te["t"],
                         win=st_te["win"], pf=st_te["pf"], r2=st_2["avg"], velas=float(te["velas"].mean()) if len(te) else np.nan,
                         acc=pf["ret"] * 100, dd=pf["dd"] * 100, taken=pf["taken"]))
        for _, x in g.iterrows():
            csv_rows.append(["4h" if tf == "4h" else tf, v.name, 0, x["symbol"], int(x["dir"]), 0, int(x["bar"]), int(x["bar_time"]),
                             round(x["entry"], 8), round(x["sl"], 8), round(x["R_bruto"], 3), round(x["R_neto"], 3),
                             int(x["velas"]), x["res"], int(cut)])

    days_te = (tmax - cut) / MS_DAY
    print(f"\nTRAIN/TEST cortado en {pd.to_datetime(cut, unit='ms'):%Y-%m-%d} · TEST = {days_te:.0f} dias · "
          f"cuenta: riesgo {a.risk:g}%/op, max {a.max_open} abiertas, max {a.max_dir} por direccion")
    print(f"\n{'variante':<32}{'n_tr':>6}{'R_tr':>8} |{'n_te':>6}{'R_te':>8}{'t_te':>7}{'win%':>6}{'PF':>6}{'R x2cost':>9}{'velas':>7} |"
          f"{'cuenta%':>9}{'DD%':>7}{'tomadas':>8}")
    for r in rows:
        pf = "inf" if np.isinf(r["pf"]) else f"{r['pf']:.2f}"
        print(f"{r['v']:<32}{r['n_tr']:>6}{r['r_tr']:>8.3f} |{r['n_te']:>6}{r['r_te']:>8.3f}{r['t_te']:>7.2f}{r['win']:>6.0f}{pf:>6}"
              f"{r['r2']:>9.3f}{r['velas']:>7.1f} |{r['acc']:>9.1f}{r['dd']:>7.1f}{r['taken']:>8}")
    fp = len(rows) * 0.0228
    print(f"\n{len(rows)} variantes: por puro azar cabe esperar ~{fp:.2f} con t_te > 2 sin ventaja real "
          f"({100 * min(1, fp):.0f}% de que salga alguna).")
    print("Regla: una variante solo vale si mejora a la BASE a la vez en TRAIN y TEST, mantiene R>0 con costes x2 y t_te >= 2. "
          "Despues, papel con datos nuevos (bot.py) antes de tocar dinero real.")
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        w.writerows(csv_rows)
    print(f"Operaciones guardadas en {a.out}")
    return rows


def main(argv=None, bx=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="4h")
    ap.add_argument("--symbols", type=int, default=60)
    ap.add_argument("--days", type=int, default=540)
    ap.add_argument("--fee", type=float, default=config.FEE_PCT)
    ap.add_argument("--slip", type=float, default=config.SLIP_PCT)
    ap.add_argument("--max-cost-r", type=float, default=config.MAX_COST_R)
    ap.add_argument("--max-bars", type=int, default=600)
    ap.add_argument("--split-frac", type=float, default=0.6)
    ap.add_argument("--max-open", type=int, default=5)
    ap.add_argument("--max-dir", type=int, default=3, help="maximo de posiciones abiertas del mismo lado")
    ap.add_argument("--risk", type=float, default=0.5, help="% del equity por operacion")
    ap.add_argument("--out", default="gestion_trades.csv")
    return run(ap.parse_args(argv), bx)


if __name__ == "__main__":
    main()
