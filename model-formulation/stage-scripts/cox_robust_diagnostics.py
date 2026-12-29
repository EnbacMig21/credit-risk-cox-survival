#!/usr/bin/env python3
"""Exploratory LR checks beyond candidate's existing piecewise time effects."""
from scipy.stats import chi2, false_discovery_control
exec(compile(open('cox_robust_cv.py').read().split('rows=[];outof=[];knots=[];fit_summary=[]')[0],'cox_robust_cv.py','exec'))
tr=np.arange(len(df));med=df[['dti','cltv']].median().to_dict();K=np.quantile((df.classic_fico.to_numpy()-750)/50,[.1,.5,.9]);result=[]
# Only tests specified components; an LR interaction test, not a Schoenfeld test.
for cause,terms in [(1,['fico_curve','cltv','dti','missing']),(2,['fico_curve','rate_sq','age_sq'])]:
 base,x=fit2(tr,med,cause);times=T[tr];ev=status[tr]==cause
 for term in terms:
  try:
   parts=[]
   for l,r in [(0,36),(36,72),(72,200)]:
    i=np.flatnonzero(times>l);q=design(x.iloc[i],cause,'robust',l+1).copy();q[term+'_extra72']=q[term]*(l>=72);q['start']=l;q['stop']=np.minimum(times[i],r);q['event']=(ev[i]&(times[i]<=r)).astype(int);parts.append(q)
   with warnings.catch_warnings():
    warnings.simplefilter('error',ConvergenceWarning)
    m=CoxTimeVaryingFitter().fit(pd.concat(parts,ignore_index=True),event_col='event',start_col='start',stop_col='stop')
   lr=2*(m.log_likelihood_-base.log_likelihood_);result.append({'cause':cause,'component':term,'LR':lr,'df':1,'p':chi2.sf(max(0,lr),1),'status':'ok'})
  except Exception as e:result.append({'cause':cause,'component':term,'LR':np.nan,'df':1,'p':np.nan,'status':str(e)[:200]})
  print(cause,term,result[-1]['status'],flush=True)
r=pd.DataFrame(result);r['p_BH']=np.nan
for c in [1,2]:
 idx=(r.cause==c)&r.p.notna();r.loc[idx,'p_BH']=false_discovery_control(r.loc[idx,'p'].to_numpy())
r.to_csv(OUT/'time_diagnostics.csv',index=False);print(r.to_string(index=False))
