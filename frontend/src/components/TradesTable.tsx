import { ClosedTrade } from '../types.ts'

interface Props {
  trades: ClosedTrade[]
  live?: boolean
}

const reasonLabel: Record<string, string> = {
  stop_loss: 'Stop Loss',
  take_profit_1: 'Take Profit',
  take_profit_2: 'Take Profit 2',
  take_profit_3: 'Take Profit 3',
  max_duration: 'Tempo Máximo',
  max_position_loss: 'Perda Máxima',
  portfolio_take_profit: 'TP Portfólio',
  portfolio_stop_loss: 'SL Portfólio',
}

function fmtPrice(p: number) {
  return p ? p.toFixed(p < 0.01 ? 8 : 4) : '-'
}

export function TradesTable({ trades, live }: Props) {
  return (
    <div className="card" style={{ gridColumn: '1 / -1' }}>
      <h2>{live ? 'Operações live registradas localmente (não conciliadas)' : 'Histórico de Operações paper'}</h2>
      {trades.length === 0 ? (
        <p>Nenhuma operação fechada ainda.</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table className="market-table">
            <thead>
              <tr>
                <th>Par</th>
                <th>Direção</th>
                <th>Entrada</th>
                <th>Saída</th>
                <th>Margem</th>
                <th>PnL Bruto</th>
                <th>Taxas</th>
                <th>PnL Líquido</th>
                <th>Motivo</th>
                <th>Duração</th>
                <th>Fechado em</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((t) => {
                const durMin = t.opened_at && t.closed_at
                  ? Math.round((t.closed_at - t.opened_at) / 60)
                  : null
                const pnlClass = t.net_pnl > 0 ? 'positive' : 'negative'
                return (
                  <tr key={t.id}>
                    <td><strong>{t.contract}</strong></td>
                    <td className={t.direction === 'LONG' ? 'positive' : 'negative'}>
                      {t.direction}
                    </td>
                    <td>{fmtPrice(t.entry_price)}</td>
                    <td>{fmtPrice(t.exit_price)}</td>
                    <td>${t.margin?.toFixed(2)}</td>
                    <td className={t.gross_pnl >= 0 ? 'positive' : 'negative'}>
                      {t.gross_pnl >= 0 ? '+' : ''}{t.gross_pnl?.toFixed(4)}
                    </td>
                    <td>${t.fees?.toFixed(4)}</td>
                    <td className={pnlClass}>
                      <strong>{t.net_pnl >= 0 ? '+' : ''}${t.net_pnl?.toFixed(4)}</strong>
                    </td>
                    <td>{reasonLabel[t.close_reason] || t.close_reason}</td>
                    <td>{durMin !== null ? `${durMin}min` : '-'}</td>
                    <td>{t.closed_at ? new Date(t.closed_at * 1000).toLocaleString() : '-'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
