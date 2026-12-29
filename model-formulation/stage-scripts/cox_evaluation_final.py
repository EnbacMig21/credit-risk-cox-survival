#!/usr/bin/env python3
"""Locked-model evaluation: two fixed candidates; test set was previously inspected."""
from pathlib import Path
import json
import numpy as np,pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
exec(compile(Path('cox_cv_time_cif.py').read_text().split('records=[];allpred=[]; diagnostics=[]')[0],'cox_cv_time_cif.py','exec'))
OUT=Path('cox_final_evaluation');OUT.mkdir(exist_ok=True)
df=pd.read_csv('cox_analysis_2015.txt',sep='|').merge(pd.read_csv('cox_split_assignments.txt',sep='|'),on='loan_id',validate='one_to_one').sort_values('loan_id').reset_index(drop=True)
tr=np.flatnonzero(df.split=='train');te=np.flatnonzero(df.split=='test');T=df.duration_months.to_numpy();status=np.where(df.event==1,1,np.where(df.exit_reason.isin(['terminal_01','terminal_09']),2,0))
assert len(tr)==39979 and len(te)==9995 and np.sum(status[te]==1)==410
med=df.iloc[tr][['dti','cltv']].median().to_dict();W,Y,details=weights(tr,te)
# Fixed train censoring distribution and fixed fitted models; resampling loan IDs in test.
rng=np.random.default_rng(20261114); reps=200
resamples=np.array([np.bincount(rng.integers(0,len(te),size=len(te)),minlength=len(te)) for _ in range(reps)],dtype=float)
t=T[te];s=status[te];event_ids=np.flatnonzero(s==1);eval_t=t[event_ids];events_detail=[];pred_store={};c_store={}
for v in ['linear','nonlinear_time']:
 models=[];xt=[];xv=[];haz=[]
 for cause in [1,2]:
  m,x=fit(tr,med,cause,v);models.append(m);xt.append(x);xval=prepare(te,med,cause,v);xv.append(xval);haz.append(baseline(m,x,tr,cause,v))
 pred=predict(models,xv,haz,v)
 pred_store[v]=pred
 # Time-dependent coefficients enter ranking at each case's event time. Other outcomes are censored for concordance.
 score1=eta(models[0],xv[0],1,v,1);score2=eta(models[0],xv[0],1,v,37)
 eligible=(t[None,:]>eval_t[:,None]);scores=np.where((eval_t>36)[:,None],score2[None,:],score1[None,:]);case=np.where(eval_t>36,score2[event_ids],score1[event_ids]);diff=case[:,None]-scores
 concord=((diff>1e-12)+.5*(np.abs(diff)<=1e-12))*eligible
 denom=eligible.sum();cind=float(concord.sum()/denom)
 num_boot=resamples[:,event_ids]*(resamples@concord.T);den_boot=resamples[:,event_ids]*(resamples@eligible.T)
 cboot=num_boot.sum(axis=1)/den_boot.sum(axis=1)
 c_store[v]=(cind,cboot)
 row={'model':v,'metric':'C_index_dynamic','month':None,'estimate':cind,'lower95':float(np.quantile(cboot,.025)),'upper95':float(np.quantile(cboot,.975)),'n_valid':int(np.isfinite(cboot).sum()),'comparable_pairs':int(denom)};events_detail.append(row)
 for h in H:
  di=details[h-1]; supported=di['supported'];point=np.nan;lo=np.nan;hi=np.nan;valid=0
  if supported:
   loss=W[:,h-1]*(Y[:,h-1]-pred[:,h-1])**2;point=float(loss.mean());boot=resamples@loss/len(te);lo,hi=np.quantile(boot,[.025,.975]);valid=len(boot)
  events_detail.append({'model':v,'metric':'Brier_IPCW','month':h,'estimate':point,'lower95':lo,'upper95':hi,'n_valid':valid,'comparable_pairs':None,**di})
 # Calibration grouped by model's fixed predicted quintile; AJ naturally includes competing events.
 groups=pd.qcut(pred[:,59],5,labels=False,duplicates='drop'); cal=[]
 for k in np.unique(groups):
  mask=groups==k; tt=t[mask];ss=s[mask];pp=pred[mask,59]
  def aj(weight):
   surv=1.;f=0.
   for time in range(1,61):
    n=weight[tt>=time].sum();d1=weight[(tt==time)&(ss==1)].sum();dall=weight[(tt==time)&(ss>0)].sum()
    if n:f+=surv*d1/n;surv*=1-dall/n
   return f
  obs=aj(np.ones(mask.sum())); bobs=[];bdiff=[]
  for w in resamples[:,mask]:
   if w.sum():
    ob=aj(w);bobs.append(ob);bdiff.append(np.average(pp,weights=w)-ob)
  cal.append({'model':v,'group':int(k)+1,'n':int(mask.sum()),'cases':int(((tt<=60)&(ss==1)).sum()),'predicted':float(pp.mean()),'observed_AJ':obs,'observed_lower95':float(np.quantile(bobs,.025)),'observed_upper95':float(np.quantile(bobs,.975)),'gap_lower95':float(np.quantile(bdiff,.025)),'gap_upper95':float(np.quantile(bdiff,.975))})
 pd.DataFrame(cal).to_csv(OUT/f'calibration_60_{v}.csv',index=False)
 fig,ax=plt.subplots(figsize=(5,5));cc=pd.DataFrame(cal);ax.errorbar(cc.predicted,cc.observed_AJ,yerr=[cc.observed_AJ-cc.observed_lower95,cc.observed_upper95-cc.observed_AJ],fmt='o-',capsize=3);lim=max(cc.predicted.max(),cc.observed_upper95.max())*1.1;ax.plot([0,lim],[0,lim],'--',color='gray');ax.set(xlabel='Mean predicted CIF',ylabel='Observed Aalen–Johansen CIF',title=f'60 months test: {v}',xlim=(0,lim),ylim=(0,lim));fig.tight_layout();fig.savefig(OUT/f'calibration_60_{v}.png',dpi=150);plt.close(fig)
 models[0].summary.to_csv(OUT/f'coefficients_90_{v}.csv');models[1].summary.to_csv(OUT/f'coefficients_competing_{v}.csv')
 print(v,'Cindex',cind,'boot',np.quantile(cboot,[.025,.975]),flush=True)
pd.DataFrame(events_detail).to_csv(OUT/'test_metrics.csv',index=False)
pd.DataFrame([d for d in details if d['month'] in H]).to_csv(OUT/'support.csv',index=False)
paired=[]
diff=c_store['nonlinear_time'][1]-c_store['linear'][1]
paired.append({'metric':'C_index_dynamic','month':None,'difference':c_store['nonlinear_time'][0]-c_store['linear'][0],'lower95':float(np.quantile(diff,.025)),'upper95':float(np.quantile(diff,.975))})
for h in H:
 if not details[h-1]['supported']:continue
 loss1=W[:,h-1]*(Y[:,h-1]-pred_store['nonlinear_time'][:,h-1])**2
 loss0=W[:,h-1]*(Y[:,h-1]-pred_store['linear'][:,h-1])**2
 diff=loss1-loss0; boot=resamples@diff/len(te)
 paired.append({'metric':'Brier_IPCW','month':h,'difference':float(diff.mean()),'lower95':float(np.quantile(boot,.025)),'upper95':float(np.quantile(boot,.975))})
pd.DataFrame(paired).to_csv(OUT/'paired_bootstrap_differences.csv',index=False)
sv=1.;cif=0.;null=[]
for h in range(1,121):
 n=(T[tr]>=h).sum(); d1=((T[tr]==h)&(status[tr]==1)).sum();da=((T[tr]==h)&(status[tr]>0)).sum()
 if n:cif+=sv*d1/n;sv*=1-da/n
 if h in H and details[h-1]['supported']:
  null.append({'month':h,'predicted_AJ_train':cif,'Brier_IPCW_null':float(np.mean(W[:,h-1]*(Y[:,h-1]-cif)**2))})
pd.DataFrame(null).to_csv(OUT/'null_brier.csv',index=False)
(OUT/'protocol.json').write_text(json.dumps({'n_train':len(tr),'n_test':len(te),'test_events':int((s==1).sum()),'seed':20261114,'bootstrap_replicates':reps,'bootstrap':'test loans resampled; fitted models, preprocessing and training censoring KM fixed; calibration groups fixed','model_selection':'no selection on test; both prespecified candidates reported','test_previously_inspected':True,'C_index':'dynamic hazard at event time, excludes equal exit times, competing events censored, time origin first observation','time_varying_cut':'36 months technical only','ipcw':'marginal KM; assumed appropriate censoring','lifelines':__import__('lifelines').__version__},indent=2))
print(pd.DataFrame(events_detail).to_string(index=False))
