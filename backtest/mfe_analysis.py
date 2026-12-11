"""MFE/MAE analysis over real recorded trades.

For each closed position, measures how far price moved IN OUR FAVOR
(Maximum Favorable Excursion) and AGAINST us (MAE) using the 1m candles
stored in SQLite — for up to N minutes AFTER entry, not just until exit.

Answers: "how big were the waves we were positioned in?"
Read-only: snapshots the DB and never touches the live bot.

Usage: venv\\Scripts\\python -m backtest.mfe_analysis [--horizon 120]
"""
import argparse
import os
import sqlite3
import sys


def snapshot_db(db_path: str) -> str:
    copy_path = f"{db_path}.mfe.{os.getpid()}"
    src = sqlite3.connect(db_path, timeout=60)
    dst = sqlite3.connect(copy_path)
    src.backup(dst)
    dst.close()
    src.close()
    return copy_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/trading.db")
    ap.add_argument("--horizon", type=float, default=120.0,
                    help="minutes after entry to measure excursion")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    copy = snapshot_db(args.db)
    conn = sqlite3.connect(copy)

    lo_ts, hi_ts = conn.execute(
        "SELECT MIN(timestamp), MAX(timestamp) FROM candles").fetchone()
    print(f"Candles no banco: {lo_ts} .. {hi_ts}")

    trades = conn.execute("""
        SELECT contract, direction, entry_price, opened_at, closed_at, net_pnl
        FROM positions WHERE status='closed' AND entry_price > 0
    """).fetchall()
    print(f"Trades analisadas: {len(trades)} | horizonte: {args.horizon:.0f} min\n")

    results = []
    for sym, direc, entry, t0, t1, pnl in trades:
        if not t0 or not entry:
            continue
        t_end = int(t0 + args.horizon * 60)
        rows = conn.execute("""
            SELECT timestamp, low, high FROM candles
            WHERE contract=? AND interval='1m' AND timestamp BETWEEN ? AND ?
            ORDER BY timestamp
        """, (sym, int(t0), t_end)).fetchall()
        if not rows:
            continue
        if direc == "LONG":
            mfe = (max(r[2] for r in rows) - entry) / entry * 100
            mae = (min(r[1] for r in rows) - entry) / entry * 100
            mfe_ts = rows[max(range(len(rows)), key=lambda i: rows[i][2])][0]
        else:
            mfe = (entry - min(r[1] for r in rows)) / entry * 100
            mae = (entry - max(r[2] for r in rows)) / entry * 100 * -1
            mfe_ts = rows[min(range(len(rows)), key=lambda i: rows[i][1])][0]
        dur_min = (mfe_ts - t0) / 60
        results.append({
            "sym": sym, "dir": direc, "entry": entry, "mfe": mfe, "mae": mae,
            "pnl": pnl, "min_to_peak": dur_min,
        })

    if not results:
        print("Sem dados suficientes.")
        return

    # ---- distribution ----
    mfes = sorted(r["mfe"] for r in results)
    n = len(mfes)
    def pct(p): return mfes[min(n - 1, int(n * p))]

    print("=" * 60)
    print("MFE — quanto o preco foi a nosso favor apos a entrada (%)")
    print("=" * 60)
    print(f"  mediana (50%):  {pct(.50):+.3f}%")
    print(f"  25% melhores:   {pct(.75):+.3f}%")
    print(f"  10% melhores:   {pct(.90):+.3f}%")
    print(f"  5% melhores:    {pct(.95):+.3f}%")
    print(f"  max:            {mfes[-1]:+.3f}%")
    print(f"  min:            {mfes[0]:+.3f}%")

    # how many trades reached each threshold
    print("\n% das trades que chegaram a cada nivel de lucro:")
    for th in [0.2, 0.4, 0.6, 1.0, 1.5, 2.0, 3.0, 5.0]:
        cnt = sum(1 for m in mfes if m >= th)
        print(f"  >= {th:.1f}%:  {cnt:3d}/{n}  ({cnt/n*100:.0f}%)")

    # MAE - excursion contra
    maes = sorted(r["mae"] for r in results)
    print(f"\nMAE — excursion contra nos (mediana): {maes[n//2]:+.3f}%")

    # ---- what the new trailing model would capture ----
    # model: no tp1 exit; if MFE >= tp3 (0.6%), trailing exits at peak - 0.2% (tp3-tp2 gap)
    print("\n" + "=" * 60)
    print("Simulacao do modelo novo (trailing apos tp3=+0.6%, trilha 0.2%)")
    print("=" * 60)
    total_fees = 0.30  # ~round trip on $300 notional
    sim_pnl = 0.0
    winners = losers = 0
    for r in results:
        # approx: if MFE < 0.6% assume stopped at -0.09% (1.5xATR ~0.09%) or hit max-loss
        if r["mfe"] >= 0.6:
            exit_pct = max(0.4, r["mfe"] - 0.2)   # trailing gives back ~0.2%
            net = exit_pct / 100 * 300 - total_fees
            winners += 1
        else:
            # didn't run; assume stopped at stop (-0.09%) unless trade itself showed worse
            net = -0.09 / 100 * 300 - total_fees
            losers += 1
        sim_pnl += net
        r["sim_pnl"] = net
    print(f"runners: {winners} | stopped: {losers}")
    print(f"net simulado: ${sim_pnl:+.2f}  vs net real registrado: ${sum(r['pnl'] for r in results):+.2f}")

    # top waves captured
    print("\nTop 10 ondas (MFE):")
    for r in sorted(results, key=lambda x: -x["mfe"])[:10]:
        print(f"  {r['sym']:14s} {r['dir']:5s} MFE={r['mfe']:+.2f}% em {r['min_to_peak']:.0f}min "
              f"| pnl real {r['pnl']:+.2f} | sim {r['sim_pnl']:+.2f}")

    conn.close()
    os.remove(copy)


if __name__ == "__main__":
    main()
