import { Metrics } from '../types.ts'

interface Props {
  metrics: Metrics
  live?: boolean
}

function fmt(num: number): string {
  return num.toFixed(4)
}

export function MetricsCard({ metrics, live }: Props) {
  const items: { label: string; key: keyof Metrics; positive?: boolean }[] = [
    { label: 'Total Trades', key: 'trades_total' },
    { label: 'Win Rate %', key: 'win_rate' },
    { label: 'Net PnL', key: 'net_pnl', positive: true },
    { label: 'Gross Profit', key: 'gross_profit', positive: true },
    { label: 'Gross Loss', key: 'gross_loss', positive: false },
    { label: 'Fees Total', key: 'fees_total' },
    { label: 'Funding Total', key: 'funding_total' },
    { label: 'Avg Win', key: 'average_win', positive: true },
    { label: 'Avg Loss', key: 'average_loss', positive: false },
    { label: 'Profit Factor', key: 'profit_factor' },
    { label: 'Max Drawdown', key: 'max_drawdown', positive: false },
    { label: 'PnL Long', key: 'pnl_long', positive: true },
    { label: 'PnL Short', key: 'pnl_short', positive: true },
  ]

  return (
    <div className="card">
      <h2>{live ? 'Histórico local live (estimado)' : 'Métricas paper'}</h2>
      <div className="metrics-grid">
        {items.map((item) => {
          const value = metrics[item.key] ?? 0
          let cls = 'neutral'
          if (item.positive === true) cls = value >= 0 ? 'positive' : 'negative'
          if (item.positive === false) cls = value < 0 ? 'positive' : 'negative'
          return (
            <div className="metric" key={item.key}>
              <div className="metric-label">{item.label}</div>
              <div className={`metric-value ${cls}`}>{fmt(value)}</div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
