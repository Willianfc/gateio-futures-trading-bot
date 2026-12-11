import { Health, Equity } from '../types.ts'

interface Props {
  health: Health | null
  timestamp: string
  equity: Equity | null
}

export function StatusCard({ health, timestamp, equity }: Props) {
  if (!health) {
    return (
      <div className="card">
        <h2>Status do Bot</h2>
        <p>Aguardando dados de saúde...</p>
        <small>Último update: {new Date(timestamp).toLocaleTimeString()}</small>
      </div>
    )
  }

  const totalPnl = equity ? (equity.realized ?? 0) + (equity.unrealized ?? 0) : 0
  const pnlClass = totalPnl > 0 ? 'positive' : totalPnl < 0 ? 'negative' : 'neutral'

  return (
    <div className="card">
      <h2>Status do Bot</h2>
      <div className="metrics-grid">
        <div className="metric">
          <div className="metric-label">WebSocket</div>
          <div className={`metric-value ${health.ws_connected ? 'positive' : 'negative'}`}>
            {health.ws_connected ? 'Conectado' : 'Desconectado'}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">Dados</div>
          <div className={`metric-value ${health.data_stale ? 'negative' : 'positive'}`}>
            {health.data_stale ? 'Stale' : 'Atualizados'}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">Kill Switch</div>
          <div className={`metric-value ${health.kill_switch ? 'negative' : 'positive'}`}>
            {health.kill_switch ? 'ATIVO' : 'Inativo'}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">Último Update</div>
          <div className="metric-value neutral">
            {new Date(timestamp).toLocaleTimeString()}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">{equity?.live ? 'Disponível Gate (conta inteira)' : 'Saldo Virtual'}</div>
          <div className="metric-value neutral">
            {equity?.current == null ? 'Indisponível' : `$${equity.current.toFixed(2)}`}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">{equity?.live ? 'PnL aberto do bot' : 'Gain / Loss'}</div>
          <div className={`metric-value ${pnlClass}`}>
            {equity?.live && equity.unrealized == null ? 'Indisponível' : `${totalPnl >= 0 ? '+' : ''}${totalPnl.toFixed(2)}`}
          </div>
        </div>
      </div>
      {equity && (equity.live ? (
        <div className="equity-detail">
          <span>Margem bot: ${(equity.position_margin ?? 0).toFixed(2)}</span>
          <span>BTC/externas: margem ${(equity.external_position_margin ?? 0).toFixed(2)}, PnL aberto ${(equity.external_unrealized ?? 0).toFixed(4)}</span>
          <span>Capital configurado: ${equity.initial.toFixed(2)} (não é saldo)</span>
          <span>Resultado realizado: não conciliado com a Gate</span>
        </div>
      ) : (
        <div className="equity-detail">
          <span>Capital inicial: ${equity.initial.toFixed(2)}</span>
          <span>Realizado: {(equity.realized ?? 0) >= 0 ? '+' : ''}${(equity.realized ?? 0).toFixed(2)}</span>
          <span>Aberto: {(equity.unrealized ?? 0) >= 0 ? '+' : ''}${(equity.unrealized ?? 0).toFixed(2)}</span>
        </div>
      ))}
    </div>
  )
}
