"""Bot lomba cbBTC 24 jam (agent-fun/bars-replay/v1): dua mesin, satu posisi.

Strategi (long only, bar 1 menit, modal kertas 1.000 USDC):

- Mesin DIP (mean reversion terhadap EMA lambat): beli penuh saat close jatuh
  120 bps atau lebih di bawah EMA(480) — kapitulasi intraday — dan jual saat
  close pulih ke 80 bps di atas EMA yang sama. Stop 250 bps dari biaya
  rata-rata; trailing stop 100 bps dari puncak begitu posisi untung 60 bps.
- Mesin TREND (kelanjutan tren): beli penuh saat keadaan naik baru mulai
  (EMA(120) di atas EMA(720) dan close di atas EMA(120)); jual saat harga
  turun 80 bps dari puncak sejak masuk, atau EMA(120) kembali di bawah
  EMA(720), atau stop 250 bps.
- Rem global: maks 8 kali masuk, jeda 20 bar sesudah keluar, dan berhenti
  total bila ekuitas turun 6% dari modal awal (jauh di bawah pagar drawdown
  25%). Di luar dua keadaan itu bot diam: pada bar 1 menit biaya putaran
  penuh (fee 4 bps + slippage 2 bps per sisi + impact pool) hanya terbayar
  oleh gerakan besar, jadi memperdagangkan chop adalah cara pasti kalah.

Semua keputusan hanya dari bar yang sudah close dan akun yang dilaporkan
harness; tanpa jam dinding, tanpa jaringan, tanpa acak — dua eksekusi pada
data yang sama menghasilkan order yang sama.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Parameter (bps = 1/100 persen). Lihat catatan strategi di README.
DIP_SPAN = 480          # EMA acuan mesin DIP (8 jam bar 1 menit)
DIP_IN_BPS = 120        # beli bila close <= EMA * (1 - 120 bps)
DIP_OUT_BPS = 80        # jual bila close >= EMA * (1 + 80 bps)
TRAIL_ARM_BPS = 60      # trailing aktif sesudah untung sebesar ini
TRAIL_BPS = 100         # jarak trailing dari puncak (mesin DIP)
STOP_BPS = 250          # stop dari biaya rata-rata posisi
FAST_SPAN = 120         # EMA cepat mesin TREND (2 jam)
SLOW_SPAN = 720         # EMA lambat mesin TREND (12 jam)
TREND_TRAIL_BPS = 80    # jarak trailing dari puncak (mesin TREND)
SIZE_FRACTION = 1.0     # bagian ekuitas per posisi (maks 1 posisi)
COOLDOWN_BARS = 20      # jeda batch sesudah keluar sebelum masuk lagi
MAX_ENTRIES = 8         # batas jumlah masuk per jendela
LOSS_BREAKER = 0.06     # berhenti total bila ekuitas < awal * (1 - 6%)
BUY_SLIPPAGE_BPS = 200
SELL_SLIPPAGE_BPS = 200


class Ema:
    """EMA yang dimulai sebagai rata-rata `span` close pertama (seperti baseline kit)."""

    __slots__ = ("span", "k", "buf", "value")

    def __init__(self, span):
        self.span = span
        self.k = 2.0 / (span + 1)
        self.buf = []
        self.value = None

    def step(self, x):
        if self.value is None:
            self.buf.append(x)
            if len(self.buf) == self.span:
                self.value = sum(self.buf) / self.span
                self.buf = []
            return self.value
        self.value += self.k * (x - self.value)
        return self.value


class Bot:
    def __init__(self):
        self.dip_ema = Ema(DIP_SPAN)
        self.fast_ema = Ema(FAST_SPAN)
        self.slow_ema = Ema(SLOW_SPAN)
        self.mode = None          # None | "dip" | "trend" — mesin pemilik posisi
        self.pending_mode = None  # mesin yang order belinya baru dikirim
        self.peak = 0.0           # close tertinggi sejak masuk (satuan harga mentah)
        self.entries = 0
        self.cool_until = -1      # seq terakhir yang masih terkena jeda
        self.dead = False
        self.was_up = False
        self.start_capital = None

    # -- util ---------------------------------------------------------
    def _exit_orders(self, state, held):
        return [{
            "side": "sell",
            "symbol": SYMBOL,
            "qty": held.qty,
            "max_slippage_bps": SELL_SLIPPAGE_BPS,
        }]

    def _entry_orders(self, state):
        room = state.weight_room(SYMBOL)
        stake = int(state.equity * SIZE_FRACTION)
        notional = min(state.cash, room, stake)
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        if notional < max(min_notional, 1_000_000):
            return []
        return [{
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": notional,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        }]

    # -- logika utama ---------------------------------------------------
    def on_batch(self, state, batch):
        if self.start_capital is None:
            self.start_capital = int(state.hello["capital"]["quote_units"])

        # Langkah indikator hanya pada bar CBBTC yang benar-benar tiba.
        close = None
        for bar in batch["bars"]:
            if bar["symbol"] == SYMBOL:
                close = float(bar["c"])
        if close is None:
            return []
        dip_v = self.dip_ema.step(close)
        fast_v = self.fast_ema.step(close)
        slow_v = self.slow_ema.step(close)

        if state.warming_up:
            return []

        held = state.positions.get(SYMBOL)
        if state.equity < self.start_capital * (1.0 - LOSS_BREAKER):
            self.dead = True

        # --- sedang memegang posisi: kelola keluarnya ---
        if held is not None and held.qty > 0:
            if self.mode is None:
                self.mode = self.pending_mode or "dip"
                self.peak = close
            self.pending_mode = None
            if close > self.peak:
                self.peak = close
            value = state.value(SYMBOL, held.qty)
            cost = held.cost
            # Harga rata-rata per unit dalam satuan harga mentah bar (price_scale):
            # value(qty, p) = qty * p * 10^quote_scale / 10^(qty_scale + price_scale),
            # dibalik untuk p pada value = cost.
            qscale = 10 ** state.hello["capital"]["quote_scale"]
            pscale = 10 ** (state.symbols[SYMBOL]["qty_scale"] + state.symbols[SYMBOL]["price_scale"])
            avg_raw = cost * pscale / (held.qty * qscale)
            exit_now = False
            if self.mode == "dip":
                if dip_v is not None and close >= dip_v * (1 + DIP_OUT_BPS / 10_000):
                    exit_now = True
                if (self.peak >= avg_raw * (1 + TRAIL_ARM_BPS / 10_000)
                        and close <= self.peak * (1 - TRAIL_BPS / 10_000)):
                    exit_now = True
            else:  # trend
                if close <= self.peak * (1 - TREND_TRAIL_BPS / 10_000):
                    exit_now = True
                if fast_v is not None and slow_v is not None and fast_v < slow_v:
                    exit_now = True
            if value * 10_000 <= cost * (10_000 - STOP_BPS):
                exit_now = True
            if exit_now:
                self.mode = None
                self.cool_until = state.seq + COOLDOWN_BARS
                return self._exit_orders(state, held)
            return []

        # posisi kosong: mode dibersihkan
        self.mode = None

        # keadaan tren untuk deteksi "baru mulai naik"
        up = (fast_v is not None and slow_v is not None
              and fast_v > slow_v and close > fast_v)
        fresh_up = up and not self.was_up
        self.was_up = up

        if self.dead or self.entries >= MAX_ENTRIES or state.seq <= self.cool_until:
            self.pending_mode = None
            return []

        # --- mesin DIP: kapitulasi di bawah EMA lambat ---
        if dip_v is not None and close <= dip_v * (1 - DIP_IN_BPS / 10_000):
            orders = self._entry_orders(state)
            if orders:
                self.mode = None
                self.pending_mode = "dip"
                self.peak = close
                self.entries += 1
            return orders

        # --- mesin TREND: keadaan naik baru mulai ---
        if fresh_up:
            orders = self._entry_orders(state)
            if orders:
                self.pending_mode = "trend"
                self.peak = close
                self.entries += 1
            return orders

        self.pending_mode = None
        return []


bot = Bot()
makefun_bars.run(bot.on_batch)
