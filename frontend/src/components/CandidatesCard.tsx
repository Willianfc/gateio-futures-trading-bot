import { TopScore } from '../types.ts'

interface Props {
  topScores: TopScore[]
  minEntryScore: number
}

export function CandidatesCard({ topScores, minEntryScore }: Props) {
  const best = topScores[0]
  const wouldEnter = best && best.score >= minEntryScore

  return (
    <div className="card">
      <h2>Top Candidatos</h2>
      {topScores.length === 0 ? (
        <p>Aguardando primeiro scan...</p>
      ) : (
        <>
          <div className={`candidate-banner ${wouldEnter ? 'positive' : ''}`}>
            {wouldEnter ? (
              <>Entrada: <strong>{best.symbol}</strong> {best.direction}</>
            ) : (
              <>Nenhuma entrada — scores abaixo de {minEntryScore}</>
            )}
          </div>
          <div className="candidate-list">
            {topScores.map((t, i) => (
              <div key={t.symbol + t.direction} className="candidate-row">
                <span className="candidate-rank">#{i + 1}</span>
                <span className="candidate-symbol">{t.symbol}</span>
                <span className={t.direction === 'LONG' ? 'positive' : 'negative'}>
                  {t.direction}
                </span>
                <span className="candidate-score">{t.score.toFixed(0)}</span>
                <span className="candidate-bar">
                  <span
                    className={`candidate-bar-fill ${t.score >= minEntryScore ? 'ok' : ''}`}
                    style={{ width: `${Math.min(100, (t.score / minEntryScore) * 100)}%` }}
                  />
                </span>
              </div>
            ))}
          </div>
          <p className="candidate-threshold">Entrada em score ≥ {minEntryScore}</p>
        </>
      )}
    </div>
  )
}
