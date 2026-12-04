# EXPERIMENTO2 · versión mejorada

Bot de momentum 4h para BingX (futuros USDT). **Por defecto solo registra operaciones en papel; no envía órdenes.**

## Estado honesto (con tus propios datos)
- Screener (240 configuraciones): ninguna con t >= 2 en test; correlación train→test del R medio = −0.04.
- La regla del bot (momentum 48 velas > 3 ATR, stop y trailing 3 ATR): train +0.099 R, test +0.022 R (t 0.56) en 2 años; en tu última
  corrida de `comparar_gestion.py` (540 días): test +0.098 R, t 1.29. **No es una ventaja demostrada.**
- Ninguna variante de gestión (break-even, parcial, trailing apretado, salida por tiempo, pullback) mejora la base en train y test a la vez.
- Las horas 12-20 UTC salen algo mejores, pero sin significación (3 de 20 combinaciones lo igualan por azar).
- Por eso las reglas de señal y salida **no se han tocado**: cambiarlas sin evidencia solo añade sobreajuste.
  Lo que se ha mejorado es la robustez, el control de riesgo y la medición.

## Arranque rápido
```
pip install -r requirements.txt
python bot.py                 # bucle: despierta en cada cierre de vela 4h (papel)
python bot.py --once          # un solo ciclo (prueba)
python bot.py --report        # estadísticas: cerradas, abiertas a mercado y cuánto falta para poder juzgar
```
Variables opcionales: `DATA_DIR` (carpeta del estado y del CSV; en Railway, un Volume como `/data`), `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_CHAT_ID`, `BINGX_BASE_URL`, `PAPER_MAX_SAME_DIR`. El `Procfile` ahora arranca `bot.py` (el modo papel sencillo);
`main.py` es el bot completo con modo real y sigue disponible (`python main.py`, con `DRY_RUN=true` por defecto).

## Flujo de trabajo recomendado
1. Deja `bot.py` en papel y **con todas las señales** (sin topes) para juntar datos nuevos lo antes posible.
2. `python bot.py --report` cuando quieras: ahora incluye las operaciones **abiertas valoradas a mercado**. Con trailing, las
   ganadoras siguen abiertas; mirar solo las cerradas sesga el resultado en contra.
3. Con 300+ cerradas: `python analiza_csv.py --file paper_trades.csv` (train/test, costes ×2, sin mejores monedas, LONG/SHORT, cuenta simulada).
4. `python analiza_horas.py --file paper_trades.csv` para ver si alguna franja horaria se sostiene con datos nuevos.
5. `python comparar_gestion.py --symbols 60 --days 540` para probar variantes de entrada/gestión (con tope por dirección).
6. Solo si todo pasa y tras semanas en papel: `DRY_RUN=false` en `main.py`, con `RISK_PCT` bajo (0.25-0.5) y `MAX_SAME_DIR=3`.

## Qué se ha añadido o corregido
| Cambio | Archivo |
|---|---|
| Informe con abiertas a mercado y R latente en los avisos de Telegram | `bot.py` |
| Tope de posiciones del mismo lado (las señales llegan en oleadas del mismo signo: 8-12 largos a la vez son una sola apuesta). Real: `MAX_SAME_DIR=3`; papel: 0 por defecto para juntar datos | `config.py`, `main.py`, `trader.py`, `bot.py --max-dir` |
| Simulador de entrada/gestión sobre las mismas señales, validado contra `backtest.simulate` (657 operaciones, 0 diferencias) | `gestion.py`, `comparar_gestion.py`, `selftest_gestion.py` |
| Análisis por hora con prueba honesta (elegir con train, medir en test, comparar con todas las combinaciones) | `analiza_horas.py` |
| Faltaba `requirements.txt`; los dos `.env.example` eran idénticos (ahora uno solo, `.env.example`) | raíz |
| `experimentos.py` importaba funciones que ya no existen (`load_data`, `run_qm`): movido a `obsoleto/` | `obsoleto/` |

## Qué NO cambia (y por qué)
Señal (momentum 48 × 3 ATR), stop inicial 3 ATR, trailing 3 ATR, costes (0.05 % + 0.03 % por lado) y una operación por moneda:
son la regla que el backtest, el papel y el real comparten. Si algún día cambias algo, cámbialo en `strategy.py` y vuelve a pasar
`backtest.py`, `analiza_csv.py` y papel con datos nuevos.

## Pruebas incluidas
- `python selftest.py`: el buscador no debe encontrar ventaja en ruido y sí en momentum inyectado.
- `python selftest_gestion.py`: el simulador de gestión reproduce exactamente al del bot.

*Esto es investigación, no asesoramiento financiero. Operar futuros con apalancamiento puede perder todo el capital.*
