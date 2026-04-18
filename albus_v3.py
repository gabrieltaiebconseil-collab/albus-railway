"""
ALBUS v3.1 — Global Market Scanner & Adaptive Swing Trader
============================================================
Scanne 267+ actifs sur tous les marchés mondiaux toutes les 15 min.

DÉTECTION D'ENTRÉE (5 signaux combinés):
  1. Bollinger Squeeze Breakout — compression → explosion
  2. Momentum Breakout — EMA cross + MACD histogram croissant
  3. Volume Accumulation — volume croissant sur bougies vertes + OBV
  4. RSI Divergence & Rebond — sortie d'oversold ou cross 50
  5. Résistance Breakout — cassure du plus haut 20 bougies

DÉTECTION DE SORTIE (Chandelier Exit Adaptatif):
  - Trailing stop ATR adaptatif (large au début, serré en profit)
  - Parabolic SAR comme confirmation
  - Détection de distribution (volume en baisse sur prix en hausse)
  - PAS de Take-Profit fixe — on laisse courir les gains
  - Stop-loss initial 2.5x ATR (ne bouge jamais vers le bas)

SÉCURITÉ:
  - Max loss par trade: -8% (avec levier)
  - Max loss quotidien: -5% du capital
  - Pause 2h après 3 pertes consécutives
  - Cooldown 24h par actif après fermeture

Usage:
    python3 albus_v3.py              # Boucle continue (15 min)
    python3 albus_v3.py --once       # Un seul cycle
    python3 albus_v3.py --reset      # Reset le capital à 10000€
    python3 albus_v3.py --scan       # Scan seul (pas de trading)

Prérequis:
    pip install supabase yfinance pandas numpy
"""

import os
import sys
import json
import time
import traceback
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List, Tuple
from collections import Counter

# ═══════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://jkcmmpjbosvucigsdcba.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImprY21tcGpib3N2dWNpZ3NkY2JhIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzU0MjUxMzMsImV4cCI6MjA5MTAwMTEzM30.qMLjBhNQK614SN_JXpTzR6TCwWlUrCgI5noDY0OfHzY")

# ─── Paramètres de trading ──────────────────────────────────────
CYCLE_INTERVAL = 900         # 15 minutes entre chaque scan
INITIAL_CAPITAL = 10000.0    # Capital de départ
MAX_OPEN_TRADES = 12         # Max 12 positions simultanées
MAX_NEW_PER_CYCLE = 3        # Max 3 nouvelles positions par cycle
MAX_TRADES_PER_DAY = 20      # Max 20 trades ouverts par jour
RISK_PER_TRADE = 0.05        # 5% du capital par trade
MAX_EXPOSURE_PCT = 0.70      # Max 70% du capital exposé
MIN_SWING_PCT = 3.0          # Minimum +3% de swing pour entrer
MAX_LOSS_PER_TRADE = -8.0    # Max loss par trade: -8% (avec levier)
MAX_DAILY_LOSS_PCT = 0.05    # Max loss quotidien: 5% du capital
COOLDOWN_HOURS = 24          # Cooldown 24h après fermeture d'un actif
CONSECUTIVE_LOSS_PAUSE = 3   # Pause après 3 pertes consécutives
PAUSE_DURATION = 7200        # Pause de 2h (en secondes)
MIN_ENTRY_SCORE = 35         # Score minimum pour entrer (calibré par backtest)
MIN_ACTIVE_SIGNALS = 2       # Au moins 2 signaux actifs sur 5

# ─── Levier maximum par classe d'actif ──────────────────────────
LEVERAGE_BY_CLASS = {
    "us_stock":    4,
    "eu_stock":    5,
    "asia_stock":  5,
    "crypto":      20,
    "forex":       30,
    "commodity":   10,
    "index":       10,
    "etf":         4,
}

# ═══════════════════════════════════════════════════════════════════
# UNIVERS — 267+ ACTIFS SUR TOUS LES MARCHÉS
# ═══════════════════════════════════════════════════════════════════

US_STOCKS = [
    "AAPL","MSFT","GOOGL","AMZN","NVDA","META","TSLA","BRK-B","JPM","V",
    "UNH","XOM","JNJ","WMT","MA","PG","HD","CVX","MRK","ABBV",
    "LLY","PEP","KO","COST","AVGO","TMO","MCD","CSCO","ACN","ABT",
    "DHR","CRM","ADBE","TXN","NFLX","AMD","INTC","QCOM","AMGN","PM",
    "CMCSA","NEE","HON","UPS","LOW","RTX","BA","CAT","GE","DE",
    "GS","MS","BLK","SCHW","AXP","USB","PNC","TFC","C","BAC",
    "F","GM","RIVN","LCID","NIO","PLTR","SOFI","HOOD","COIN","MARA",
    "RIOT","SQ","PYPL","SHOP","SNOW","DDOG","NET","CRWD","ZS","PANW",
    "SMCI","ARM","MRVL","MU","LRCX","AMAT","KLAC","ON","ENPH","FSLR",
    "LI","XPEV","BABA","JD","PDD","BILI","SE","GRAB","MELI",
]

EU_STOCKS = [
    "ASML","MC.PA","SAP","SIE.DE","NESN.SW","ROG.SW","NOVN.SW","AZN.L","SHEL.L","HSBA.L",
    "BP.L","GSK.L","RIO.L","BHP.L","OR.PA","TTE.PA","SAN.PA","BNP.PA","AI.PA",
    "DTE.DE","ALV.DE","BAS.DE","BMW.DE","VOW3.DE","MBG.DE","IFX.DE","ADS.DE",
    "NOVO-B.CO","MAERSK-B.CO","CARL-B.CO",
    "EQNR.OL","DNB.OL",
    "ERIC-B.ST","VOLV-B.ST","ABB.ST",
]

ASIA_STOCKS = [
    "9984.T","7203.T","6758.T","6861.T","8306.T","9432.T","6501.T",
    "005930.KS","000660.KS","035420.KS",
    "2330.TW","2317.TW","2454.TW",
    "9988.HK","0700.HK","1299.HK","0005.HK","3690.HK","9618.HK",
    "RELIANCE.NS","TCS.NS","INFY.NS","HDFCBANK.NS","ICICIBANK.NS",
]

CRYPTO = [
    "BTC-USD","ETH-USD","BNB-USD","XRP-USD","SOL-USD","ADA-USD","DOGE-USD",
    "AVAX-USD","DOT-USD","LINK-USD","ATOM-USD",
    "LTC-USD","BCH-USD","NEAR-USD","FIL-USD","ARB-USD","OP-USD",
    "INJ-USD","SEI-USD","TIA-USD",
    "PEPE24478-USD","SHIB-USD","FLOKI-USD","WIF-USD","BONK-USD",
    "AAVE-USD","MKR-USD","CRV-USD","SNX-USD","FET-USD",
    "THETA-USD","ALGO-USD","XLM-USD","VET-USD","HBAR-USD","EOS-USD",
    "SAND-USD","MANA-USD","AXS-USD","GALA-USD","ENJ-USD",
]

FOREX = [
    "EURUSD=X","GBPUSD=X","USDJPY=X","USDCHF=X","AUDUSD=X","NZDUSD=X","USDCAD=X",
    "EURGBP=X","EURJPY=X","GBPJPY=X","AUDJPY=X","NZDJPY=X",
    "USDMXN=X","USDBRL=X","USDTRY=X","USDZAR=X","USDPLN=X","USDINR=X",
    "USDSGD=X","USDHKD=X","USDCNH=X","USDNOK=X","USDSEK=X",
]

COMMODITIES = ["GC=F","SI=F","CL=F","NG=F","HG=F","PL=F","ZC=F","ZW=F","ZS=F","KC=F","CC=F","SB=F","CT=F"]
INDICES = ["^GSPC","^IXIC","^DJI","^RUT","^VIX","^FTSE","^GDAXI","^FCHI","^N225","^HSI","^STOXX50E"]
ETFS = [
    "SPY","QQQ","IWM","DIA","EEM","EFA","GLD","SLV","TLT","HYG",
    "XLF","XLK","XLE","XLV","XLI","XLU","XLRE","XLC","XLB","XLP",
    "ARKK","ARKF","ARKG","ARKW",
]

def get_asset_class(sym: str) -> str:
    if sym in CRYPTO: return "crypto"
    if "=X" in sym: return "forex"
    if sym in COMMODITIES: return "commodity"
    if sym in INDICES: return "index"
    if sym in ETFS: return "etf"
    if sym in EU_STOCKS: return "eu_stock"
    if sym in ASIA_STOCKS: return "asia_stock"
    return "us_stock"

def get_leverage(sym: str) -> int:
    return LEVERAGE_BY_CLASS.get(get_asset_class(sym), 4)

ALL_SYMBOLS = list(dict.fromkeys(
    US_STOCKS + EU_STOCKS + ASIA_STOCKS + CRYPTO + FOREX + COMMODITIES + INDICES + ETFS
))

# ═══════════════════════════════════════════════════════════════════
# IMPORTS
# ═══════════════════════════════════════════════════════════════════

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
    from supabase import create_client
except ImportError as e:
    print(f"❌ Module manquant: {e}")
    print("   Installe avec: pip install supabase yfinance pandas numpy")
    sys.exit(1)

sb = create_client(SUPABASE_URL, SUPABASE_KEY)

# ═══════════════════════════════════════════════════════════════════
# ÉTAT EN MÉMOIRE
# ═══════════════════════════════════════════════════════════════════

trade_cooldowns: Dict[str, datetime] = {}
daily_stats = {"date": None, "opened": 0, "closed": 0, "pnl": 0.0, "capital_start": 0.0}
highest_prices: Dict[str, float] = {}
consecutive_losses = 0
pause_until: Optional[datetime] = None

# ═══════════════════════════════════════════════════════════════════
# INDICATEURS TECHNIQUES AVANCÉS
# ═══════════════════════════════════════════════════════════════════

def ema(data: np.ndarray, period: int) -> np.ndarray:
    """EMA (Exponential Moving Average)."""
    alpha = 2 / (period + 1)
    result = np.zeros_like(data, dtype=float)
    result[0] = data[0]
    for i in range(1, len(data)):
        result[i] = alpha * data[i] + (1 - alpha) * result[i - 1]
    return result


def rsi_series(close: np.ndarray, period: int = 14) -> np.ndarray:
    """RSI complet (série entière) avec lissage Wilder."""
    if len(close) < period + 1:
        return np.full(len(close), 50.0)
    deltas = np.diff(close)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    result = np.full(len(close), 50.0)
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])
    if avg_loss > 0:
        result[period] = 100 - (100 / (1 + avg_gain / avg_loss))
    else:
        result[period] = 100.0
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            result[i + 1] = 100.0
        else:
            result[i + 1] = 100 - (100 / (1 + avg_gain / avg_loss))
    return result


def rsi(close: np.ndarray, period: int = 14) -> float:
    """RSI dernière valeur."""
    r = rsi_series(close, period)
    return float(r[-1])


def bollinger_bands_series(close: np.ndarray, period: int = 20, std_mult: float = 2.0):
    """Bandes de Bollinger — retourne mid, upper, lower, bb_width (séries)."""
    n = len(close)
    mid = np.full(n, np.nan)
    upper = np.full(n, np.nan)
    lower = np.full(n, np.nan)
    width = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = close[i - period + 1:i + 1]
        m = np.mean(window)
        s = np.std(window)
        mid[i] = m
        upper[i] = m + std_mult * s
        lower[i] = m - std_mult * s
        width[i] = (upper[i] - lower[i]) / m if m > 0 else 0
    return mid, upper, lower, width


def atr_series(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ATR série complète."""
    n = len(close)
    tr = np.zeros(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i-1]), abs(low[i] - close[i-1]))
    atr_vals = np.full(n, np.nan)
    if n >= period:
        atr_vals[period - 1] = np.mean(tr[:period])
        for i in range(period, n):
            atr_vals[i] = (atr_vals[i-1] * (period - 1) + tr[i]) / period
    return atr_vals


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> float:
    """ATR dernière valeur."""
    a = atr_series(high, low, close, period)
    valid = a[~np.isnan(a)]
    return float(valid[-1]) if len(valid) > 0 else float(np.mean(high[-5:] - low[-5:]))


def macd_full(close: np.ndarray):
    """MACD complet — retourne macd_line, signal_line, histogram (séries)."""
    if len(close) < 26:
        n = len(close)
        return np.zeros(n), np.zeros(n), np.zeros(n)
    ema12 = ema(close, 12)
    ema26 = ema(close, 26)
    macd_line = ema12 - ema26
    signal_line = ema(macd_line, 9)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def obv(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """On Balance Volume."""
    n = len(close)
    result = np.zeros(n)
    for i in range(1, n):
        if close[i] > close[i-1]:
            result[i] = result[i-1] + volume[i]
        elif close[i] < close[i-1]:
            result[i] = result[i-1] - volume[i]
        else:
            result[i] = result[i-1]
    return result


def parabolic_sar(high: np.ndarray, low: np.ndarray, af_start: float = 0.02,
                  af_step: float = 0.02, af_max: float = 0.20) -> np.ndarray:
    """Parabolic SAR — retourne la série SAR."""
    n = len(high)
    sar = np.zeros(n)
    af = af_start
    uptrend = True
    ep = high[0]
    sar[0] = low[0]
    
    for i in range(1, n):
        if uptrend:
            sar[i] = sar[i-1] + af * (ep - sar[i-1])
            sar[i] = min(sar[i], low[i-1])
            if i >= 2:
                sar[i] = min(sar[i], low[i-2])
            if high[i] > ep:
                ep = high[i]
                af = min(af + af_step, af_max)
            if low[i] < sar[i]:
                uptrend = False
                sar[i] = ep
                ep = low[i]
                af = af_start
        else:
            sar[i] = sar[i-1] + af * (ep - sar[i-1])
            sar[i] = max(sar[i], high[i-1])
            if i >= 2:
                sar[i] = max(sar[i], high[i-2])
            if low[i] < ep:
                ep = low[i]
                af = min(af + af_step, af_max)
            if high[i] > sar[i]:
                uptrend = True
                sar[i] = ep
                ep = high[i]
                af = af_start
    return sar


def volume_surge(volume: np.ndarray, period: int = 20) -> float:
    """Ratio volume actuel / moyenne."""
    if len(volume) < period or volume[-1] == 0:
        return 1.0
    avg_vol = np.mean(volume[-period:-1])
    return float(volume[-1] / avg_vol) if avg_vol > 0 else 1.0


# ═══════════════════════════════════════════════════════════════════
# LOGGING
# ═══════════════════════════════════════════════════════════════════

def log(tag: str, message: str, level: str = "info", metadata: dict = None):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    icons = {"info": "ℹ️", "warning": "⚠️", "error": "❌", "signal": "📡",
             "execute": "🚀", "profit": "💰", "scan": "🔍"}
    icon = icons.get(level, "•")
    print(f"  {icon} [{ts}] [{tag}] {message}")
    try:
        sb.table("logs").insert({
            "tag": tag, "message": message, "level": level,
            "metadata": json.dumps(metadata or {}),
        }).execute()
    except:
        pass


# ═══════════════════════════════════════════════════════════════════
# SUPABASE — CAPITAL & TRADES
# ═══════════════════════════════════════════════════════════════════

def get_capital() -> float:
    try:
        r = sb.table("settings").select("value").eq("key", "capital").execute()
        if r.data:
            val = float(r.data[0]["value"])
            if val > 0:
                return val
            else:
                log("RISK", f"⚠️ Capital lu = {val}€ (invalide), fallback INITIAL_CAPITAL", "warning")
                return INITIAL_CAPITAL
    except Exception as e:
        log("RISK", f"⚠️ Erreur lecture capital: {e}, fallback INITIAL_CAPITAL", "warning")
    return INITIAL_CAPITAL


def update_capital(capital: float):
    try:
        sb.table("settings").upsert({
            "key": "capital",
            "value": round(capital, 2),
            "min_value": 0,
            "max_value": 1000000,
            "label": "Capital Paper Trading",
        }).execute()
    except:
        pass


def recalculate_capital() -> float:
    try:
        closed = sb.table("trades").select("pnl").eq("status", "CLOSED").execute()
        total_pnl = sum(t.get("pnl", 0) or 0 for t in (closed.data or []))
        real_capital = INITIAL_CAPITAL + total_pnl
        real_capital = max(100.0, real_capital)  # Minimum 100€ pour éviter size=0
        update_capital(real_capital)
        log("CAPITAL", f"📊 Capital recalculé: {real_capital:.2f}€ (PnL total: {total_pnl:+.2f}€)", "info")
        return real_capital
    except Exception as e:
        log("CAPITAL", f"❌ Erreur recalcul: {e}", "error")
        return get_capital()


def get_open_trades() -> list:
    try:
        r = sb.table("trades").select("*").eq("status", "OPEN").execute()
        return r.data or []
    except:
        return []


def get_exposure(open_trades: list) -> float:
    return sum(t.get("position_size", 0) for t in open_trades)


# ═══════════════════════════════════════════════════════════════════
# SCANNER MULTI-MARCHÉS
# ═══════════════════════════════════════════════════════════════════

def fetch_all_prices() -> Dict[str, dict]:
    log("SCAN", f"🔍 Scan de {len(ALL_SYMBOLS)} actifs sur les marchés mondiaux...", "scan")
    all_data = {}
    batches = [
        (US_STOCKS, "US Stocks"),
        (EU_STOCKS, "EU Stocks"),
        (ASIA_STOCKS, "Asia Stocks"),
        (CRYPTO, "Crypto"),
        (FOREX, "Forex"),
        (COMMODITIES + INDICES + ETFS, "Commodities/Indices/ETFs"),
    ]
    for symbols, batch_name in batches:
        if not symbols:
            continue
        try:
            data_h = yf.download(symbols, period="5d", interval="1h",
                                 progress=False, group_by="ticker")
            data_d = yf.download(symbols, period="3mo", interval="1d",
                                 progress=False, group_by="ticker")
            fetched = 0
            for sym in symbols:
                try:
                    if len(symbols) > 1:
                        df_h = data_h[sym].dropna(subset=["Close"]) if sym in data_h.columns.get_level_values(0) else None
                        df_d = data_d[sym].dropna(subset=["Close"]) if sym in data_d.columns.get_level_values(0) else None
                    else:
                        df_h = data_h.dropna(subset=["Close"]) if not data_h.empty else None
                        df_d = data_d.dropna(subset=["Close"]) if not data_d.empty else None
                    if df_h is None or len(df_h) < 10:
                        continue
                    if df_d is None or len(df_d) < 30:
                        continue
                    close_h = df_h["Close"].values.astype(float)
                    high_h = df_h["High"].values.astype(float)
                    low_h = df_h["Low"].values.astype(float)
                    volume_h = df_h["Volume"].values.astype(float) if "Volume" in df_h.columns else np.zeros(len(close_h))
                    close_d = df_d["Close"].values.astype(float)
                    high_d = df_d["High"].values.astype(float)
                    low_d = df_d["Low"].values.astype(float)
                    volume_d = df_d["Volume"].values.astype(float) if "Volume" in df_d.columns else np.zeros(len(close_d))
                    all_data[sym] = {
                        "price": float(close_h[-1]),
                        "close_h": close_h, "high_h": high_h, "low_h": low_h, "volume_h": volume_h,
                        "close_d": close_d, "high_d": high_d, "low_d": low_d, "volume_d": volume_d,
                    }
                    fetched += 1
                except Exception:
                    continue
            log("SCAN", f"  ✅ {batch_name}: {fetched}/{len(symbols)} actifs", "info")
        except Exception as e:
            log("SCAN", f"  ❌ {batch_name}: {e}", "error")
    log("SCAN", f"📊 Total: {len(all_data)} actifs avec données", "scan")
    return all_data


# ═══════════════════════════════════════════════════════════════════
# DÉTECTION D'ENTRÉE — 5 SIGNAUX COMBINÉS
# ═══════════════════════════════════════════════════════════════════

def signal_bollinger_squeeze(close_d: np.ndarray, volume_h: np.ndarray) -> Tuple[int, str]:
    """
    Signal 1: Bollinger Squeeze Breakout (max 20 pts).
    Détecte quand la bandwidth est dans son 20e percentile (squeeze)
    puis le prix casse au-dessus de la bande supérieure.
    """
    mid, upper, lower, width = bollinger_bands_series(close_d, 20, 2.0)
    if np.all(np.isnan(width)):
        return 0, ""
    
    valid_width = width[~np.isnan(width)]
    if len(valid_width) < 20:
        return 0, ""
    
    # Squeeze = BB width dans le 20e percentile des 50 dernières valeurs
    recent_width = valid_width[-50:] if len(valid_width) >= 50 else valid_width
    threshold = np.percentile(recent_width, 20)
    current_width = valid_width[-1]
    price = close_d[-1]
    current_upper = upper[~np.isnan(upper)][-1]
    
    # Squeeze détecté ?
    was_squeezed = False
    for w in valid_width[-5:-1]:
        if w <= threshold:
            was_squeezed = True
            break
    
    # Breakout au-dessus de la bande supérieure après squeeze
    if was_squeezed and price > current_upper:
        vol_ratio = volume_surge(volume_h)
        if vol_ratio >= 1.5:
            return 20, f"BB Squeeze Breakout (vol x{vol_ratio:.1f})"
        elif vol_ratio >= 1.2:
            return 15, f"BB Squeeze Breakout (vol modéré x{vol_ratio:.1f})"
        else:
            return 10, "BB Squeeze Breakout (vol faible)"
    elif was_squeezed and current_width > threshold:
        return 6, "BB Squeeze en expansion"
    
    return 0, ""


def signal_momentum_breakout(close_d: np.ndarray) -> Tuple[int, str]:
    """
    Signal 2: Momentum Breakout (max 30 pts).
    EMA5 croise au-dessus de EMA13, prix > EMA21,
    MACD histogram positif et croissant.
    """
    if len(close_d) < 30:
        return 0, ""
    
    ema5 = ema(close_d, 5)
    ema13 = ema(close_d, 13)
    ema21 = ema(close_d, 21)
    _, _, histogram = macd_full(close_d)
    
    score = 0
    parts = []
    
    # EMA5 croise au-dessus de EMA13 (golden cross rapide)
    if ema5[-1] > ema13[-1] and ema5[-2] <= ema13[-2]:
        score += 12
        parts.append("EMA5×EMA13 cross")
    elif ema5[-1] > ema13[-1]:
        score += 6
        parts.append("EMA5>EMA13")
    
    # Prix au-dessus de EMA21
    price = close_d[-1]
    if price > ema21[-1]:
        score += 6
        parts.append("Prix>EMA21")
    
    # MACD histogram positif et croissant (3 barres)
    if len(histogram) >= 3:
        h = histogram[-3:]
        if h[-1] > 0 and h[-1] > h[-2] > h[-3]:
            score += 12
            parts.append("MACD↑↑↑")
        elif h[-1] > 0 and h[-1] > h[-2]:
            score += 6
            parts.append("MACD↑↑")
    
    return min(30, score), " | ".join(parts) if parts else ""


def signal_volume_accumulation(close_h: np.ndarray, volume_h: np.ndarray,
                                close_d: np.ndarray, volume_d: np.ndarray) -> Tuple[int, str]:
    """
    Signal 3: Volume Accumulation (max 25 pts).
    Volume croissant sur bougies vertes + OBV en hausse.
    """
    score = 0
    parts = []
    
    # Volume moyen 3 dernières bougies > 1.3x moyenne 20 périodes
    if len(volume_h) >= 20:
        avg_3 = np.mean(volume_h[-3:])
        avg_20 = np.mean(volume_h[-20:-3]) if len(volume_h) >= 23 else np.mean(volume_h[:-3])
        if avg_20 > 0 and avg_3 / avg_20 >= 1.3:
            score += 10
            parts.append(f"Vol accum x{avg_3/avg_20:.1f}")
    
    # 3 bougies vertes avec volume croissant (horaire)
    if len(close_h) >= 4 and len(volume_h) >= 4:
        green_rising = True
        for i in range(-3, 0):
            if close_h[i] <= close_h[i-1]:
                green_rising = False
                break
            if i > -3 and volume_h[i] <= volume_h[i-1]:
                green_rising = False
                break
        if green_rising:
            score += 8
            parts.append("3 bougies vertes↑vol↑")
    
    # OBV en hausse (journalier)
    if len(close_d) >= 10 and len(volume_d) >= 10:
        obv_vals = obv(close_d, volume_d)
        obv_slope = obv_vals[-1] - obv_vals[-5]
        if obv_slope > 0:
            score += 7
            parts.append("OBV↑")
    
    return min(25, score), " | ".join(parts) if parts else ""


def signal_rsi_divergence(close_d: np.ndarray) -> Tuple[int, str]:
    """
    Signal 4: RSI Divergence & Rebond (max 20 pts).
    RSI sort d'oversold, croise 50, ou divergence haussière.
    """
    rsi_vals = rsi_series(close_d, 14)
    if len(rsi_vals) < 5:
        return 0, ""
    
    score = 0
    parts = []
    current_rsi = rsi_vals[-1]
    prev_rsi = rsi_vals[-2]
    
    # RSI sort de zone oversold (croise au-dessus de 30)
    if current_rsi > 30 and prev_rsi <= 30:
        score += 12
        parts.append(f"RSI sort oversold ({current_rsi:.0f})")
    # RSI croise au-dessus de 50
    elif current_rsi > 50 and prev_rsi <= 50:
        score += 10
        parts.append(f"RSI cross 50 ({current_rsi:.0f})")
    # RSI en zone neutre-haussière (40-65)
    elif 40 <= current_rsi <= 65:
        score += 5
        parts.append(f"RSI neutre ({current_rsi:.0f})")
    # RSI en zone haussière (50-70)
    elif 50 < current_rsi <= 70:
        score += 4
        parts.append(f"RSI haussier ({current_rsi:.0f})")
    
    # Divergence haussière : prix fait un nouveau bas mais RSI fait un bas plus haut
    if len(close_d) >= 20 and len(rsi_vals) >= 20:
        price_low1 = np.min(close_d[-20:-10])
        price_low2 = np.min(close_d[-10:])
        rsi_low1 = np.min(rsi_vals[-20:-10])
        rsi_low2 = np.min(rsi_vals[-10:])
        
        if price_low2 < price_low1 and rsi_low2 > rsi_low1:
            score += 8
            parts.append("Divergence haussière")
    
    # Pénalité RSI overbought (légère)
    if current_rsi > 80:
        score -= 3
        parts.append(f"RSI overbought ({current_rsi:.0f})")
    
    return min(20, max(0, score)), " | ".join(parts) if parts else ""


def signal_resistance_breakout(close_h: np.ndarray, volume_h: np.ndarray) -> Tuple[int, str]:
    """
    Signal 5: Résistance Breakout (max 15 pts).
    Prix casse au-dessus du plus haut des 20 dernières bougies avec volume.
    """
    if len(close_h) < 21:
        return 0, ""
    
    # Plus haut des 20 dernières bougies (excluant la dernière)
    resistance = np.max(close_h[-21:-1])
    price = close_h[-1]
    
    if price > resistance:
        vol_ratio = volume_surge(volume_h)
        if vol_ratio >= 1.5:
            return 15, f"Breakout résistance 20h (vol x{vol_ratio:.1f})"
        elif vol_ratio >= 1.2:
            return 10, f"Breakout résistance 20h"
        else:
            return 6, "Breakout résistance 20h (vol faible)"
    
    return 0, ""


def score_entry(sym: str, data: dict) -> Optional[dict]:
    """
    Score d'entrée combiné des 5 signaux.
    Retourne None si le score est insuffisant.
    """
    close_h = data["close_h"]
    close_d = data["close_d"]
    high_d = data["high_d"]
    low_d = data["low_d"]
    volume_h = data["volume_h"]
    volume_d = data["volume_d"]
    price = data["price"]
    
    # Détecter le swing de base
    swing = detect_swing(close_h, data["high_h"], data["low_h"])
    if not swing:
        return None
    if swing["phase"] == "FADING":
        return None
    
    # Calculer les 5 signaux
    s1_score, s1_reason = signal_bollinger_squeeze(close_d, volume_h)
    s2_score, s2_reason = signal_momentum_breakout(close_d)
    s3_score, s3_reason = signal_volume_accumulation(close_h, volume_h, close_d, volume_d)
    s4_score, s4_reason = signal_rsi_divergence(close_d)
    s5_score, s5_reason = signal_resistance_breakout(close_h, volume_h)
    
    total_score = s1_score + s2_score + s3_score + s4_score + s5_score
    
    # Compter les signaux actifs (score > 0)
    active_signals = sum(1 for s in [s1_score, s2_score, s3_score, s4_score, s5_score] if s > 0)
    
    # Filtres stricts
    if total_score < MIN_ENTRY_SCORE:
        return None
    if active_signals < MIN_ACTIVE_SIGNALS:
        return None
    
    # Construire les raisons
    reasons = []
    if s1_reason: reasons.append(s1_reason)
    if s2_reason: reasons.append(s2_reason)
    if s3_reason: reasons.append(s3_reason)
    if s4_reason: reasons.append(s4_reason)
    if s5_reason: reasons.append(s5_reason)
    
    # Stop-loss initial: 2.0x ATR (calibré backtest, ne bouge jamais vers le bas)
    atr_val = atr(high_d, low_d, close_d)
    sl_distance = atr_val * 2.0
    stop_loss = price - sl_distance
    
    # PAS de take-profit fixe — le Chandelier Exit gère la sortie
    leverage = get_leverage(sym)
    rsi_val = rsi(close_d)
    vol_ratio = volume_surge(volume_h)
    
    return {
        "symbol": sym,
        "side": "LONG",
        "price": price,
        "score": total_score,
        "active_signals": active_signals,
        "confidence": min(1.0, total_score / 100),
        "swing": swing,
        "reasons": reasons,
        "stop_loss": round(stop_loss, 6),
        "take_profit": None,  # PAS de TP fixe
        "atr": atr_val,
        "leverage": leverage,
        "asset_class": get_asset_class(sym),
        "rsi": rsi_val,
        "volume_ratio": vol_ratio,
        "signal_details": {
            "bb_squeeze": s1_score,
            "momentum": s2_score,
            "volume_accum": s3_score,
            "rsi_div": s4_score,
            "resistance": s5_score,
        },
    }


def detect_swing(close_h: np.ndarray, high_h: np.ndarray, low_h: np.ndarray) -> Optional[dict]:
    """Détecte un swing haussier en cours."""
    if len(close_h) < 10:
        return None
    lookback = min(48, len(close_h))
    recent = close_h[-lookback:]
    min_idx = 0
    min_price = recent[0]
    for i in range(1, len(recent)):
        if recent[i] < min_price:
            min_price = recent[i]
            min_idx = i
    peak_price = min_price
    peak_idx = min_idx
    for i in range(min_idx, len(recent)):
        if recent[i] > peak_price:
            peak_price = recent[i]
            peak_idx = i
    current_price = float(recent[-1])
    swing_pct = (peak_price - min_price) / min_price * 100 if min_price > 0 else 0
    current_from_peak = (current_price - peak_price) / peak_price * 100 if peak_price > 0 else 0
    current_from_min = (current_price - min_price) / min_price * 100 if min_price > 0 else 0
    if min_idx >= peak_idx:
        return None
    if swing_pct < 1.5:
        return None
    if swing_pct >= MIN_SWING_PCT and current_from_peak < -0.5:
        phase = "FADING"
    elif swing_pct >= MIN_SWING_PCT:
        phase = "ACTIVE"
    elif current_from_min >= 1.5:
        phase = "FORMING"
    else:
        return None
    return {
        "swing_pct": round(swing_pct, 2),
        "current_from_min": round(current_from_min, 2),
        "current_from_peak": round(current_from_peak, 2),
        "phase": phase,
        "bars_since_min": len(recent) - 1 - min_idx,
        "bars_since_peak": len(recent) - 1 - peak_idx,
    }


# ═══════════════════════════════════════════════════════════════════
# DÉTECTION DE SORTIE — CHANDELIER EXIT ADAPTATIF
# ═══════════════════════════════════════════════════════════════════

def chandelier_exit_level(highest_price: float, atr_val: float, profit_pct: float) -> float:
    """
    Calcule le niveau du Chandelier Exit adaptatif.
    Le multiplier ATR se resserre quand le profit augmente.
    """
    if profit_pct < 2:
        multiplier = 2.0   # Serré dès le début (calibré backtest)
    elif profit_pct < 5:
        multiplier = 1.8   # Se resserre
    elif profit_pct < 10:
        multiplier = 1.5   # Protège les gains
    elif profit_pct < 20:
        multiplier = 1.2   # Très serré
    else:
        multiplier = 1.0   # Ultra serré pour gros gains
    
    return highest_price - multiplier * atr_val


def detect_distribution(close_h: np.ndarray, volume_h: np.ndarray) -> bool:
    """
    Détecte la distribution : prix monte mais volume diminue sur 3 bougies.
    Signe que les gros vendent pendant que le prix monte encore.
    """
    if len(close_h) < 4 or len(volume_h) < 4:
        return False
    
    # Prix monte sur 3 bougies
    price_rising = close_h[-1] > close_h[-2] > close_h[-3]
    # Volume diminue sur 3 bougies
    volume_falling = volume_h[-1] < volume_h[-2] < volume_h[-3]
    
    return price_rising and volume_falling


def check_exits(open_trades: list, all_data: dict, capital: float) -> float:
    """
    Vérifie les conditions de sortie — Chandelier Exit Adaptatif.
    
    Ordre de priorité:
    1. Max loss (-8% avec levier) → STOP_LOSS
    2. Stop-loss initial (2.0x ATR, ne bouge jamais) → STOP_LOSS
    3. Chandelier Exit adaptatif → CHANDELIER_EXIT
    4. Parabolic SAR confirmation → SAR_EXIT
    5. Distribution détectée + Chandelier serré → DISTRIBUTION_EXIT
    
    PAS de Take-Profit fixe — on laisse courir les gains.
    """
    global consecutive_losses, pause_until
    pnl_total = 0.0
    
    for trade in open_trades:
        sym = trade["symbol"]
        if sym not in all_data:
            continue
        
        current_price = all_data[sym]["price"]
        entry_price = trade["entry_price"]
        side = trade.get("side", "LONG")
        position_size = trade.get("position_size", 0) or 0
        leverage = trade.get("leverage", 1) or 1
        trade_id = str(trade.get("id", ""))
        
        # Garde : si position_size est 0 (trade legacy ou bug), recalculer
        if position_size <= 0:
            cap_at_entry = trade.get("capital_at_entry", 0) or 0
            if cap_at_entry > 0:
                position_size = max(20.0, cap_at_entry * RISK_PER_TRADE)
            else:
                position_size = max(20.0, capital * RISK_PER_TRADE)
            log("RISK", f"⚠️ {sym}: position_size était 0, recalculé à {position_size:.0f}€", "warning")
            # Corriger dans Supabase pour éviter le problème au prochain cycle
            try:
                sb.table("trades").update({"position_size": round(position_size, 2)}).eq("id", trade["id"]).execute()
            except:
                pass
        
        # PnL sans levier
        if side == "LONG":
            pnl_pct = (current_price - entry_price) / entry_price * 100
        else:
            pnl_pct = (entry_price - current_price) / entry_price * 100
        
        pnl_pct_leveraged = pnl_pct * leverage
        pnl_eur = position_size * pnl_pct_leveraged / 100
        
        # Mettre à jour le prix courant dans Supabase
        try:
            sb.table("trades").update({"current_price": current_price}).eq("id", trade["id"]).execute()
        except:
            pass
        
        # Mettre à jour le highest_price
        if trade_id not in highest_prices:
            highest_prices[trade_id] = entry_price
        if side == "LONG" and current_price > highest_prices[trade_id]:
            highest_prices[trade_id] = current_price
        
        hp = highest_prices.get(trade_id, entry_price)
        
        # Données pour les indicateurs
        close_h = all_data[sym]["close_h"]
        high_h = all_data[sym]["high_h"]
        low_h = all_data[sym]["low_h"]
        volume_h = all_data[sym]["volume_h"]
        high_d = all_data[sym]["high_d"]
        low_d = all_data[sym]["low_d"]
        close_d = all_data[sym]["close_d"]
        
        atr_val = atr(high_d, low_d, close_d)
        
        close_reason = None
        
        # ─── 1. Max loss par trade (avec levier) ───
        if pnl_pct_leveraged <= MAX_LOSS_PER_TRADE:
            close_reason = "STOP_LOSS"
        
        # ─── 2. Stop-loss initial (ne bouge jamais vers le bas) ───
        if not close_reason:
            sl = trade.get("stop_loss")
            if sl and side == "LONG" and current_price <= sl:
                close_reason = "STOP_LOSS"
        
        # ─── 3. Chandelier Exit adaptatif (activé dès +0.5% de profit) ───
        if not close_reason and pnl_pct > 0.5:
            chandelier_level = chandelier_exit_level(hp, atr_val, pnl_pct)
            
            # Détection de distribution → resserrer de 30%
            if detect_distribution(close_h, volume_h):
                chandelier_level = hp - (hp - chandelier_level) * 0.7
            
            if side == "LONG" and current_price <= chandelier_level:
                close_reason = "CHANDELIER_EXIT"
        
        # ─── 4. Parabolic SAR confirmation ───
        if not close_reason and pnl_pct > 2.0 and len(high_h) >= 10:
            sar_vals = parabolic_sar(high_h, low_h)
            if sar_vals[-1] > current_price and sar_vals[-2] <= close_h[-2]:
                # SAR vient de passer au-dessus du prix = retournement
                close_reason = "SAR_EXIT"
        
        # ─── 5. Distribution + profit → sortie préventive ───
        if not close_reason and pnl_pct > 5.0:
            if detect_distribution(close_h, volume_h):
                # Vérifier si le MACD confirme l'essoufflement
                _, _, hist = macd_full(close_h)
                if len(hist) >= 2 and hist[-1] < hist[-2]:
                    close_reason = "DISTRIBUTION_EXIT"
        
        # ─── Fermer si condition remplie ───
        if close_reason:
            close_trade(trade, current_price, close_reason, pnl_pct_leveraged, pnl_eur)
            pnl_total += pnl_eur
            
            # Gestion des pertes consécutives
            if pnl_eur < 0:
                consecutive_losses += 1
                if consecutive_losses >= CONSECUTIVE_LOSS_PAUSE:
                    pause_until = datetime.now(timezone.utc) + timedelta(seconds=PAUSE_DURATION)
                    log("RISK", f"⏸️ PAUSE 2h activée après {consecutive_losses} pertes consécutives", "warning")
            else:
                consecutive_losses = 0
    
    return pnl_total


# ═══════════════════════════════════════════════════════════════════
# GESTION DES POSITIONS
# ═══════════════════════════════════════════════════════════════════

def open_trade(signal: dict, capital: float):
    # Garde : si capital est 0, None ou négatif, utiliser le capital recalculé ou INITIAL_CAPITAL
    if not capital or capital <= 0:
        log("RISK", f"⚠️ Capital invalide ({capital}) détecté dans open_trade — recalcul en cours", "warning")
        capital = recalculate_capital()
        if not capital or capital <= 0:
            capital = INITIAL_CAPITAL
            log("RISK", f"⚠️ Fallback sur INITIAL_CAPITAL={INITIAL_CAPITAL}€", "warning")
    
    leverage = signal["leverage"]
    base_size = capital * RISK_PER_TRADE
    position_size = round(base_size, 2)
    position_size = max(20.0, min(position_size, capital * 0.15))
    effective_size = position_size * leverage
    
    # Double vérification : position_size ne doit JAMAIS être 0
    if position_size <= 0:
        position_size = max(20.0, INITIAL_CAPITAL * RISK_PER_TRADE)
        effective_size = position_size * leverage
        log("RISK", f"⚠️ position_size était 0, forcé à {position_size:.0f}€", "warning")
    
    trade = {
        "symbol": signal["symbol"],
        "side": signal["side"],
        "entry_price": signal["price"],
        "current_price": signal["price"],
        "status": "OPEN",
        "confidence": signal["confidence"],
        "regime": signal["swing"]["phase"],
        "leverage": leverage,
        "source": "albus_v3.1",
        "signal_score": round(min(1.0, signal["score"] / 100), 4),
        "position_size": position_size,
        "kelly_fraction": RISK_PER_TRADE,
        "capital_at_entry": capital,
        "stop_loss": signal["stop_loss"],
        "take_profit": signal.get("take_profit"),
    }
    
    try:
        result = sb.table("trades").insert(trade).execute()
        trade_id = result.data[0]["id"] if result.data else None
        if trade_id:
            highest_prices[str(trade_id)] = signal["price"]
        
        reasons_str = " | ".join(signal.get("reasons", [])[:3])
        sigs = signal.get("signal_details", {})
        sig_str = f"BB={sigs.get('bb_squeeze',0)} Mom={sigs.get('momentum',0)} Vol={sigs.get('volume_accum',0)} RSI={sigs.get('rsi_div',0)} Res={sigs.get('resistance',0)}"
        log("EXECUTE",
            f"🚀 OPEN {signal['side']} {signal['symbol']} @ ${signal['price']:.2f} — "
            f"size={position_size:.0f}€ ×{leverage}x (eff={effective_size:.0f}€) "
            f"SL={signal['stop_loss']:.4f} score={signal['score']} "
            f"[{sig_str}] [{reasons_str}]",
            "execute")
        daily_stats["opened"] += 1
        return True
    except Exception as e:
        log("EXECUTE", f"❌ Erreur ouverture {signal['symbol']}: {e}", "error")
        return False


def close_trade(trade: dict, current_price: float, close_reason: str, pnl_pct: float, pnl_eur: float):
    try:
        sb.table("trades").update({
            "status": "CLOSED",
            "exit_price": current_price,
            "current_price": current_price,
            "pnl_pct": round(pnl_pct, 2),
            "pnl": round(pnl_eur, 2),
            "closed_at": datetime.now(timezone.utc).isoformat(),
            "close_reason": close_reason,
        }).eq("id", trade["id"]).execute()
        
        icon = "💰" if pnl_eur >= 0 else "🔴"
        leverage = trade.get("leverage", 1)
        log("CLOSE",
            f"{icon} CLOSE {trade.get('side', '?')} {trade['symbol']} @ ${current_price:.2f} — "
            f"PnL: {pnl_pct:+.2f}% ({pnl_eur:+.2f}€) ×{leverage}x — {close_reason}",
            "profit" if pnl_eur >= 0 else "warning")
        
        trade_cooldowns[trade["symbol"]] = datetime.now(timezone.utc)
        daily_stats["closed"] += 1
        daily_stats["pnl"] += pnl_eur
        
        trade_id = str(trade.get("id", ""))
        if trade_id in highest_prices:
            del highest_prices[trade_id]
    except Exception as e:
        log("CLOSE", f"❌ Erreur fermeture {trade['symbol']}: {e}", "error")


# ═══════════════════════════════════════════════════════════════════
# RISK MANAGEMENT
# ═══════════════════════════════════════════════════════════════════

def can_open_trade(signal: dict, open_trades: list, capital: float) -> Tuple[bool, str]:
    global pause_until
    sym = signal["symbol"]
    
    # 0. Pause active ?
    if pause_until and datetime.now(timezone.utc) < pause_until:
        remaining = (pause_until - datetime.now(timezone.utc)).seconds // 60
        return False, f"Pause active ({remaining}min restantes)"
    elif pause_until:
        pause_until = None  # Pause terminée
    
    # 1. Limite de trades simultanés
    if len(open_trades) >= MAX_OPEN_TRADES:
        return False, f"Max {MAX_OPEN_TRADES} trades simultanés"
    
    # 2. Limite quotidienne
    if daily_stats["opened"] >= MAX_TRADES_PER_DAY:
        return False, f"Max {MAX_TRADES_PER_DAY} trades/jour"
    
    # 3. Anti-doublon
    if sym in [t["symbol"] for t in open_trades]:
        return False, f"{sym} déjà en position"
    
    # 4. Cooldown
    if sym in trade_cooldowns:
        hours_since = (datetime.now(timezone.utc) - trade_cooldowns[sym]).total_seconds() / 3600
        if hours_since < COOLDOWN_HOURS:
            return False, f"{sym} en cooldown ({hours_since:.0f}h/{COOLDOWN_HOURS}h)"
    
    # 5. Exposition maximale
    current_exposure = get_exposure(open_trades)
    new_position = capital * RISK_PER_TRADE
    if (current_exposure + new_position) > capital * MAX_EXPOSURE_PCT:
        return False, "Exposition max atteinte"
    
    # 6. Max daily loss
    if daily_stats["capital_start"] > 0:
        daily_loss = daily_stats["pnl"]
        max_daily = daily_stats["capital_start"] * MAX_DAILY_LOSS_PCT
        if daily_loss < -max_daily:
            return False, f"Max loss quotidien atteint ({daily_loss:+.0f}€)"
    
    # 7. Capital minimum
    if capital < 100:
        return False, f"Capital insuffisant ({capital:.0f}€)"
    
    return True, "OK"


# ═══════════════════════════════════════════════════════════════════
# MISE À JOUR DES ASSETS
# ═══════════════════════════════════════════════════════════════════

def update_assets(all_data: dict):
    for sym, data in all_data.items():
        try:
            swing = detect_swing(data["close_h"], data["high_h"], data["low_h"])
            regime = swing["phase"] if swing else "NEUTRAL"
            confidence = swing["swing_pct"] / 10 if swing else 0.5
            r = sb.table("assets").update({
                "last_price": data["price"],
                "regime": regime,
                "confidence": min(1.0, confidence),
            }).eq("symbol", sym).execute()
            if not r.data:
                sb.table("assets").insert({
                    "symbol": sym, "name": sym, "type": get_asset_class(sym),
                    "last_price": data["price"], "regime": regime,
                    "confidence": min(1.0, confidence),
                }).execute()
        except:
            pass


# ═══════════════════════════════════════════════════════════════════
# CYCLE PRINCIPAL
# ═══════════════════════════════════════════════════════════════════

def run_cycle():
    global daily_stats
    
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if daily_stats["date"] != today:
        if daily_stats["date"]:
            log("DAILY", f"📅 Bilan jour: {daily_stats['opened']} ouverts, "
                f"{daily_stats['closed']} fermés, PnL: {daily_stats['pnl']:+.2f}€", "info")
        capital_now = get_capital()
        daily_stats = {"date": today, "opened": 0, "closed": 0, "pnl": 0.0, "capital_start": capital_now}
    
    capital = get_capital()
    open_trades = get_open_trades()
    exposure = get_exposure(open_trades)
    
    exp_str = f"{exposure/capital*100:.0f}% du capital" if capital > 0 else "N/A"
    log("CYCLE", f"💰 Capital: {capital:.2f}€ | Trades: {len(open_trades)} | Exposition: {exposure:.0f}€ ({exp_str})", "info")
    
    # Scanner tous les marchés
    all_data = fetch_all_prices()
    if not all_data:
        log("CYCLE", "❌ Aucune donnée — skip", "error")
        return
    
    # Vérifier les sorties (Chandelier Exit Adaptatif)
    pnl_exits = check_exits(open_trades, all_data, capital)
    if pnl_exits != 0:
        capital += pnl_exits
        update_capital(capital)
        log("CYCLE", f"📊 PnL sorties: {pnl_exits:+.2f}€ → Capital: {capital:.2f}€", "info")
    
    open_trades = get_open_trades()
    
    # Scanner les signaux d'entrée (5 signaux combinés)
    signals = []
    for sym, data in all_data.items():
        try:
            signal = score_entry(sym, data)
            if signal:
                signals.append(signal)
        except Exception:
            continue
    
    signals.sort(key=lambda s: s["score"], reverse=True)
    
    if signals:
        top = signals[0]
        log("SCAN", f"📡 {len(signals)} signaux qualifiés (top: {top['symbol']} "
            f"score={top['score']} sigs={top['active_signals']}/5 "
            f"+{top['swing']['swing_pct']:.1f}%)", "signal")
    else:
        log("SCAN", "📡 0 signaux qualifiés (score min={MIN_ENTRY_SCORE}, signaux min={MIN_ACTIVE_SIGNALS})", "info")
    
    # Ouvrir les meilleurs trades
    trades_opened = 0
    for signal in signals:
        if trades_opened >= MAX_NEW_PER_CYCLE:
            break
        can_trade, reason = can_open_trade(signal, open_trades, capital)
        if not can_trade:
            continue
        if open_trade(signal, capital):
            trades_opened += 1
            open_trades = get_open_trades()
    
    # Mettre à jour les assets
    top_symbols = {s["symbol"] for s in signals[:50]}
    update_data = {k: v for k, v in all_data.items() if k in top_symbols}
    if update_data:
        update_assets(update_data)
    
    # PnL latent
    open_trades = get_open_trades()
    latent_pnl = 0.0
    for t in open_trades:
        entry = t.get("entry_price", 0)
        current = t.get("current_price", entry)
        pos_size = t.get("position_size", 50)
        lev = t.get("leverage", 1)
        if entry and entry > 0:
            pnl_pct = (current - entry) / entry * 100 * lev
            latent_pnl += pos_size * pnl_pct / 100
    
    update_capital(capital)
    try:
        sb.table("settings").upsert({
            "key": "latent_pnl", "value": round(latent_pnl, 2),
            "min_value": -100000, "max_value": 100000, "label": "PnL Latent",
        }).execute()
    except:
        pass
    
    log("CYCLE", f"✅ Cycle terminé | {trades_opened} nouveaux | "
        f"{len(open_trades)} positions | PnL latent: {latent_pnl:+.2f}€ | "
        f"Capital: {capital:.2f}€ | Jour: {daily_stats['opened']} ouverts, "
        f"{daily_stats['closed']} fermés", "info")


# ═══════════════════════════════════════════════════════════════════
# RESET & SCAN-ONLY
# ═══════════════════════════════════════════════════════════════════

def reset_capital():
    print(f"  🔄 Reset du capital à {INITIAL_CAPITAL:.0f}€...")
    update_capital(INITIAL_CAPITAL)
    open_trades = get_open_trades()
    for trade in open_trades:
        try:
            sb.table("trades").update({
                "status": "CLOSED",
                "exit_price": trade.get("current_price", trade["entry_price"]),
                "pnl": 0, "pnl_pct": 0,
                "closed_at": datetime.now(timezone.utc).isoformat(),
                "close_reason": "MANUAL_RESET",
            }).eq("id", trade["id"]).execute()
        except:
            pass
    print(f"  ✅ Capital reset à {INITIAL_CAPITAL:.0f}€ | {len(open_trades)} trades fermés")
    log("ENGINE", f"🔄 Reset: Capital={INITIAL_CAPITAL:.0f}€, {len(open_trades)} trades fermés", "warning")


def scan_only():
    print("\n  🔍 Mode SCAN v3.1 — Analyse des marchés (5 signaux combinés)\n")
    all_data = fetch_all_prices()
    if not all_data:
        print("  ❌ Aucune donnée récupérée")
        return
    
    # Scanner avec le nouveau système
    signals = []
    for sym, data in all_data.items():
        try:
            signal = score_entry(sym, data)
            if signal:
                signals.append(signal)
        except:
            continue
    
    # Aussi montrer les swings non qualifiés pour comparaison
    all_swings = []
    for sym, data in all_data.items():
        try:
            swing = detect_swing(data["close_h"], data["high_h"], data["low_h"])
            if swing and swing["swing_pct"] >= MIN_SWING_PCT:
                all_swings.append((sym, swing))
        except:
            continue
    
    signals.sort(key=lambda s: s["score"], reverse=True)
    
    print(f"\n  {'═'*100}")
    print(f"  {len(all_swings)} swings ≥ +{MIN_SWING_PCT}% détectés | {len(signals)} qualifiés (score≥{MIN_ENTRY_SCORE}, signaux≥{MIN_ACTIVE_SIGNALS})")
    print(f"  {'═'*100}")
    print(f"  {'Symbole':12s} {'Classe':10s} {'Lev':>4s} {'Swing':>7s} {'Score':>6s} {'Sigs':>5s} {'BB':>4s} {'Mom':>4s} {'Vol':>4s} {'RSI':>4s} {'Res':>4s}")
    print(f"  {'─'*12} {'─'*10} {'─'*4} {'─'*7} {'─'*6} {'─'*5} {'─'*4} {'─'*4} {'─'*4} {'─'*4} {'─'*4}")
    
    for s in signals[:30]:
        d = s.get("signal_details", {})
        print(f"  {s['symbol']:12s} {s['asset_class']:10s} {s['leverage']:>3d}x "
              f"{s['swing']['swing_pct']:>+6.1f}% {s['score']:>5d} {s['active_signals']:>4d}/5 "
              f"{d.get('bb_squeeze',0):>4d} {d.get('momentum',0):>4d} {d.get('volume_accum',0):>4d} "
              f"{d.get('rsi_div',0):>4d} {d.get('resistance',0):>4d}")
    
    total_gain = sum(10000 * (s["swing"]["current_from_min"] / 100) * s["leverage"] for s in signals)
    print(f"\n  Gain potentiel (signaux qualifiés, 10k€/trade, levier max): +{total_gain:,.0f}€")
    print(f"  Capital nécessaire: {len(signals) * 10000:,}€")
    
    # Comparaison filtrage
    print(f"\n  📊 Filtrage: {len(all_swings)} swings → {len(signals)} qualifiés ({len(signals)/max(1,len(all_swings))*100:.0f}% passent)")


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

def main():
    print(f"""
    ╔═══════════════════════════════════════════════════════════╗
    ║  ALBUS v3.1 — Global Market Scanner & Adaptive Trader    ║
    ║  {len(ALL_SYMBOLS)} actifs · 5 signaux · Chandelier Exit · Levier max  ║
    ╚═══════════════════════════════════════════════════════════╝
    """)
    
    if "--reset" in sys.argv:
        reset_capital()
        return
    if "--scan" in sys.argv:
        scan_only()
        return
    
    single_run = "--once" in sys.argv
    capital = recalculate_capital()
    
    print(f"  Config:")
    print(f"    Capital: {capital:.2f}€")
    print(f"    Actifs: {len(ALL_SYMBOLS)} sur 7 classes")
    print(f"    Cycle: {CYCLE_INTERVAL // 60} min")
    print(f"    Max trades: {MAX_OPEN_TRADES} simultanés, {MAX_TRADES_PER_DAY}/jour")
    print(f"    Risk/trade: {RISK_PER_TRADE:.0%} du capital")
    print(f"    Score min entrée: {MIN_ENTRY_SCORE}/100 (min {MIN_ACTIVE_SIGNALS} signaux actifs)")
    print(f"    Sortie: Chandelier Exit adaptatif (pas de TP fixe)")
    print(f"    Cooldown: {COOLDOWN_HOURS}h | Pause: {CONSECUTIVE_LOSS_PAUSE} pertes → 2h")
    print(f"    Levier: Crypto={LEVERAGE_BY_CLASS['crypto']}x, Forex={LEVERAGE_BY_CLASS['forex']}x, "
          f"Actions={LEVERAGE_BY_CLASS['us_stock']}x, Commodités={LEVERAGE_BY_CLASS['commodity']}x")
    print()
    
    if single_run:
        print("  Mode: Exécution unique\n")
        run_cycle()
    else:
        print(f"  Mode: Boucle continue (cycle toutes les {CYCLE_INTERVAL // 60} min)")
        print(f"  Appuie sur Ctrl+C pour arrêter\n")
        while True:
            try:
                run_cycle()
                for remaining in range(CYCLE_INTERVAL, 0, -30):
                    mins = remaining // 60
                    secs = remaining % 60
                    print(f"\r  ⏳ Prochain cycle dans {mins}m{secs:02d}s...", end="", flush=True)
                    time.sleep(min(30, remaining))
                print()
            except KeyboardInterrupt:
                print("\n\n  🛑 Moteur arrêté.")
                log("ENGINE", "🛑 Moteur arrêté manuellement", "warning")
                break
            except Exception as e:
                log("ENGINE", f"❌ Erreur cycle: {e}\n{traceback.format_exc()}", "error")
                print(f"\n  ❌ Erreur: {e}")
                print(f"  Retry dans 60s...")
                time.sleep(60)


if __name__ == "__main__":
    main()
