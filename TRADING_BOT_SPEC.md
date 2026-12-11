# SPEC: Gate.io Perpetual Futures Bot

## CORE LOOP

```
SCAN → SELECT (≤2 altcoins) → OPEN (2×$10 margin, 10x leverage) →
MONITOR → CLOSE (trigger) → SCAN
```

Triggers de fechamento (qualquer um):
- `portfolio_net_pnl >= +$2.00` → fechar TUDO → cooldown 30s → SCAN
- `portfolio_net_pnl <= -$5.00` → fechar TUDO → cooldown 120s → SCAN
- posição individual `<= -$2.50` → fechar só ela → manter/buscar outra
- technical invalidation → fechar posição afetada
- `MAX_POSITION_DURATION` atingido → reavaliar / fechar

**BTC_USDT = JAMAIS candidato. Apenas regime de mercado.**

---

## .env.example

```env
GATE_API_KEY=
GATE_API_SECRET=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=

LIVE_TRADING=false

TOTAL_CAPITAL_USD=20
MAX_POSITIONS=2
MARGIN_PER_POSITION_USD=10
DEFAULT_LEVERAGE=10
MAX_LEVERAGE=10

MAX_POSITION_LOSS_USD=2.50
MAX_PORTFOLIO_LOSS_USD=5.00
PORTFOLIO_TAKE_PROFIT_USD=2.00

MIN_ENTRY_SCORE=80

BTC_REFERENCE_ONLY=true

# Liquidez
MIN_24H_VOLUME_USD=5000000
MAX_SPREAD_PCT=0.05
MIN_BOOK_DEPTH_USD=50000
MAX_EXPECTED_SLIPPAGE_PCT=0.10
MIN_CONTRACT_AGE_HOURS=168

# Volatilidade
MIN_ATR_PCT=0.3
MAX_ATR_PCT=8.0

# Duração máxima por posição
MAX_POSITION_DURATION_MINUTES=120

# Cooldown
PROFIT_COOLDOWN_SECONDS=30
LOSS_COOLDOWN_SECONDS=120

DATABASE_URL=sqlite:///data/trading.db
LOG_LEVEL=INFO
```

---

## GATE.IO API

**REST base:** `https://fx-api.gateio.ws/api/v4`
**WebSocket:** `wss://fx-ws.gateio.ws/v4/ws/usdt`
**Auth:** HMAC-SHA512 sobre `method\nurl_path\nquery_string\nbody\ntimestamp`

### Endpoints essenciais

| Propósito | Endpoint |
|-----------|----------|
| Lista contratos | `GET /futures/usdt/contracts` |
| Candles históricos | `GET /futures/usdt/candlesticks?contract=X&interval=1m&limit=500` |
| Order book snapshot | `GET /futures/usdt/order_book?contract=X&interval=0&limit=100` |
| Saldo | `GET /futures/usdt/accounts` |
| Posições abertas | `GET /futures/usdt/positions` |
| Criar ordem | `POST /futures/usdt/orders` |
| Cancelar ordem | `DELETE /futures/usdt/orders/{order_id}` |
| Set leverage | `POST /futures/usdt/positions/{contract}/leverage` |

### Cálculo de quantity (CRÍTICO — nunca assuma qty = USD / price)

```python
# Ler do contrato antes de qualquer ordem:
# quanto_multiplier  ex: 0.0001 para BTC, varia por símbolo
# order_size_min     tamanho mínimo em contratos
# order_size_step    incremento mínimo

margin_usd  = 10.0
leverage    = 10
notional    = margin_usd * leverage           # $100
contracts   = notional / (price * quanto_multiplier)
contracts   = floor(contracts / order_size_step) * order_size_step
contracts   = max(contracts, order_size_min)

# Se contracts calculado resultar em margem > MARGIN_PER_POSITION_USD: rejeitar
```

Sempre consultar `GET /futures/usdt/contracts/{symbol}` antes de abrir ordem.

### WebSocket channels

```json
{"time":1,"channel":"futures.candlesticks","event":"subscribe","payload":["1m","ETH_USDT"]}
{"time":1,"channel":"futures.order_book_update","event":"subscribe","payload":["ETH_USDT","100ms","20"]}
{"time":1,"channel":"futures.contract_stats","event":"subscribe","payload":["ETH_USDT"]}
{"time":1,"channel":"futures.trades","event":"subscribe","payload":["ETH_USDT"]}
{"time":1,"channel":"futures.book_ticker","event":"subscribe","payload":["ETH_USDT"]}
```

**Timeframes por ativo:** `1m`, `5m`, `15m`, `1h`, `4h`

### Order book — sincronização correta

1. Subscribe `futures.order_book_update`
2. Bufferizar updates
3. `GET /futures/usdt/order_book` → obtém snapshot com `id`
4. Descartar updates onde `u <= snapshot.id`
5. Aplicar updates onde `U <= snapshot.id + 1 <= u`
6. Gap detectado (update.U > livro_atual.id + 1) → descartar → novo snapshot

---

## UNIVERSO OPERÁVEL

```python
contratos_validos = [
    c for c in todos_contratos
    if c.settle == "usdt"
    and c.type == "direct"
    and c.in_delisting == False
    and c.name != "BTC_USDT"   # BTC_USDT → reference_only=True
]
```

Filtros de pré-qualificação (rejeitar antes do scoring):
- volume_24h_usd < `MIN_24H_VOLUME_USD`
- spread_pct > `MAX_SPREAD_PCT`
- book_depth_usd < `MIN_BOOK_DEPTH_USD`
- slippage estimado > `MAX_EXPECTED_SLIPPAGE_PCT`
- idade do contrato < `MIN_CONTRACT_AGE_HOURS`
- dados WebSocket stale (sem update > 30s)

---

## INDICADORES (por ativo)

**Trend:** EMA 9, 21, 50, 200 | Distância e slope da EMA21/50
**Momentum:** RSI 7, RSI 14 | MACD + signal + histogram | ROC | ADX
**Volatilidade:** ATR | Bollinger Bands | Realized volatility | Range 5m/15m/1h
**Volume:** ratio 1m/5m/15m vs média | volume_zscore | aceleração
**Trade flow:** CVD (1m/5m/15m/slope) | buy_sell_ratio | large_trade_ratio
**Order book:** OBI = bid_vol / (bid_vol + ask_vol) | microprice | spread_pct | depth 0.1%/0.5%/1%
**Derivativos:** OI delta 1m/5m/15m/1h | funding_rate | long/short liquidações | LSR taker/account

**BTC:** todos os indicadores acima nos timeframes 1m/5m/15m/1h/4h → classificar regime

---

## BTC REGIME

| Regime | Condição |
|--------|----------|
| BULLISH | EMA9>21>50, ADX>25, RSI 50-70 |
| BEARISH | EMA9<21<50, ADX>25, RSI 30-50 |
| NEUTRAL | ADX<20, range estreito |
| HIGH_VOLATILITY | ATR > 2× média 20p |
| BREAKDOWN | Fechamento < EMA50 com volume > 2× |
| BREAKOUT | Fechamento > resistência com volume > 2× |

---

## SCORING (0–100)

| Componente | Peso | LONG | SHORT |
|------------|-----:|------|-------|
| trend | 15 | EMA9>21>50, preço>VWAP | EMA9<21<50, preço<VWAP |
| momentum | 15 | RSI 45-70, MACD+, ROC+ | RSI 30-55, MACD-, ROC- |
| volume | 15 | ratio>1.5, aceleração+ | ratio>1.5, aceleração+ |
| trade_flow | 15 | CVD+, BSR>0.55 | CVD-, BSR<0.45 |
| open_interest | 10 | preço↑ OI↑ | preço↓ OI↑ |
| order_book | 10 | OBI>0.55 | OBI<0.45 |
| derivatives | 5 | funding neutro/negativo | funding neutro/positivo |
| btc_regime | 5 | não BREAKDOWN | não BREAKOUT |
| liquidity | 5 | passa todos os filtros | passa todos os filtros |
| volatility | 5 | ATR entre MIN e MAX | ATR entre MIN e MAX |
| **TOTAL** | **100** | | |

**Penalidades Anti-FOMO (subtrair do score):**

| Condição | Penalidade |
|----------|-----------|
| RSI > 80 ou < 20 | -15 |
| Preço > 3×ATR da EMA21 | -10 |
| Funding > 0.1% ou < -0.1% | -10 |
| Volume spike > 5× média (climax) | -10 |
| Movimento vertical > 5% em 5min | -15 |
| Liquidações excessivas recentes | -10 |

Não chamar score de "probabilidade". É um ranking de qualidade de setup.

---

## SELEÇÃO DE CANDIDATOS

1. Calcular `long_score` e `short_score` para cada ativo elegível
2. Para cada ativo: `best_score = max(long_score, short_score)`, `direction = argmax`
3. Ordenar por `best_score` decrescente
4. Selecionar top 2 com `best_score >= MIN_ENTRY_SCORE`
5. Se os 2 candidatos tiverem `correlation_1h > 0.85`: descartar o de menor score e buscar o próximo

---

## RISCO E STOPS

### Stop técnico (por posição)
```python
stop_distance = max(atr * 1.5, swing_low_distance)  # LONG
stop_distance = max(atr * 1.5, swing_high_distance)  # SHORT

# Validar: perda até o stop <= MAX_POSITION_LOSS_USD
max_loss_pct = MAX_POSITION_LOSS_USD / (margin * leverage)
if stop_distance_pct > max_loss_pct:
    # Reduzir position size proporcionalmente
    # Se contracts < order_size_min: não entrar
```

### Take profits
```python
TP1 = entry + atr * 1.0   # fechar 40%
TP2 = entry + atr * 2.0   # fechar 40%
TP3 = entry + atr * 3.0   # fechar 20%
# (SHORT: inverter sinal)
```

### Portfolio
```python
portfolio_net_pnl = pnl_pos1 + pnl_pos2 - fees_total - funding_total

if portfolio_net_pnl >= PORTFOLIO_TAKE_PROFIT_USD:  # +$2.00
    close_all() → cooldown PROFIT → SCAN

if portfolio_net_pnl <= -MAX_PORTFOLIO_LOSS_USD:    # -$5.00
    close_all() → cooldown LOSS → SCAN
```

Posição perdedora **não** pode ficar aberta ilimitadamente porque a outra está ganhando.
Cada posição mantém seu stop individual independentemente do PnL agregado.

---

## EXECUÇÃO

```python
# Preferir limit IOC se spread < 0.03%
# Usar market se spread pequeno e slippage estimado aceitável
order = {
    "contract": symbol,
    "size": contracts,        # positivo=LONG, negativo=SHORT
    "price": "0",             # "0" = market
    "tif": "ioc",
    "reduce_only": False
}
POST /futures/usdt/orders
```

Verificar fill via `GET /futures/usdt/orders/{order_id}` ou WebSocket `futures.orders`.
Se partial fill ou não executado: cancelar e reavaliar.

---

## STATE MACHINE

```
STARTING
  └─ carregar config, validar credentials
SYNCING
  └─ descobrir contratos, carregar candles históricos, iniciar WebSocket
SCANNING
  └─ calcular features + scores para todos os ativos elegíveis
SIGNAL_FOUND
  └─ validar candidatos, verificar correlação, verificar saldo
VALIDATING
  └─ consultar exchange: posições abertas, ordens pendentes
OPENING
  └─ set leverage, calcular qty, enviar ordens
POSITION_ACTIVE
  └─ monitorar PnL, stops, TP, duração
EXITING
  └─ fechar posições, registrar PnL
  └─ → SCANNING (após cooldown)
```

**KILL_SWITCH** (bloqueia novas ordens):
- WebSocket desconectado > 10s
- Dados stale (sem candle > 60s)
- Order book fora de sincronia
- API errors consecutivos > 3
- Posição com status desconhecido

---

## RESTART RECOVERY

```python
# Na inicialização, SEMPRE:
open_positions = GET /futures/usdt/positions  # exchange é a truth
open_orders    = GET /futures/usdt/orders?status=open

# Reconstruir estado interno a partir da exchange
# NUNCA assumir "sem posições" porque banco local está vazio
```

---

## TELEGRAM — MENSAGENS

**Antes da entrada:**
```
🚨 SIGNAL APPROVED
PAIR: {symbol} | DIR: {LONG/SHORT}
ENTRY: {price} | STOP: {stop} | TP1/2/3: {tp1}/{tp2}/{tp3}
MARGIN: ${margin} | LEV: {lev}x
SCORE: {score}/100 | BTC: {regime}
VOL_RATIO: {vr} | CVD: {cvd} | OI∆: {oi} | FUND: {fund}% | OBI: {obi}
RISK: ${risk} | R:R: {rr}
```

**Ordem enviada:** `🚀 ENTRY SENT {symbol} {side} {size}c @ ~{price}`

**Filled:** `✅ FILLED {symbol} {side} @ {filled_price} | {size}c | stop={stop}`

**Fechamento:**
```
🏁 CLOSED {symbol}
ENTRY: {entry} → EXIT: {exit}
GROSS: ${gross} | FEES: ${fees} | FUND: ${fund}
NET: ${net} | REASON: {reason}
```

**Ciclo completo:**
```
📊 CYCLE COMPLETE
{symbol_1}: ${pnl_1}
{symbol_2}: ${pnl_2}
NET: ${net_pnl} | WALLET: ${wallet}
→ SCANNING FOR NEW OPPORTUNITIES
```

---

## ARQUITETURA

```
src/
├── config/settings.py          # Pydantic BaseSettings, carrega .env
├── exchange/
│   ├── gate_auth.py            # HMAC-SHA512
│   ├── gate_rest.py            # httpx AsyncClient
│   ├── gate_ws.py              # WebSocket manager + reconnect
│   └── contracts.py            # Descoberta, filtro, cache
├── market/
│   ├── candles.py              # Histórico + update incremental
│   ├── trades.py               # Stream de trades → CVD, BSR
│   ├── orderbook.py            # Livro local com sync/gap detection
│   ├── contract_stats.py       # OI, funding, liquidações, LSR
│   └── market_state.py         # Agregador por símbolo
├── features/
│   ├── technical.py            # EMA, RSI, MACD, ADX, ATR, VWAP, BB
│   ├── volume.py               # Ratios, zscore, aceleração
│   ├── trade_flow.py           # CVD, BSR, large_trade_ratio
│   ├── derivatives.py          # OI delta, funding, liquidações, LSR
│   ├── btc_regime.py           # Classificação de regime
│   ├── liquidity.py            # Filtros de liquidez
│   └── volatility.py           # ATR%, realized vol, range
├── strategy/
│   ├── scorer.py               # long_score + short_score (0-100)
│   ├── selector.py             # Top 2, correlação, MIN_ENTRY_SCORE
│   └── signal.py               # dataclass Signal tipado
├── risk/
│   ├── position_size.py        # Margin → contracts (quanto_multiplier)
│   ├── stop.py                 # Stop técnico ATR + estrutura
│   ├── targets.py              # TP1, TP2, TP3
│   └── portfolio.py            # PnL agregado, stop global, TP global
├── execution/
│   ├── base.py                 # ABC ExecutionBroker
│   ├── paper.py                # PaperBroker (simula fills com preço real)
│   └── gate_live.py            # GateLiveBroker (ordens reais)
├── portfolio/
│   ├── manager.py              # Estado das posições ativas
│   └── cycle_manager.py        # Ciclos, métricas históricas
├── telegram/
│   ├── client.py               # httpx async bot
│   └── messages.py             # Templates formatados
├── storage/
│   ├── database.py             # aiosqlite
│   ├── models.py               # Tabelas: contracts, candles, signals,
│   │                           #   orders, fills, positions, cycles,
│   │                           #   portfolio_snapshots, bot_events
│   └── repository.py
├── monitoring/
│   ├── health.py               # Kill switch, staleness check
│   └── metrics.py              # win_rate, PF, drawdown, PnL por ativo
└── main.py                     # State machine + orquestração asyncio
```

**Interface ExecutionBroker** — estratégia não muda ao trocar paper → live:
```python
class ExecutionBroker(ABC):
    async def open_position(self, signal: Signal) -> Order: ...
    async def close_position(self, position_id: str, reason: str) -> Fill: ...
    async def get_open_positions(self) -> list[Position]: ...
    async def get_balance(self) -> float: ...
```

---

## FASES DE DESENVOLVIMENTO

### FASE 1 — Bootstrap (ENTREGAR PRIMEIRO)
- `config/settings.py` Pydantic BaseSettings
- `.env.example` completo com todos os defaults
- `exchange/gate_auth.py` + `gate_rest.py`
- `exchange/contracts.py`: `GET /futures/usdt/contracts`
  - Filtrar: settle=usdt, in_delisting=false, excluir BTC_USDT
  - Salvar em SQLite (tabela contracts)
- `storage/` básico
- Testes: auth signature, filtro de contratos, cálculo de quantity

### FASE 2 — Candles Históricos
- `market/candles.py`
- 500 candles por timeframe (1m,5m,15m,1h,4h) via REST
- Salvar em SQLite
- Calcular EMA/RSI básicos para validar pipeline

### FASE 3 — WebSocket
- `exchange/gate_ws.py` com reconnect automático
- Channels: candlesticks, trades, book_ticker, order_book_update, contract_stats

### FASE 4 — Order Book Local
- `market/orderbook.py` com sync/gap detection

### FASE 5 — Features
- Todos os indicadores + volume + trade_flow + derivatives

### FASE 6 — BTC Regime
- `features/btc_regime.py`

### FASE 7 — Scoring
- `strategy/scorer.py` com penalidades Anti-FOMO

### FASE 8 — Seleção
- `strategy/selector.py` com correlação

### FASE 9 — Risco
- `risk/` completo: stops, targets, position sizing

### FASE 10 — Paper Execution
- `execution/paper.py` + state machine completa
- Testar ciclos completos em paper mode

### FASE 11 — Telegram
- `telegram/` com todas as mensagens

### FASE 12 — Portfolio / Cycle Manager
- `portfolio/` com métricas históricas

### FASE 13 — Live Execution
- `execution/gate_live.py`
- Ativar somente com LIVE_TRADING=true + credentials

### FASE 14 — Recovery / Restart
- Reconstrução de estado a partir da exchange no startup

### FASE 15 — Testes + Observabilidade
- Suite completa de testes unitários
- `monitoring/` com health check e métricas

---

## TESTES OBRIGATÓRIOS

```
tests/
├── test_auth.py           # HMAC-SHA512 signature correta
├── test_contracts.py      # Filtro, BTC exclusão, campos obrigatórios
├── test_quantity.py       # quanto_multiplier, step, min_size, edge cases
├── test_scoring.py        # long_score + short_score bounds 0-100
├── test_antifomo.py       # Penalidades aplicadas corretamente
├── test_portfolio.py      # PnL agregado, stop global, TP global
├── test_position_size.py  # Margin → contracts → validação de risco
├── test_orderbook.py      # Sync, gap detection, rebuild
└── test_statemachine.py   # Transições de estado válidas
```

---

## SEGURANÇA

```python
# NUNCA logar credentials:
# logger.info(f"Key: {settings.gate_api_key}")  ← PROIBIDO

# Startup validation:
if settings.live_trading:
    if not settings.gate_api_key or not settings.gate_api_secret:
        raise RuntimeError("LIVE_TRADING=true requer GATE_API_KEY e GATE_API_SECRET")

# Warning de permissão de saque:
# Se API key tiver withdrawal permission detectado:
logger.critical("⚠️  CRÍTICO: API key possui permissão de SAQUE. Remova imediatamente.")
```

`.env` deve estar no `.gitignore`. Nunca commitar secrets.

---

## REGRAS INVIOLÁVEIS

1. `BTC_USDT` → `reference_only=True`, jamais candidato a posição
2. Quantity → sempre via `quanto_multiplier` do contrato (nunca `qty = USD / price`)
3. Live mode → só com `LIVE_TRADING=true` AND credentials presentes
4. Restart → consultar exchange; banco local é cache, não source of truth
5. Kill switch → qualquer dado stale bloqueia novas ordens
6. Sem martingale → perda não aumenta tamanho da próxima posição
7. Sem averaging down → posição perdedora não recebe margem adicional
8. Sem obrigatoriedade de direções diferentes → LONG+LONG e SHORT+SHORT são válidos
9. PnL agregado → soma de posições individuais (não existe "preço médio" entre moedas diferentes)
10. Cada posição mantém stop individual independentemente do PnL do portfólio
