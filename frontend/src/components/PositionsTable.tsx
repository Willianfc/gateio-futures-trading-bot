import { PortfolioState } from '../types.ts'

interface Props {
  portfolio: PortfolioState
}

export function PositionsTable({ portfolio }: Props) {
  const positions = portfolio?.positions ?? []
  const external = portfolio?.external_positions ?? []

  return (
    <div className="card">
      <h2>{portfolio?.source === 'gate' ? 'Posições na Gate (bot e externas)' : 'Posições Abertas'}</h2>
      {positions.length + external.length === 0 ? (
        <p>Nenhuma posição aberta.</p>
      ) : (
        <div className="positions-list">
          {positions.length === 0 && portfolio.source === 'gate' && <p>Nenhuma posição do bot aberta.</p>}
          {[...positions, ...external].map((pos, idx) => {
            const pnlClass = pos.unrealized_pnl >= 0 ? 'positive' : 'negative'
            return (
              <div className="position" key={idx}>
                <div className="symbol">
                  {pos.symbol} <span className={`direction ${pos.direction.toLowerCase()}`}>{pos.direction}</span>
                  {pos.managed === false && <span className="negative"> — não gerenciada pelo bot</span>}
                </div>
                <div>Tamanho: {pos.size}</div>
                <div>Entrada: {pos.entry_price.toFixed(6)}</div>
                <div>Atual: {pos.current_price.toFixed(6)}</div>
                <div>Alavancagem: {pos.leverage}x</div>
                <div>Margem: ${pos.margin.toFixed(2)}</div>
                <div className={pnlClass}>
                  PnL: ${pos.unrealized_pnl.toFixed(4)}
                </div>
              </div>
            )
          })}
          <div style={{ marginTop: '12px', fontWeight: 700 }}>
            {portfolio.source === 'gate' ? 'PnL aberto do bot: ' : 'Net PnL: '}<span className={portfolio.net_pnl >= 0 ? 'positive' : 'negative'}>
              ${portfolio.net_pnl.toFixed(4)}
            </span>
          </div>
        </div>
      )}
    </div>
  )
}
