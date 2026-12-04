"""
gestion.py - simulador de ENTRADA y GESTION de la operacion sobre las mismas señales del bot.

Las señales (run_trend / momentum 48x3 ATR) no cambian. Lo que cambia es COMO se entra y COMO se gestiona la posicion,
para poder compararlo en igualdad de condiciones con backtest.py: mismos datos, mismos costes (cost_r), una operacion por moneda.

Reglas de la variante "base" = exactamente la del bot (entrada al cierre, stop inicial 3 ATR, trailing 3 ATR desde el extremo,
hueco = salida a la apertura). Cada variante cambia UNA cosa:

  entrada "pullback": en vez de entrar al cierre de la vela de la señal, se deja una orden limite a `pb` ATR a favor del retroceso
                      y se espera `wait` velas. Si no se llena, no hay operacion. El stop se mantiene en el nivel original,
                      asi que el riesgo por operacion baja (mejor relacion beneficio/riesgo si el retroceso llega).
  be_r              : cuando el extremo alcanza +be_r R, el stop sube a la entrada.
  tighten_at/k_tight: tras `tighten_at` ATR de beneficio el trailing se aprieta de 3 a `k_tight` ATR.
  partial_r/frac    : se cierra `frac` de la posicion al llegar a +partial_r R (el resto sigue con trailing).
  time_bars         : si tras `time_bars` velas el extremo no ha llegado a +time_min_r R, se sale a mercado (capital muerto).

Convenciones conservadoras: si en una vela caben stop y objetivo, gana el stop; el stop vigente es el fijado al cierre anterior.
"""
from dataclasses import dataclass

from strategy import cost_r


@dataclass(frozen=True)
class Cfg:
    name: str
    entry: str = "mercado"        # mercado | pullback
    pb: float = 1.0               # pullback: retroceso en ATR
    wait: int = 6                 # pullback: velas de espera
    keep_stop: bool = True        # pullback: mantener el stop original (True) o recalcularlo desde el relleno
    k_trail: float = 3.0
    tighten_at: float = 0.0       # ATR de beneficio a partir de los que se aprieta el trailing (0 = nunca)
    k_tight: float = 2.0
    be_r: float = 0.0             # 0 = sin break-even
    partial_r: float = 0.0        # 0 = sin parcial
    partial_frac: float = 0.5
    time_bars: int = 0            # 0 = sin salida por tiempo
    time_min_r: float = 0.5


def simulate(sg, o, h, l, c, atr, cfg, fee, slip, max_bars=600):
    """Devuelve dict(gross, net, bars, res, exit_idx, in_idx, entry, sl0) o None si la orden limite no se llena."""
    d, i, n = sg["dir"], sg["bar"], len(c)
    a0 = sg["atr"]
    kst = abs(sg["entry"] - sg["sl"]) / a0 if a0 > 0 else 3.0
    entry, stop, start = sg["entry"], sg["sl"], i
    prefilled_exit = None

    if cfg.entry == "pullback":
        lvl = sg["entry"] - d * cfg.pb * a0
        fill = None
        for j in range(i + 1, min(n - 1, i + cfg.wait) + 1):
            if (d == 1 and l[j] <= lvl) or (d == -1 and h[j] >= lvl):
                fill = (j, min(lvl, o[j]) if d == 1 else max(lvl, o[j]))
                break
        if fill is None:
            return None
        start, entry = fill
        stop = sg["sl"] if cfg.keep_stop else entry - d * kst * a0
        if (d == 1 and l[start] <= stop) or (d == -1 and h[start] >= stop):       # llenado y stop en la misma vela
            prefilled_exit = min(stop, o[start]) if d == 1 else max(stop, o[start])

    risk = abs(entry - stop)
    if risk <= 0:
        return None
    stop0 = stop
    cr = cost_r(entry, stop0, fee, slip)

    if prefilled_exit is not None:
        g = d * (prefilled_exit - entry) / risk
        return dict(gross=g, net=g - cr, bars=start - i, res="SL", exit_idx=start, in_idx=start, entry=entry, sl0=stop0)

    ext, rem, real, bars, moved, pdone = entry, 1.0, 0.0, 0, False, False
    end = min(n - 1, start + max_bars)
    res, j = "", start
    for j in range(start + 1, end + 1):
        hit = (d == 1 and l[j] <= stop) or (d == -1 and h[j] >= stop)
        if hit:
            px = min(stop, o[j]) if d == 1 else max(stop, o[j])
            real += rem * d * (px - entry) / risk
            rem = 0.0
            res = "TRAIL" if moved else "SL"
            break
        bars += 1
        if cfg.partial_r and not pdone:
            tgt = entry + d * cfg.partial_r * risk
            if (d == 1 and h[j] >= tgt) or (d == -1 and l[j] <= tgt):
                px = max(tgt, o[j]) if d == 1 else min(tgt, o[j])
                real += cfg.partial_frac * d * (px - entry) / risk
                rem -= cfg.partial_frac
                pdone = True
        ext = max(ext, h[j]) if d == 1 else min(ext, l[j])
        k = cfg.k_trail
        if cfg.tighten_at and d * (ext - entry) >= cfg.tighten_at * a0:
            k = cfg.k_tight
        new = ext - d * k * atr[j] if atr[j] == atr[j] else stop
        if cfg.be_r and d * (ext - entry) >= cfg.be_r * risk:
            new = max(new, entry) if d == 1 else min(new, entry)
        ns = max(stop, new) if d == 1 else min(stop, new)
        if ns != stop:
            moved, stop = True, ns
        if cfg.time_bars and bars >= cfg.time_bars and d * (ext - entry) < cfg.time_min_r * risk:
            real += rem * d * (c[j] - entry) / risk
            rem = 0.0
            res = "TIME"
            break
    if rem > 0:
        real += rem * d * (c[j] - entry) / risk
        res = "open" if j == n - 1 else "timeout"
    return dict(gross=real, net=real - cr, bars=j - i, res=res, exit_idx=j, in_idx=start, entry=entry, sl0=stop0)


# Variantes fijadas ANTES de mirar resultados (cada una cambia una sola cosa). No añadir mas tras ver los numeros.
# Nota: con stop inicial = 3 ATR = 1R, el trailing a 3 ATR ya lleva el stop a la entrada al llegar a +1R,
# asi que un break-even a +1R no cambiaria nada: por eso el BE se prueba antes (+0.5R).
VARIANTS = [
    Cfg("base (como el bot)"),
    Cfg("BE a +0.5R", be_r=0.5),
    Cfg("trailing 2 ATR tras +2 ATR", tighten_at=2.0, k_tight=2.0),
    Cfg("parcial 50% a +0.75R", partial_r=0.75, partial_frac=0.5),
    Cfg("salir a 12 velas si <+0.5R", time_bars=12, time_min_r=0.5),
    Cfg("pullback 1 ATR (espera 6)", entry="pullback", pb=1.0, wait=6),
    Cfg("pullback 1.5 ATR (espera 6)", entry="pullback", pb=1.5, wait=6),
    Cfg("pullback 1 ATR + BE +0.5R", entry="pullback", pb=1.0, wait=6, be_r=0.5),
]
