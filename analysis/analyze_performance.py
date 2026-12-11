"""Read-only audit of the local SQLite ledger; no exchange connections or output files."""
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

DB = 'file:data/trading.db?mode=ro'
LIVE_FROM_ID = 258  # First exchange order observed at live startup; recovery rows are flagged separately.


def stats(frame):
    n = len(frame)
    if not n:
        return {'n': 0}
    p = frame.net_pnl.astype(float)
    wins, losses = p[p > 0], p[p < 0]
    gp, gl = wins.sum(), -losses.sum()
    curve = p.iloc[np.argsort(frame.closed_at.to_numpy())].cumsum()
    dd = (curve.cummax().clip(lower=0) - curve).max()
    run_loss = run_win = loss_max = win_max = 0
    for value in p.iloc[np.argsort(frame.closed_at.to_numpy())]:
        run_loss = run_loss + 1 if value < 0 else 0
        run_win = run_win + 1 if value > 0 else 0
        loss_max, win_max = max(loss_max, run_loss), max(win_max, run_win)
    return dict(n=n, wins=len(wins), losses=len(losses), flat=n-len(wins)-len(losses), win_pct=round(100*len(wins)/n,2),
                gross_profit=round(gp,4), gross_loss=round(gl,4), net=round(p.sum(),4), pf=round(gp/gl,3) if gl else None,
                expectancy=round(p.mean(),5), avg_win=round(wins.mean(),5) if len(wins) else None,
                median_win=round(wins.median(),5) if len(wins) else None, avg_loss=round(losses.mean(),5) if len(losses) else None,
                median_loss=round(losses.median(),5) if len(losses) else None,
                payoff=round(wins.mean()/(-losses.mean()),3) if len(wins) and len(losses) else None,
                dd=round(dd,4), streak_loss=loss_max, streak_win=win_max, fees=round(frame.fees.sum(),4),
                gross=round(frame.gross_pnl.sum(),4), duration_mean=round(frame.duration_min.mean(),2),
                duration_median=round(frame.duration_min.median(),2), stop_pct=round(100*(frame.close_reason=='stop_loss').mean(),1),
                trailing_pct=round(100*(frame.close_reason=='trailing_stop').mean(),1),
                max_duration_pct=round(100*(frame.close_reason=='max_duration').mean(),1),
                portfolio_pct=round(100*frame.close_reason.fillna('').str.startswith('portfolio').mean(),1))


def main():
    source = sqlite3.connect(DB, uri=True, timeout=20)
    c = sqlite3.connect(':memory:')
    source.backup(c)
    source.close()
    c.execute('PRAGMA query_only=ON')
    p = pd.read_sql_query('SELECT * FROM positions ORDER BY id', c)
    s = pd.read_sql_query('SELECT * FROM signals ORDER BY timestamp', c)
    o = pd.read_sql_query('SELECT * FROM orders ORDER BY timestamp', c)
    f = pd.read_sql_query('SELECT * FROM fills ORDER BY timestamp', c)
    contracts = pd.read_sql_query('SELECT name,quanto_multiplier,order_size_min,order_size_step FROM contracts', c).set_index('name')
    p['duration_min'] = (p.closed_at-p.opened_at)/60
    closed = p[(p.status=='closed') & (p.excluded.fillna(0)==0)].copy()
    closed['phase'] = np.where(closed.id>=LIVE_FROM_ID,'live_ledger','paper_ledger')
    live = closed[closed.phase=='live_ledger'].copy()
    print('COUNTS',{'all_positions':len(p),'closed':len(closed),'live_closed':len(live),'paper_closed':len(closed)-len(live),'signals':len(s),'orders':len(o),'fills':len(f),'candles':c.execute('select count(*) from candles').fetchone()[0],'snapshots':c.execute('select count(*) from market_snapshots').fetchone()[0],'live_open':len(p[(p.id>=LIVE_FROM_ID)&(p.status=='open')]),'excluded_open':len(p[p.excluded==1])})
    for key, fr in [('ALL_MIXED',closed),('PAPER',closed[closed.phase=='paper_ledger']),('LIVE_LEDGER',live),('LIVE_DIRECT_ONLY',live[~live.id.isin([261,266])])]:
        print(key,stats(fr))
    print('PNL_PERCENTILES_LIVE',dict(zip(['p10','p25','p50','p75','p90'],np.round(np.percentile(live.net_pnl,[10,25,50,75,90]),4))))
    print('LIVE_TOP_BOTTOM',live.nlargest(8,'net_pnl')[['id','contract','net_pnl']].values.tolist(),live.nsmallest(8,'net_pnl')[['id','contract','net_pnl']].values.tolist())
    print('LIVE_REASONS',live.groupby('close_reason').agg(n=('id','size'),net=('net_pnl','sum'),fees=('fees','sum')).round(4).to_dict('index'))
    print('SIDES', {side:stats(g) for side,g in live.groupby('direction')})
    print('ASSETS', {sym:dict(stats(g),long=stats(g[g.direction=='LONG']),short=stats(g[g.direction=='SHORT'])) for sym,g in live.groupby('contract')})
    print('DURATION', {str(b):stats(g) for b,g in live.groupby(pd.cut(live.duration_min,[0,1,2,5,10,20,60,float('inf')],right=False), observed=True)})
    print('HOUR_UTC',{str(hr):stats(g) for hr,g in live.groupby(pd.to_datetime(live.opened_at,unit='s',utc=True).dt.hour)})
    print('FEES',{'fees_grossprofit_ratio':round(live.fees.sum()/live.loc[live.gross_pnl>0,'gross_pnl'].sum(),3),'fees_margin_ratio_mean':round((live.fees/live.margin).mean(),5),'fee_notional_ratio':round(live.fees.sum()/(live['size']*live.entry_price*live.contract.map(contracts.quanto_multiplier).fillna(1)).sum(),6),'total_notional':round((live['size']*live.entry_price*live.contract.map(contracts.quanto_multiplier).fillna(1)).sum(),2),'gross_before_cost':round(live.gross_pnl.sum(),4)})
    mult = live.contract.map(contracts.quanto_multiplier).fillna(1)
    calc_gross = np.where(live.direction=='LONG',live.exit_price-live.entry_price,live.entry_price-live.exit_price)*live['size']*mult
    calc_fee = (live.entry_price+live.exit_price)*live['size']*mult*.0005
    print('LEDGER_RECALC',{'max_gross_diff':float(np.max(np.abs(calc_gross-live.gross_pnl))),'max_net_diff_saved_components':float(np.max(np.abs(live.gross_pnl-live.fees-live.funding.fillna(0)-live.net_pnl))),'fee_model_total':round(calc_fee.sum(),4),'fee_saved_total':round(live.fees.sum(),4),'fee_model_gt_1cent_count':int((abs(calc_fee-live.fees)>.01).sum()),'zero_funding':int((live.funding.fillna(0)==0).sum()),'entry_gross_inverted':int(((live.direction=='LONG')&(live.exit_price<live.entry_price)&(live.gross_pnl>0)).sum()+((live.direction=='SHORT')&(live.exit_price>live.entry_price)&(live.gross_pnl>0)).sum())})
    # As-of match is deliberately not treated as proof of exchange provenance.
    j=pd.merge_asof(live.sort_values('opened_at'),s.sort_values('timestamp'),left_on='opened_at',right_on='timestamp',by=['contract','direction'],direction='backward',tolerance=5,suffixes=('','_signal'))
    j['matched']=j.score.notna()
    print('SIGNAL_MATCH',{'matched':int(j.matched.sum()),'unmatched':int((~j.matched).sum()),'signal_to_entry_abs_pct_median':round(((j.entry_price-j.entry_price_signal).abs()/j.entry_price_signal*100).median(),5)})
    j['bin']=pd.cut(j.score,[55,60,65,70,75,80,85,90,float('inf')],right=False,labels=['55-59','60-64','65-69','70-74','75-79','80-84','85-89','90+'])
    print('SCORE_BUCKETS',{str(b):stats(g) for b,g in j.groupby('bin',observed=True)})
    print('SCORE_THRESHOLDS',{str(t):stats(j[j.score>=t]) for t in [55,60,65,70,75,80]})
    print('SCORE_CORR',{'score_pnl_pearson':j[['score','net_pnl']].corr().iloc[0,1],'score_pnl_spearman':j[['score','net_pnl']].corr(method='spearman').iloc[0,1]})
    print('SIGNAL_MATCH_GLOBAL',{'signals_no_order':len(s)-len(o),'orders_no_signal':int((~o.signal_id.isin(s.id)).sum()),'fills_no_order_by_external_id':int((~f.order_id.astype(str).isin(o.external_id.astype(str))).sum()),'positions_no_near_fill':int(sum(not ((f.contract==r.contract)&(abs(f.timestamp-r.opened_at)<5)).any() for r in p.itertuples()))})
    print('ENTRY_FILL_MISMATCH',int(sum( abs(r.entry_price-f.loc[((f.contract==r.contract)&(abs(f.timestamp-r.opened_at)<5)),'price'].iloc[0])>1e-8 for r in p.itertuples() if ((f.contract==r.contract)&(abs(f.timestamp-r.opened_at)<5)).any())))
    print('CLOSE_FILL_ROWS',len(f[f.side.isin(['CLOSE','close'])]))
    print('MARGIN',{'above_10.5_count':int((live.margin>10.5).sum()),'max_margin':round(live.margin.max(),4),'below_9_count':int((live.margin<9).sum()),'max_expected_risk':float(j.expected_risk.max()),'signaled_oversize_margin':int((j.margin_signal>10.5).sum())})
    print('REENTRY_SAME_AFTER_STOP')
    p2=live.sort_values('opened_at')
    pairs=[]
    for r in p2.itertuples():
        prev=p2[(p2.contract==r.contract)&(p2.close_reason=='stop_loss')&(p2.closed_at<=r.opened_at)]
        if len(prev):
            last=prev.iloc[-1];gap=r.opened_at-last.closed_at
            pairs.append((gap,r.net_pnl,r.contract,last.id,r.id))
    for lo,hi in [(0,30),(30,60),(60,120),(120,300),(300,600),(600,1800)]:
        vals=[v for gap,v,*_ in pairs if lo<=gap<hi]
        print(f' {lo}-{hi}',len(vals),round(sum(vals),4),round(np.mean(vals),5) if vals else None,round(sum(v>0 for v in vals)/len(vals),3) if vals else None)
    print('STOP_TIMES',{str(b):len(g) for b,g in live[live.close_reason=='stop_loss'].groupby(pd.cut(live[live.close_reason=='stop_loss'].duration_min,[0,1,2,5,10,30,float('inf')],right=False),observed=True)})
    # Candle excursion is bounded to full minute candles inside the lifetime; cannot infer the intra-minute path/order.
    candle=pd.read_sql_query("SELECT contract,timestamp,low,high FROM candles WHERE interval='1m' ORDER BY contract,timestamp",c)
    bysym={k:v.set_index('timestamp') for k,v in candle.groupby('contract')}
    records=[]
    for r in j.itertuples():
        df=bysym.get(r.contract)
        if df is None:continue
        rows=df[(df.index>=int(r.opened_at//60*60))&(df.index<=int(r.closed_at//60*60))]
        if len(rows)==0:continue
        mfe=max(0,(rows.high.max()-r.entry_price if r.direction=='LONG' else r.entry_price-rows.low.min())/r.entry_price)
        mae=max(0,(r.entry_price-rows.low.min() if r.direction=='LONG' else rows.high.max()-r.entry_price)/r.entry_price)
        stopdist=abs(r.stop_price-r.entry_price)/r.entry_price
        gross_per_pct=r.entry_price*r.size*float(contracts.loc[r.contract,'quanto_multiplier']) if r.contract in contracts.index else 0
        records.append(dict(id=r.id,contract=r.contract,score=r.score,net=r.net_pnl,reason=r.close_reason,mfe=mfe,mae=mae,stopdist=stopdist,
                            tp1=r.tp1,tp2=r.tp2,tp3=r.tp3,entry=r.entry_price,direction=r.direction,
                            mfe_usd=mfe*gross_per_pct,seconds=r.closed_at-r.opened_at,coverage=len(rows),
                            expected_candles=max(1,int(r.closed_at//60-r.opened_at//60+1)),metadata=r.metadata if isinstance(r.metadata,str) else None))
    e=pd.DataFrame(records)
    e['mfe_r']=e.mfe/e.stopdist.replace(0,np.nan)
    e['mae_r']=e.mae/e.stopdist.replace(0,np.nan)
    e['tp1_hit']=np.where(e.direction=='LONG',e.mfe>=(e.tp1-e.entry)/e.entry,e.mfe>=(e.entry-e.tp1)/e.entry)
    e['tp2_hit']=np.where(e.direction=='LONG',e.mfe>=(e.tp2-e.entry)/e.entry,e.mfe>=(e.entry-e.tp2)/e.entry)
    e['tp3_hit']=np.where(e.direction=='LONG',e.mfe>=(e.tp3-e.entry)/e.entry,e.mfe>=(e.entry-e.tp3)/e.entry)
    print('EXCURSION',{'n':len(e),'missing':len(live)-len(e),'median_coverage':round((e.coverage/e.expected_candles).median(),3), 'mfe_median_pct':round(e.mfe.median()*100,3),'mae_median_pct':round(e.mae.median()*100,3),'stopdist_pct_median':round(e.stopdist.median()*100,3),'winners_mae_median_r':round(e[e.net>0].mae_r.median(),3),'losers_mfe_median_r':round(e[e.net<0].mfe_r.median(),3),'score_mfe_spearman':e[['score','mfe']].corr(method='spearman').iloc[0,1],'score_mae_spearman':e[['score','mae']].corr(method='spearman').iloc[0,1]})
    print('TP_HITS',{k:dict(count=int(e[k].sum()),negative_after=int((e[k]&(e.net<0)).sum()),net=round(e.loc[e[k],'net'].sum(),4)) for k in ['tp1_hit','tp2_hit','tp3_hit']})
    print('LOSS_AFTER_MFE_R',{str(x):int(((e.net<0)&(e.mfe_r>=x)).sum()) for x in [.5,1,1.5,2]})
    tr=e[e.reason=='trailing_stop']
    print('TRAILING_EXCURSION',{'n':len(tr),'mfe_usd_sum':round(tr.mfe_usd.sum(),4),'gross_realized_sum':round(live[live.id.isin(tr.id)].gross_pnl.sum(),4),'ratio_of_sums':round(live[live.id.isin(tr.id)].gross_pnl.sum()/tr.mfe_usd.sum(),3) if tr.mfe_usd.sum() else None})
    print('EXCURSION_SCORE_BINS',{str(b):{'n':len(g),'mfe_pct':round(g.mfe.mean()*100,3),'mae_pct':round(g.mae.mean()*100,3)} for b,g in e.groupby(pd.cut(e.score,[55,60,65,70,75,80,85,90,100],right=False),observed=True)})
    print('STOP_RATIO_ATR',round(float(np.nanmedian([r.stopdist/(json.loads(r.metadata).get('indicators',{}).get('atr_pct',np.nan)/100) if isinstance(r.metadata,str) and json.loads(r.metadata).get('indicators',{}).get('atr_pct',0)>0 else np.nan for r in e.itertuples()])),3))
    print('CANDLE_QUALITY',{'duplicate_keys':c.execute("SELECT count(*) FROM (SELECT contract,interval,timestamp FROM candles GROUP BY 1,2,3 HAVING count(*)>1)").fetchone()[0], 'invalid_ohlc':c.execute('SELECT count(*) FROM candles WHERE low>high OR open<low OR open>high OR close<low OR close>high OR volume<0').fetchone()[0]})
    # Per-symbol gaps reflect persisted availability, not necessarily WS gaps: only 3 candles every 60s when flat.
    gaps=[]
    for sym,g in candle.groupby('contract'):
        d=np.diff(g.timestamp.to_numpy());gaps.extend(d[d>60].tolist())
    print('CANDLE_GAPS',{'gaps_gt_1m':len(gaps),'max_gap_minutes':round(max(gaps)/60,1) if gaps else None})
    print('REGIME_SIGNAL',s[s.timestamp>=live.opened_at.min()].btc_regime.value_counts().to_dict())
    print('EXPOSURE_SAME_DIRECTION',sum(1 for i,a in enumerate(live.itertuples()) for b in list(live.itertuples())[i+1:] if a.opened_at<b.closed_at and b.opened_at<a.closed_at and a.direction==b.direction))
    c.close()

if __name__=='__main__':main()
