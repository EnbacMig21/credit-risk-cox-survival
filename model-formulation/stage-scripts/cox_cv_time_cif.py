#!/usr/bin/env python3
"""Three-fold training-only Cox competing-risk comparison (baseline, time, nonlinear+time)."""
from pathlib import Path
import json, warnings
import numpy as np,pandas as pd
from sklearn.model_selection import StratifiedKFold
from lifelines import CoxTimeVaryingFitter,KaplanMeierFitter
from lifelines.exceptions import ConvergenceWarning
OUT=Path('cox_cv_time_results');OUT.mkdir(exist_ok=True)
df=pd.read_csv('cox_analysis_2015.txt',sep='|').merge(pd.read_csv('cox_split_assignments.txt',sep='|'),on='loan_id',validate='one_to_one').query("split=='train'").sort_values('loan_id').reset_index(drop=True)
assert len(df)==39979 and df.event.sum()==1638
status=np.where(df.event==1,1,np.where(df.exit_reason.isin(['terminal_01','terminal_09']),2,0)); T=df.duration_months.to_numpy()
folds=StratifiedKFold(3,shuffle=True,random_state=20261114)
# Prespecified diagnostic candidates; quadratic terms informed by prior analyses on all train.
CASES=['linear','time','nonlinear_time']; H=[12,24,36,60,120]
def prepare(ix,med,cause,variant):
 d=df.iloc[ix]; x=pd.DataFrame({'fico':(d.classic_fico.to_numpy()-750)/50,'rate':d.orig_rate.to_numpy()-4,'upb':d.orig_upb.to_numpy()/100000,'cltv':d.cltv.fillna(med['cltv']).to_numpy()/10,'dti':d.dti.fillna(med['dti']).to_numpy()/10,'age':d.entry_age_months.to_numpy()/12,'missing':d.dti_missing.to_numpy()})
 # Fixed reference values; quadratic terms enter both main effect and time-varying models as specified.
 if variant=='nonlinear_time':
  for v in (['fico'] if cause==1 else ['fico','rate','upb','age']):x[v+'_sq']=x[v]**2
 return x

def design(x,cause,variant,t):
 x=x.copy()
 if variant!='linear':
  for v in (['fico','upb','age'] if cause==1 else ['rate','age']):x[v+'_after36']=x[v]*(t>36)
 return x

def fit(ix,med,cause,variant):
 x=prepare(ix,med,cause,variant);times=T[ix];ev=status[ix]==cause;parts=[]
 for l,r in [(0,36),(36,200)]:
  mask=times>l; q=design(x.iloc[np.flatnonzero(mask)],cause,variant,l+1).copy();q['start']=l;q['stop']=np.minimum(times[mask],r);q['event']=(ev[mask] & (times[mask]<=r)).astype(int);parts.append(q)
 with warnings.catch_warnings():
  warnings.simplefilter('error',ConvergenceWarning)
  model=CoxTimeVaryingFitter(penalizer=0).fit(pd.concat(parts,ignore_index=True),event_col='event',start_col='start',stop_col='stop')
 return model,x

def eta(model,x,cause,variant,t):
 return design(x,cause,variant,t)[model.params_.index].to_numpy()@model.params_.to_numpy() # consistent uncentered baseline

def baseline(model,x,ix,cause,variant,h=120):
 t=T[ix];s=status[ix];increments=[]
 for j in range(1,h+1):
  risk=t>=j; n=np.sum((t==j)&(s==cause))
  denom=np.exp(eta(model,x.iloc[np.flatnonzero(risk)],cause,variant,j)).sum()
  increments.append(n/denom if n and denom else 0.)
 return np.array(increments)

def pll(model,x,ix,cause,variant):
 t=T[ix];s=status[ix];ll=0;nev=0
 for j in np.unique(t[s==cause]):
  risk=t>=j; observed=(t[risk]==j)&(s[risk]==cause); n=observed.sum();nev+=n
  v=eta(model,x.iloc[np.flatnonzero(risk)],cause,variant,j); # stabilized log-sum-exp
  m=v.max();weights=np.exp(v-m);total=weights.sum(); d=weights[observed].sum()
  ll+=v[observed].sum()-sum(m+np.log(total-k*d/n) for k in range(n))
 return -ll/nev

def predict(models,xs,hs,variant):
 n=len(xs[0]);surv=np.ones(n);f1=np.zeros(n);f2=np.zeros(n);o=[]
 for j in range(1,121):
  a=hs[0][j-1]*np.exp(eta(models[0],xs[0],1,variant,j));b=hs[1][j-1]*np.exp(eta(models[1],xs[1],2,variant,j));total=a+b
  inc=surv*(-np.expm1(-total));f1+=inc*np.divide(a,total,out=np.zeros(n),where=total>0);f2+=inc*np.divide(b,total,out=np.zeros(n),where=total>0);surv*=np.exp(-total)
  np.testing.assert_allclose(surv+f1+f2,1,atol=1e-11);o.append(f1.copy())
 p=np.array(o).T;assert np.all(np.diff(p,axis=1)>=-1e-12) and np.all((p>=0)&(p<=1))
 return p

def weights(train,val):
 km=KaplanMeierFitter().fit(T[train],event_observed=status[train]==0);kt=km.survival_function_.index.to_numpy();kg=km.survival_function_.iloc[:,0].to_numpy()
 def g(t,left=False):
  k=np.searchsorted(kt,t,side='left' if left else 'right')-1;return np.where(k<0,1.,kg[np.maximum(k,0)])
 t=T[val];s=status[val]; gl=g(t,left=True);w=[];y=[];details=[]
 for j in range(1,121):
  known=(t<=j)&(s>0);alive=t>j;wj=np.zeros(len(t));gj=float(g(j))
  wj[known]=1/gl[known];wj[alive]=1/gj if gj>0 else 0
  w.append(wj);y.append(((t<=j)&(s==1)).astype(float))
  sw=wj.sum();ess=sw**2/(wj@wj) if wj@wj else 0
  details.append({'month':j,'G':gj,'n_at_risk':int((t>=j).sum()),'cases':int(((t<=j)&(s==1)).sum()),'ess':float(ess),'max_weight':float(wj.max()),'supported':bool(gj>=.05 and (t>=j).sum()>=100 and ((t<=j)&(s==1)).sum()>=10 and ess>=100)})
 return np.array(w).T,np.array(y).T,details

records=[];allpred=[]; diagnostics=[]
for fold,(tr,va) in enumerate(folds.split(df,status),1):
 med=df.iloc[tr][['dti','cltv']].median().to_dict(); W,Y,detail=weights(tr,va)
 diagnostics.extend([{'fold':fold,**x} for x in detail if x['month'] in H]);
 for variant in CASES:
  models=[];xtrain=[];xval=[];haz=[]; losses=[]
  for cause in [1,2]:
   model,x=fit(tr,med,cause,variant); xv=prepare(va,med,cause,variant);models.append(model);xtrain.append(x);xval.append(xv);haz.append(baseline(model,x,tr,cause,variant));losses.append(pll(model,xv,va,cause,variant))
  pred=predict(models,xval,haz,variant); bs=np.mean(W*(Y-pred)**2,axis=0)
  r={'fold':fold,'variant':variant,'n_validation':len(va),'events_90':int((status[va]==1).sum()),'loss_90':losses[0],'loss_competing':losses[1],'IBS_1_60':float(np.trapezoid(bs[:60],np.arange(1,61))/59)}
  for j in H:r[f'Brier_{j}']=bs[j-1] if detail[j-1]['supported'] else np.nan
  records.append(r)
  for i,loan in enumerate(va):allpred.append({'loan_id':df.loc[loan,'loan_id'],'fold':fold,'variant':variant,'duration':T[loan],'status':status[loan],**{f'pred_{j}':pred[i,j-1] for j in H}})
  print(json.dumps(r),flush=True)
  pd.DataFrame(records).to_csv(OUT/'fold_metrics.csv',index=False)
pd.DataFrame(diagnostics).to_csv(OUT/'support.csv',index=False)
pd.DataFrame(allpred).to_csv(OUT/'out_of_fold_predictions.csv',index=False)
cv=pd.DataFrame(records); summary=cv.groupby('variant').agg({k:'mean' for k in cv.columns if k not in ['fold','variant']}).reset_index();summary.to_csv(OUT/'summary.csv',index=False)
# Calibration at 60 months by pooled out-of-fold quintiles, exact discrete competing-risk AJ.
cal=[]
for variant,g in pd.DataFrame(allpred).groupby('variant'):
 g=g.copy();g['group']=pd.qcut(g.pred_60,5,labels=False,duplicates='drop')
 for gr,part in g.groupby('group'):
  surv=1.;f=0.
  for j in range(1,61):
   n=(part.duration>=j).sum();d1=((part.duration==j)&(part.status==1)).sum();da=((part.duration==j)&(part.status>0)).sum()
   if n:f+=surv*d1/n;surv*=1-da/n
  cal.append({'variant':variant,'group':int(gr)+1,'n':len(part),'predicted':part.pred_60.mean(),'observed_AJ':f,'cases':int(((part.duration<=60)&(part.status==1)).sum())})
pd.DataFrame(cal).to_csv(OUT/'calibration_60.csv',index=False)
print(summary.to_string(index=False),flush=True)
