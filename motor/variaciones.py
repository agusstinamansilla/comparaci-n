"""Variaciones por período como las muestra Yahoo Finance (1 d, 5 d, 1 m, 6 m, ACU, 1 a, 5 a, Todos).

Se calculan sobre el precio de cierre ajustado por splits pero NO por dividendos, igual que el
gráfico de Yahoo. Los datos se piden en el momento; si Yahoo no responde se usan los guardados.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .fuentes import FuenteNoDisponible

LISTA = "data/lista_variaciones.json"
PERIODOS = ["1 d", "5 d", "1 m", "6 m", "ACU", "1 a", "5 a", "Todos"]


def limpiar(df: pd.DataFrame | None) -> pd.DataFrame:
    """Deja fecha ascendente, sin huecos ni fechas repetidas."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["cierre", "volumen"])
    df = df.dropna(subset=["cierre"])
    df = df[df["cierre"] > 0].sort_index()
    return df[~df.index.duplicated(keep="last")]


def calcular(df: pd.DataFrame) -> dict | None:
    """Una fila de la tabla a partir de la historia diaria (columnas cierre y volumen)."""
    df = limpiar(df)
    if len(df) < 2:
        return None
    c = df["cierre"]
    hoy, ultimo = c.index[-1], float(c.iloc[-1])

    def hasta(fecha: pd.Timestamp) -> float | None:
        previos = c[c.index <= fecha]  # último cierre disponible a esa fecha
        return float(previos.iloc[-1]) if len(previos) else None

    bases = {
        "1 d": float(c.iloc[-2]),
        "5 d": float(c.iloc[-6]) if len(c) >= 6 else None,
        "1 m": hasta(hoy - pd.DateOffset(months=1)),
        "6 m": hasta(hoy - pd.DateOffset(months=6)),
        "ACU": hasta(pd.Timestamp(hoy.year - 1, 12, 31)),
        "1 a": hasta(hoy - pd.DateOffset(years=1)),
        "5 a": hasta(hoy - pd.DateOffset(years=5)),
        "Todos": float(c.iloc[0]),
    }
    vol = df["volumen"].iloc[-1]
    return {
        "Precio": ultimo,
        **{k: None if b is None else (ultimo / b - 1) * 100 for k, b in bases.items()},
        "Media 50": float(c.iloc[-50:].mean()) if len(c) >= 50 else None,
        "Media 200": float(c.iloc[-200:].mean()) if len(c) >= 200 else None,
        "Cierre anterior": float(c.iloc[-2]),
        "Volumen": None if pd.isna(vol) else float(vol),
        "Fecha": hoy.date(),
    }


def bajar_historias(tickers: list[str]) -> dict[str, pd.DataFrame]:
    """Historia diaria completa de varios tickers en un solo pedido. Los que fallan no aparecen."""
    import yfinance as yf

    crudo = yf.download(tickers, period="max", auto_adjust=False, progress=False, group_by="ticker", threads=True)
    if crudo is None or crudo.empty:
        raise FuenteNoDisponible("Yahoo no devolvió datos.")
    salida = {}
    for t in tickers:
        if isinstance(crudo.columns, pd.MultiIndex):
            if t not in crudo.columns.get_level_values(0):
                continue
            d = crudo[t]
        else:
            d = crudo
        df = pd.DataFrame({"cierre": d["Close"], "volumen": d["Volume"]})
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df = limpiar(df)
        if len(df) >= 2:
            salida[t] = df
    if not salida:
        raise FuenteNoDisponible("Yahoo no devolvió datos para ninguno de los tickers.")
    return salida


def _proximo_balance(ticker: str):
    import yfinance as yf

    try:
        fechas = (yf.Ticker(ticker).calendar or {}).get("Earnings Date") or []
        fechas = [pd.Timestamp(f).date() for f in (fechas if isinstance(fechas, (list, tuple)) else [fechas])]
        futuras = [f for f in fechas if f >= pd.Timestamp.today().date()]
        return min(futuras) if futuras else None
    except Exception:  # noqa: BLE001 - los ETFs no tienen balance; si falla, queda vacío
        return None


def proximos_balances(tickers: list[str]) -> dict:
    with ThreadPoolExecutor(max_workers=4) as ex:
        return dict(zip(tickers, ex.map(_proximo_balance, tickers)))


def leer_lista(alm, version: str) -> list[str] | None:
    t = alm.leer_texto(LISTA, version)
    return json.loads(t) if t else None


def lista_a_texto(tickers: list[str]) -> str:
    return json.dumps(tickers, ensure_ascii=False, indent=2) + "\n"
