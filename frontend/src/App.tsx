import { useEffect, useState } from 'react'
import './App.css'
import { DashboardState } from './types.ts'
import { StatusCard } from './components/StatusCard.tsx'
import { MetricsCard } from './components/MetricsCard.tsx'
import { PositionsTable } from './components/PositionsTable.tsx'
import { MarketTable } from './components/MarketTable.tsx'
import { CandidatesCard } from './components/CandidatesCard.tsx'
import { TradesTable } from './components/TradesTable.tsx'

function App() {
  const [state, setState] = useState<DashboardState | null>(null)
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    const ws = new WebSocket('ws://localhost:8000/ws')

    ws.onopen = () => {
      setConnected(true)
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        if (data.type === 'state') {
          setState(data)
        }
      } catch (err) {
        console.error('Failed to parse message', err)
      }
    }

    ws.onclose = () => setConnected(false)
    ws.onerror = () => setConnected(false)

    return () => {
      ws.close()
    }
  }, [])

  if (!state) {
    return (
      <div className="loading">
        <h1>Gate.io Trading Bot</h1>
        <p>Conectando ao backend...</p>
        <p>Status WS: {connected ? 'conectado' : 'desconectado'}</p>
      </div>
    )
  }

  return (
    <div className="app">
      <header>
        <h1>Gate.io Trading Bot Dashboard</h1>
        <span className={`badge ${connected ? 'ok' : 'error'}`}>
          {connected ? 'WS Conectado' : 'WS Desconectado'}
        </span>
        <span className={`badge status-${state.bot_status?.toLowerCase() || 'unknown'}`}>
          {state.bot_status || 'UNKNOWN'}
        </span>
      </header>

      {state.reconciliation_issues && state.reconciliation_issues.length > 0 && (
        <div className="card negative" role="alert">
          Divergência entre bot e Gate: {state.reconciliation_issues.join(', ')}. Novas entradas suspensas; confira posições e ordens na Gate.
        </div>
      )}

      <main className="grid">
        <StatusCard health={state.health} timestamp={state.timestamp} equity={state.equity || null} />
        <MetricsCard metrics={state.metrics} live={state.equity?.live} />
        <PositionsTable portfolio={state.portfolio} />
        <CandidatesCard topScores={state.top_scores || []} minEntryScore={state.min_entry_score || 80} />
        <MarketTable market={state.market} />
        <TradesTable trades={state.trades || []} live={state.equity?.live} />
      </main>
    </div>
  )
}

export default App
