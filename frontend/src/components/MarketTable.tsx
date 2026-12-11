import { MarketSnapshot } from '../types.ts'

interface Props {
  market: Record<string, MarketSnapshot>
}

export function MarketTable({ market }: Props) {
  const bestScore = (s: MarketSnapshot) => Math.max(s.long_score || 0, s.short_score || 0)
  const entries = Object.entries(market)
    .map(([symbol, snapshot]) => ({ symbol, snapshot }))
    .sort((a, b) => bestScore(b.snapshot) - bestScore(a.snapshot) || b.snapshot.volume_24h - a.snapshot.volume_24h)

  return (
    <div className="card" style={{ gridColumn: '1 / -1' }}>
      <h2>Mercado</h2>
      {entries.length === 0 ? (
        <p>Aguardando dados de mercado...</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table className="market-table">
            <thead>
              <tr>
                <th>Par</th>
                <th>Mark</th>
                <th>Spread %</th>
                <th>OBI</th>
                <th>CVD</th>
                <th>BSR</th>
                <th>OI</th>
                <th>Funding %</th>
                <th>Long Score</th>
                <th>Short Score</th>
                <th>Sincronizado</th>
              </tr>
            </thead>
            <tbody>
              {entries.map(({ symbol, snapshot }) => (
                <tr key={symbol}>
                  <td><strong>{symbol}</strong></td>
                  <td>{snapshot.mark_price ? snapshot.mark_price.toFixed(snapshot.mark_price < 0.01 ? 8 : 4) : '-'}</td>
                  <td>{(snapshot.spread_pct * 100)?.toFixed(4)}%</td>
                  <td>{snapshot.obi?.toFixed(3)}</td>
                  <td className={snapshot.cvd >= 0 ? 'positive' : 'negative'}>
                    {snapshot.cvd?.toFixed(2)}
                  </td>
                  <td>{snapshot.buy_sell_ratio?.toFixed(3)}</td>
                  <td>{snapshot.open_interest ? (snapshot.open_interest / 1e6).toFixed(2) + 'M' : '-'}</td>
                  <td>{(snapshot.funding_rate * 100)?.toFixed(4)}%</td>
                  <td className="positive">{(snapshot.long_score || 0) > 0 ? snapshot.long_score.toFixed(1) : '-'}</td>
                  <td className="negative">{(snapshot.short_score || 0) > 0 ? snapshot.short_score.toFixed(1) : '-'}</td>
                  <td>{snapshot.book_synced ? '✅' : '⚠️'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
