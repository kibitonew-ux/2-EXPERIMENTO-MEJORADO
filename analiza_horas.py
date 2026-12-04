"""
analiza_horas.py - ¿importa la HORA a la que entras? Con train/test, para no engañarte con el azar.

  python analiza_horas.py --file gestion_trades.csv --variant "base (como el bot)"
  python analiza_horas.py --file paper_trades.csv                      # operaciones cerradas en papel (todo es fuera de muestra)
  python analiza_horas.py --file gestion_trades.csv --variant "base (como el bot)" --tz UTC

Hora = hora a la que CIERRA la vela de la señal (que es cuando el bot entra), en UTC por defecto: en 4h son 6 franjas fijas
(00,04,08,12,16,20 UTC = 01,05,09,13,17,21 en invierno y 02,06,10,14,18,22 en verano, hora de Madrid).
Que hace:
  1) R neto medio por hora y por lado, en TRAIN y en TEST, con t agrupado por semana.
  2) ¿Se parecen las horas buenas de train a las de test? (correlacion de rangos; con 6 horas hay poca potencia).
  3) Prueba honesta: elegir las K mejores horas SOLO con train y medirlas en test. Se compara con las demas combinaciones
     posibles de K horas: si la elegida no destaca entre ellas, es azar.
"""
import argparse
import itertools
import math

import numpy as np
import pandas as pd

MS_DAY = 86_400_000
TF_MS = {"1h": 3600e3, "2h": 7200e3, "4h": 14400e3, "1d": 86400e3}


def tstat(g):
    r = g["R_neto"].to_numpy(float)
    n = len(r)
    if n < 30:
        return np.nan
    m = r.mean()
    blk = g["bar_time"].to_numpy() // (7 * MS_DAY)
    s = pd.Series(r - m).groupby(blk).sum()
    se = math.sqrt(float((s ** 2).sum())) / n
    return m / se if se > 0 else np.nan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--variant", default="")
    ap.add_argument("--tf", default="")
    ap.add_argument("--tz", default="UTC", help="UTC (recomendado: 6 franjas fijas en 4h) o p. ej. Europe/Madrid (el cambio de hora duplica las franjas)")
    ap.add_argument("--split-frac", type=float, default=0.6)
    ap.add_argument("--k", type=int, default=3, help="horas a elegir con train")
    a = ap.parse_args()

    df = pd.read_csv(a.file)
    if a.variant:
        df = df[df["variant"] == a.variant]
    if a.tf:
        df = df[df["tf"] == a.tf]
    if df.empty:
        raise SystemExit("Sin datos con ese filtro.")
    if df["variant"].nunique() > 1:
        raise SystemExit("Hay varias variantes en el CSV: usa --variant con una (las operaciones se repiten entre variantes).")
    tfms = TF_MS.get(str(df["tf"].iloc[0]), 14400e3)
    close_ms = df["bar_time"].astype("int64") + int(tfms)
    t = pd.to_datetime(close_ms, unit="ms", utc=True)
    try:
        t = t.dt.tz_convert(a.tz)
    except Exception:  # noqa
        t = t.dt.tz_convert("UTC") + pd.Timedelta(hours=1)
        a.tz = "UTC+1 (fijo)"
    df = df.assign(hour=t.dt.hour.values)

    if "split_ms" in df.columns and df["split_ms"].fillna(0).iloc[0] > 0:
        cut = float(df["split_ms"].iloc[0])
    else:
        lo, hi = df["bar_time"].min(), df["bar_time"].max()
        cut = lo + a.split_frac * (hi - lo)
    tr, te = df[df["bar_time"] < cut], df[df["bar_time"] >= cut]
    print(f"{len(df)} operaciones · TRAIN {len(tr)} / TEST {len(te)} · corte {pd.to_datetime(cut, unit='ms'):%Y-%m-%d} · "
          f"hora = cierre de la vela de la señal, zona {a.tz}")
    print(f"R neto medio: train {tr['R_neto'].mean():+.3f} · test {te['R_neto'].mean():+.3f} (t test {tstat(te):.2f})")

    hours = [int(h) for h in sorted(df["hour"].unique())]
    print(f"\n{'hora':>5} | {'n_tr':>5}{'R_tr':>8} | {'n_te':>5}{'R_te':>8}{'t_te':>7}{'win%':>6} |  LONG tr/te        SHORT tr/te")
    rows = {}
    for h in hours:
        a_, b_ = tr[tr["hour"] == h], te[te["hour"] == h]
        rows[h] = (a_["R_neto"].mean(), b_["R_neto"].mean())

        def side(g, d):
            x = g[g["dir"] == d]["R_neto"]
            return f"{x.mean():+.2f}({len(x)})" if len(x) else "  —  "
        print(f"{h:>4}h | {len(a_):>5}{a_['R_neto'].mean():>8.3f} | {len(b_):>5}{b_['R_neto'].mean():>8.3f}{tstat(b_):>7.2f}"
              f"{100 * (b_['R_neto'] > 0).mean():>6.0f} |  {side(a_, 1)}/{side(b_, 1)}   {side(a_, -1)}/{side(b_, -1)}")

    x = np.array([rows[h][0] for h in hours]); y = np.array([rows[h][1] for h in hours])
    rx, ry = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()
    rho = float(np.corrcoef(rx, ry)[0, 1]) if len(hours) > 2 else float("nan")
    print(f"\nCorrelacion de rangos hora a hora train vs test: {rho:+.2f}  (1 = mismas horas buenas; 0 = ninguna relacion; "
          f"con {len(hours)} horas solo |rho| > ~0.8 seria llamativo)")

    k = min(a.k, len(hours))
    best = sorted(hours, key=lambda h: -rows[h][0])[:k]
    sel = te[te["hour"].isin(best)]
    print(f"\nPRUEBA HONESTA: las {k} mejores horas segun TRAIN = {best}")
    print(f"  en TEST: n={len(sel)} R neto {sel['R_neto'].mean():+.3f} (t {tstat(sel):.2f})  vs  todas las horas: "
          f"n={len(te)} R neto {te['R_neto'].mean():+.3f}")
    allc = []
    for comb in itertools.combinations(hours, k):
        g = te[te["hour"].isin(comb)]
        allc.append(g["R_neto"].mean())
    better = sum(1 for v in allc if v >= sel["R_neto"].mean())
    print(f"  de las {len(allc)} combinaciones posibles de {k} horas, {better} lo hacen igual o mejor en test "
          f"-> {'la eleccion de train NO destaca: parece azar' if better > 0.05 * len(allc) else 'la eleccion de train destaca (es UN solo test: confirmalo con datos nuevos)'}")
    print("\nLectura: con t_te < 2 en cada hora y sin persistencia train->test, no hay horario demostrado. "
          "Si cambia entre train y test es el regimen del mercado (cuando se movia BTC), no el reloj.")


if __name__ == "__main__":
    main()
