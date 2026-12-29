#!/usr/bin/env python3
"""Exploratory time-interaction LR diagnostics and predictive sensitivities."""
from pathlib import Path
import json,warnings,os
import pandas as pd,numpy as np
from scipy.stats import chi2,false_discovery_control
from lifelines import CoxTimeVaryingFitter
from lifelines.exceptions import ConvergenceWarning
exec(compile(Path('cox_cv_time_cif.py').read_text().split('records=[];allpred=[]; diagnostics=[]')[0],'cox_cv_time_cif.py','exec'))
OUT=Path('cox_remaining_results');OUT.mkdir(exist_ok=True)
df=pd.read_csv('cox_analysis_2015.txt',sep='|').merge(pd.read_csv('cox_split_assignments.txt',sep='|'),on='loan_id',validate='one_to_one').sort_values('loan_id').reset_index(drop=True)
T=df.duration_months.to_numpy().copy();status=np.where(df.event==1,1,np.where(df.exit_reason.isin(['terminal_01','terminal_09']),2,0));tr=np.flatnonzero(df.split=='train');te=np.flatnonzero(df.split=='test');med=df.iloc[tr][['dti','cltv']].median().to_dict()
# Extra time interactions test residual non-constancy of components held constant.
# LR tests on training, targeted and conditional, not Schoenfeld; four time intervals.
results=[]
for cause,groups in ([] if os.environ.get('COX_SENS_ONLY') else [(1,{'rate':['rate'],'cltv':['cltv'],'dti':['dti'],'missing':['missing'],'fico_quadratic':['fico_sq']}),(2,{'cltv':['cltv'],'dti':['dti'],'missing':['missing'],'fico_both':['fico','fico_sq'],'rate_quadratic':['rate_sq'],'upb_both':['upb','upb_sq'],'age_quadratic':['age_sq']})]):
 x=prepare(tr,med,cause,'nonlinear_time');ts=T[tr];ev=status[tr]==cause
 def build(extra=None):
  parts=[]
  for l,r in [(0,18),(18,36),(36,72),(72,200)]:
   ind=np.flatnonzero(ts>l);q=design(x.iloc[ind],cause,'nonlinear_time',l+1).copy()
   if extra:
    for col in extra:
     for cut in [18,36,72]:q[f'{col}_after{cut}_extra']=q[col]*(l>=cut)
   q['start']=l;q['stop']=np.minimum(ts[ind],r);q['event']=(ev[ind]&(ts[ind]<=r)).astype(int);parts.append(q)
  return pd.concat(parts,ignore_index=True)
 def run(z):
  with warnings.catch_warnings():
   warnings.simplefilter('error',ConvergenceWarning)
   return CoxTimeVaryingFitter().fit(z,event_col='event',start_col='start',stop_col='stop')
 base=run(build())
 for name,cols in groups.items():
  try:
   fitx=run(build(cols));lr=2*(fitx.log_likelihood_-base.log_likelihood_);dfdiff=len(fitx.params_)-len(base.params_)
   results.append({'cause':cause,'component':name,'LR':lr,'df':dfdiff,'p':chi2.sf(max(0,lr),dfdiff),'status':'ok'})
  except Exception as e:
   results.append({'cause':cause,'component':name,'LR':np.nan,'df':np.nan,'p':np.nan,'status':str(e)[:200]})
  print('PH exploration',cause,name,results[-1]['status'],flush=True)
if results:
 res=pd.DataFrame(results);res['p_BH']=np.nan
 for cause in [1,2]:
  i=(res.cause==cause)&res.p.notna();res.loc[i,'p_BH']=false_discovery_control(res.loc[i,'p'].to_numpy())
 res.to_csv(OUT/'time_interaction_diagnostics.csv',index=False)
else:res=pd.read_csv(OUT/'time_interaction_diagnostics.csv')
# Predictive sensitivity: train and test each follow the named population/definition.
_orig_prepare=prepare;_orig_design=design;drop_age=False
# Names looked up dynamically by fit, eta, baseline, predict.
def prepare(ix,med,cause,variant):
 x=_orig_prepare(ix,med,cause,variant)
 if drop_age:x=x.drop(columns=[z for z in ['age','age_sq'] if z in x])
 return x
def design(x,cause,variant,t):
 if not drop_age:return _orig_design(x,cause,variant,t)
 x=x.copy()
 if variant!='linear':
  for v in (['fico','upb'] if cause==1 else ['rate']):x[v+'_after36']=x[v]*(t>36)
 return x
base_T=T.copy();base_status=status.copy();scenarios=['base','reverse_same','exclude_same','exclude_late','effective_date']; rows=[]; cal=[]
for scenario in scenarios:
 T=base_T.copy();status=base_status.copy();drop_age=(scenario=='exclude_late');tr0=tr.copy();te0=te.copy()
 if scenario=='reverse_same':
  idx=np.flatnonzero(df.same_month_event_terminal.to_numpy()==1)
  codes=pd.to_numeric(df.iloc[idx].terminal_code,errors='coerce').to_numpy()
  status[idx]=np.where(np.isin(codes,[1,9]),2,0)
  assert len(idx)==30 and np.all(base_status[idx]==1)
 if scenario=='exclude_same':tr0=tr0[df.iloc[tr0].same_month_event_terminal.to_numpy()==0];te0=te0[df.iloc[te0].same_month_event_terminal.to_numpy()==0]
 if drop_age:tr0=tr0[df.iloc[tr0].entry_age_months.to_numpy()==0];te0=te0[df.iloc[te0].entry_age_months.to_numpy()==0]
 changed_train=changed_test=0
 if scenario=='effective_date':
  mask=(df.event.to_numpy()==0)&df.terminal_effective_ym.notna().to_numpy();idx=np.flatnonzero(mask)
  ym=df.iloc[idx].terminal_effective_ym.astype('int64').to_numpy();first=df.iloc[idx].first_period.to_numpy().astype('int64')
  end=np.minimum((ym//100)*12+ym%100-1,2026*12+3-1);begin=(first//100)*12+first%100-1
  T[idx]=end-begin
  if (T<=0).any():raise ValueError('nonpositive sensitivity duration')
  changed_train=int((T[tr0]!=base_T[tr0]).sum());changed_test=int((T[te0]!=base_T[te0]).sum())
 med0=df.iloc[tr0][['dti','cltv']].median().to_dict();W,Y,support=weights(tr0,te0);models=[];predx=[];haz=[]
 for cause in [1,2]:
  model,xx=fit(tr0,med0,cause,'nonlinear_time');models.append(model);predx.append(prepare(te0,med0,cause,'nonlinear_time'));haz.append(baseline(model,xx,tr0,cause,'nonlinear_time'))
 pred=predict(models,predx,haz,'nonlinear_time');time=T[te0];st=status[te0]
 for h in [12,24,36,60,120]:
  info=support[h-1];ok=info['supported'];p=pred[:,h-1];loss=np.mean(W[:,h-1]*(Y[:,h-1]-p)**2) if ok else np.nan
  rows.append({'scenario':scenario,'horizon':h,'train_n':len(tr0),'test_n':len(te0),'events':int(((time<=h)&(st==1)).sum()),'brier':loss,'mean_predicted':p.mean(),'G':info['G'],'at_risk':info['n_at_risk'],'max_weight':info['max_weight'],'supported':ok,'changed_train_times':changed_train,'changed_test_times':changed_test})
  group=pd.qcut(p,5,labels=False,duplicates='drop')
  for g in np.unique(group):
   mask=group==g;t=time[mask];s=st[mask];surv=1.;f=0.
   for j in range(1,h+1):
    n=(t>=j).sum();d1=((t==j)&(s==1)).sum();da=((t==j)&(s>0)).sum()
    if n:f+=surv*d1/n;surv*=1-da/n
   cal.append({'scenario':scenario,'horizon':h,'group':int(g)+1,'n':mask.sum(),'events':((t<=h)&(s==1)).sum(),'predicted':p[mask].mean(),'observed_AJ':f})
 print('Sensitivity',scenario,flush=True)
 pd.DataFrame(rows).to_csv(OUT/'sensitivity_brier.csv',index=False);pd.DataFrame(cal).to_csv(OUT/'sensitivity_calibration.csv',index=False)
print(res.to_string(index=False));print(pd.DataFrame(rows).to_string(index=False))
