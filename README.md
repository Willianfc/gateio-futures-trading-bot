# Gate.io Perpetual Futures Trading Bot

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-williandev-orange)](https://ko-fi.com/williandev)

Autonomous trading bot for Gate.io USDT perpetual futures, built in Python 3.12+
with `asyncio`, WebSocket and REST. Runs in **paper trading mode by default** —
live trading is opt-in via environment variables.

## Features

- Monitors Gate.io USDT perpetual contracts in real time (WebSocket + REST)
- Uses `BTC_USDT` **only** as a market regime reference — never traded
- Selects at most 2 altcoin/memecoin candidates per cycle via technical scoring
- Paper broker for safe testing + Gate.io live broker for real execution
- FastAPI backend with WebSocket streaming to a React/TypeScript dashboard
- Telegram notifications for signals, fills and exits
- SQLite persistence for trades, cycles and metrics
- Risk engine: ATR-based stops, portfolio take-profit/stop-loss, kill switch

## Stack

- **Backend**: Python 3.12+, asyncio, httpx, websockets, FastAPI, uvicorn,
  pydantic / pydantic-settings, aiosqlite, numpy, pandas
- **Frontend**: React 18, TypeScript, Vite
- **Storage**: SQLite

## Getting started

### Backend

```bash
# Python 3.12+
python -m venv venv
# Windows
venv\Scripts\activate
# Linux/Mac
source venv/bin/activate

pip install -e ".[dev]"
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

### Run

```bash
python -m src.main
```

- API: `http://localhost:8000`
- Dashboard: `http://localhost:5173`

### Tests

```bash
pytest tests/
```

## Configuration

Copy `.env.example` to `.env` and fill in the values:

```bash
cp .env.example .env
```

### Where to get each key

| Variable | Where to get it |
|----------|-----------------|
| `GATE_API_KEY` / `GATE_API_SECRET` | Gate.io → API Management → create an API key with futures permissions. **Required only for `LIVE_TRADING=true`.** |
| `TELEGRAM_BOT_TOKEN` | Create a bot with [@BotFather](https://t.me/BotFather) on Telegram |
| `TELEGRAM_CHAT_ID` | Send a message to your bot, then check `https://api.telegram.org/bot<TOKEN>/getUpdates` |

### Key settings

- `LIVE_TRADING=false` → paper mode (default, safe, no keys needed)
- `LIVE_TRADING=true` → requires `GATE_API_KEY` + `GATE_API_SECRET`
- `TOTAL_CAPITAL_USD`, `MAX_POSITIONS`, `MARGIN_PER_POSITION_USD`,
  `DEFAULT_LEVERAGE` — position sizing
- `MAX_PORTFOLIO_LOSS_USD`, `PORTFOLIO_TAKE_PROFIT_USD` — portfolio-level
  stop-loss / take-profit
- `SYMBOL_WHITELIST` — comma-separated pairs; empty = all eligible contracts
- `KILL_SWITCH_MIN_AVAILABLE_USD`, `MAX_CONSECUTIVE_LOSSES` — halt new
  entries (0 = disabled)

> ⚠️ Never commit `.env`. It is already gitignored.

## API endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /health` | Health check |
| `GET /status` | Bot status, portfolio, metrics |
| `GET /positions` | Open positions |
| `GET /signals` | Generated signals |
| `GET /cycles` | Completed cycles |
| `GET /market` | Market snapshot |
| `GET /config` | Active config (no secrets) |
| `WS /ws` | Real-time updates for the frontend |

## Bot cycle

```
SCANNING → SIGNAL_FOUND → VALIDATING → OPENING → POSITION_ACTIVE → EXITING → SCANNING
```

Main rules:

- Max 2 simultaneous positions, $10 margin each, 10x leverage
- Close everything if `portfolio_net_pnl >= +$2` or `<= -$5` (defaults)
- Per-position stop based on ATR + market structure
- No martingale, no averaging down

## Project structure

```
.
├── src/                     # Python backend
│   ├── config/              # Settings via Pydantic
│   ├── exchange/            # Gate.io REST, WebSocket, auth, contracts
│   ├── market/              # Candles, order book, trades, stats
│   ├── features/            # Indicators, volume, flow, derivatives
│   ├── strategy/            # Scoring and candidate selection
│   ├── risk/                # Position sizing, stops, targets, portfolio
│   ├── execution/           # PaperBroker and GateLiveBroker
│   ├── portfolio/           # Position and cycle management
│   ├── telegram/            # Notifications
│   ├── storage/             # SQLite + Repository
│   ├── monitoring/          # Health, kill switch, metrics
│   ├── api/                 # FastAPI + WebSocket
│   └── main.py              # Orchestration
├── frontend/                # React + Vite + TypeScript dashboard
├── tests/                   # Tests
├── data/                    # SQLite (not versioned)
└── logs/                    # Logs (not versioned)
```

## Known limitations

- Trade with caution: this is an experimental bot. Past performance does not
  guarantee future results — you can lose your entire capital.
- Designed for small capital (~$20 default); not tested at institutional size.
- Gate.io only — no multi-exchange support.

## ☕ Support this project

This project is open-source and free. If it helped you, consider supporting —
it helps keep development going and new bots coming.

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/williandev)

**Crypto donations**

| Coin | Address |
|------|---------|
| Solana (SOL) | `G72iZdL88jHPgU3N2nPACVea9vrXJnMPBEwFp7MKg1S3` |
| Ethereum (ETH) | `0x9B61b863a3B88feCb98F7530e6Caf7D620a35E6f` |
| Bitcoin (BTC) | `bc1qc7ds7jtypuc9tu09x8txvx5pfxaap8qtae7at7` |

**Contact:** willianfcamara.dev@gmail.com

---

# 🇧🇷 Bot de Trading de Futuros Perpétuos Gate.io

[![Licença: MIT](https://img.shields.io/badge/Licença-MIT-yellow.svg)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-williandev-orange)](https://ko-fi.com/williandev)

Bot autônomo de trading de futuros perpétuos USDT na Gate.io, construído em
Python 3.12+ com `asyncio`, WebSocket e REST. Roda em **modo paper por padrão** —
o modo live é ativado manualmente via variáveis de ambiente.

## Features

- Monitora contratos perpétuos USDT da Gate.io em tempo real (WebSocket + REST)
- Usa `BTC_USDT` **apenas** como referência de regime de mercado — nunca operado
- Seleciona no máximo 2 altcoins/memecoins por ciclo via scoring técnico
- Paper broker para testes seguros + broker live da Gate.io para execução real
- Backend FastAPI com streaming WebSocket para dashboard React/TypeScript
- Notificações via Telegram de sinais, entradas e saídas
- Persistência em SQLite para trades, ciclos e métricas
- Motor de risco: stops baseados em ATR, take-profit/stop-loss de portfólio,
  kill switch

## Stack

- **Backend**: Python 3.12+, asyncio, httpx, websockets, FastAPI, uvicorn,
  pydantic / pydantic-settings, aiosqlite, numpy, pandas
- **Frontend**: React 18, TypeScript, Vite
- **Storage**: SQLite

## Como rodar

### Backend

```bash
# Python 3.12+
python -m venv venv
# Windows
venv\Scripts\activate
# Linux/Mac
source venv/bin/activate

pip install -e ".[dev]"
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

### Executar

```bash
python -m src.main
```

- API: `http://localhost:8000`
- Dashboard: `http://localhost:5173`

### Testes

```bash
pytest tests/
```

## Configuração

Copie `.env.example` para `.env` e preencha os valores:

```bash
cp .env.example .env
```

### Onde obter cada chave

| Variável | Onde obter |
|----------|------------|
| `GATE_API_KEY` / `GATE_API_SECRET` | Gate.io → API Management → crie uma chave com permissão de futuros. **Obrigatória apenas para `LIVE_TRADING=true`.** |
| `TELEGRAM_BOT_TOKEN` | Crie um bot com [@BotFather](https://t.me/BotFather) no Telegram |
| `TELEGRAM_CHAT_ID` | Envie uma mensagem para seu bot e veja em `https://api.telegram.org/bot<TOKEN>/getUpdates` |

### Configurações principais

- `LIVE_TRADING=false` → modo paper (padrão, seguro, sem chaves)
- `LIVE_TRADING=true` → exige `GATE_API_KEY` + `GATE_API_SECRET`
- `TOTAL_CAPITAL_USD`, `MAX_POSITIONS`, `MARGIN_PER_POSITION_USD`,
  `DEFAULT_LEVERAGE` — dimensionamento de posição
- `MAX_PORTFOLIO_LOSS_USD`, `PORTFOLIO_TAKE_PROFIT_USD` — stop-loss /
  take-profit do portfólio
- `SYMBOL_WHITELIST` — pares separados por vírgula; vazio = todos os
  contratos elegíveis
- `KILL_SWITCH_MIN_AVAILABLE_USD`, `MAX_CONSECUTIVE_LOSSES` — interrompe
  novas entradas (0 = desativado)

> ⚠️ Nunca commite o `.env`. Ele já está no `.gitignore`.

## Endpoints da API

| Endpoint | Descrição |
|----------|-----------|
| `GET /health` | Health check |
| `GET /status` | Status do bot, portfólio, métricas |
| `GET /positions` | Posições abertas |
| `GET /signals` | Sinais gerados |
| `GET /cycles` | Ciclos completados |
| `GET /market` | Snapshot de mercado |
| `GET /config` | Configuração ativa (sem secrets) |
| `WS /ws` | Atualizações em tempo real para o frontend |

## Ciclo do bot

```
SCANNING → SIGNAL_FOUND → VALIDATING → OPENING → POSITION_ACTIVE → EXITING → SCANNING
```

Regras principais:

- Máximo 2 posições simultâneas, $10 de margem cada, alavancagem 10x
- Fecha tudo se `portfolio_net_pnl >= +$2` ou `<= -$5` (padrões)
- Stop por posição baseado em ATR + estrutura de mercado
- Sem martingale, sem averaging down

## Estrutura do projeto

```
.
├── src/                     # Backend Python
│   ├── config/              # Settings via Pydantic
│   ├── exchange/            # Gate.io REST, WebSocket, auth, contratos
│   ├── market/              # Candles, order book, trades, stats
│   ├── features/            # Indicadores, volume, fluxo, derivativos
│   ├── strategy/            # Scoring e seleção de candidatos
│   ├── risk/                # Position sizing, stops, targets, portfolio
│   ├── execution/           # PaperBroker e GateLiveBroker
│   ├── portfolio/           # Gerenciamento de posições e ciclos
│   ├── telegram/            # Notificações
│   ├── storage/             # SQLite + Repository
│   ├── monitoring/          # Health, kill switch, métricas
│   ├── api/                 # FastAPI + WebSocket
│   └── main.py              # Orquestração
├── frontend/                # Dashboard React + Vite + TypeScript
├── tests/                   # Testes
├── data/                    # SQLite (não versionado)
└── logs/                    # Logs (não versionado)
```

## Limitações conhecidas

- Opere com cautela: este é um bot experimental. Performance passada não
  garante resultados futuros — você pode perder todo o capital.
- Projetado para capital pequeno (~$20 padrão); não testado em escala
  institucional.
- Somente Gate.io — sem suporte multi-exchange.

## ☕ Apoie o projeto

Este projeto é open-source e gratuito. Se ele te ajudou, considere apoiar —
ajuda a manter o desenvolvimento e novos bots chegando.

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/williandev)

**Doações em cripto**

| Moeda | Endereço |
|-------|----------|
| Solana (SOL) | `G72iZdL88jHPgU3N2nPACVea9vrXJnMPBEwFp7MKg1S3` |
| Ethereum (ETH) | `0x9B61b863a3B88feCb98F7530e6Caf7D620a35E6f` |
| Bitcoin (BTC) | `bc1qc7ds7jtypuc9tu09x8txvx5pfxaap8qtae7at7` |

**Contato:** willianfcamara.dev@gmail.com
