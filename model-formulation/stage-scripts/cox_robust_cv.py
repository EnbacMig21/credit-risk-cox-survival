#!/usr/bin/env python3
"""Exploratory, train-only cross-validation of a natural spline/time-varying Cox alternative."""
from pathlib import Path
import json,warnings
from scipy.interpolate import CubicSpline
exec(compile(Path('cox_cv_time_cif.py').read_text().split('records=[];allpred=[]; diagnostics=[]')[0],'cox_cv_time_cif.py','exec'))
OUT=Path('cox_robust_results');OUT.mkdir(exist_ok=True)
original_prepare=prepare; original_design=design; K=None

def basis(x,k):
 a,b,c=k
 return (np.maximum(x-a,0)**3-np.maximum(x-b,0)**3*(c-a)/(c-b)+np.maximum(x-c,0)**3*(b-a)/(c-b))/(c-a)**2
# Independent numerical verification of the restricted spline space and linear tails.
toy=np.array([-2.,-.3,1.]); grid=np.linspace(toy[0],toy[-1],151);M=np.column_stack([np.ones(len(grid)),grid,basis(grid,toy)])
ref=CubicSpline(toy,np.eye(3),bc_type='natural')(grid)
np.testing.assert_allclose(M@np.linalg.lstsq(M,ref,rcond=None)[0],ref,atol=1e-11)
for vals in [toy[0]-np.array([30,20,10])*.1,toy[-1]+np.array([10,20,30])*.1]:np.testing.assert_allclose(np.diff(basis(vals,toy),2),0,atol=1e-11)
def prepare(ix,med,cause,variant):
 if variant!='robust':return original_prepare(ix,med,cause,variant)
 x=original_prepare(ix,med,cause,'linear');x['fico_curve']=basis(x.fico.to_numpy(),K)
 if cause==2:
  x['upb']=np.log1p(x.upb);x['rate_sq']=x.rate**2;x['age_sq']=x.age**2
 return x
def design(x,cause,variant,t):
 if variant!='robust':return original_design(x,cause,variant,t)
 x=x.copy()
 if cause==1:
  for v in ['fico','fico_curve','upb','age']:x[v+'_after36']=x[v]*(t>36)
 else:
  for v in ['rate','age']:x[v+'_after36']=x[v]*(t>36)
  for v in ['fico','upb','cltv','dti','missing','rate','age']:x[v+'_after72']=x[v]*(t>72)
 return x
# Original fit split only at 36, so this candidate must split at BOTH 36 and 72.
def fit2(ix,med,cause):
 x=prepare(ix,med,cause,'robust');t=T[ix];e=status[ix]==cause;parts=[]
 for a,b in [(0,36),(36,72),(72,200)]:
  idx=np.flatnonzero(t>a);q=design(x.iloc[idx],cause,'robust',a+1);q['start']=a;q['stop']=np.minimum(t[idx],b);q['event']=(e[idx]&(t[idx]<=b)).astype(int);parts.append(q)
 with warnings.catch_warnings():
  warnings.simplefilter('error',ConvergenceWarning)
  m=CoxTimeVaryingFitter(penalizer=0).fit(pd.concat(parts,ignore_index=True),event_col='event',start_col='start',stop_col='stop')
 return m,x
rows=[];outof=[];knots=[];fit_summary=[]
prior=pd.read_csv('cox_cv_time_results/fold_metrics.csv').query("variant=='nonlinear_time'").sort_values('fold').reset_index(drop=True)
for f,(tr,va) in enumerate(folds.split(df,status),1):
 med=df.iloc[tr][['dti','cltv']].median().to_dict();K=np.quantile((df.iloc[tr].classic_fico.to_numpy()-750)/50,[.1,.5,.9]);knots.append({'fold':f,'knots_fico':(K*50+750).tolist(),'medians':med})
 W,Y,detail=weights(tr,va);models=[];xv=[];haz=[];loss=[]
 for cause in [1,2]:
  m,x=fit2(tr,med,cause);xtest=prepare(va,med,cause,'robust');models.append(m);xv.append(xtest);haz.append(baseline(m,x,tr,cause,'robust'));loss.append(pll(m,xtest,va,cause,'robust'))
  fit_summary.append({'fold':f,'cause':cause,'n_terms':len(m.params_),'train_LL':m.log_likelihood_,'params':m.params_.to_dict()})
 pred=predict(models,xv,haz,'robust');b=np.mean(W*(Y-pred)**2,axis=0)
 r={'fold':f,'n_validation':len(va),'cases_90':int((status[va]==1).sum()),'loss_90':loss[0],'loss_competing':loss[1],'IBS_1_60':np.trapezoid(b[:60],np.arange(1,61))/59}
 for h in H:r[f'Brier_{h}']=b[h-1] if detail[h-1]['supported'] else np.nan
 rows.append(r);print(json.dumps(r),flush=True)
 for i in range(len(va)):outof.append({'loan_id':df.iloc[va[i]].loan_id,'fold':f,'duration':T[va[i]],'status':status[va[i]],'pred_60':pred[i,59]})
 pd.DataFrame(rows).to_csv(OUT/'new_fold_metrics.csv',index=False)
new=pd.DataFrame(rows);cols=['loss_90','loss_competing','IBS_1_60']+[f'Brier_{h}' for h in H];
np.testing.assert_array_equal(new.fold.to_numpy(),prior.fold.to_numpy())
comparison=new[['fold']+cols].merge(prior[['fold']+cols],on='fold',suffixes=('_new','_old'),validate='one_to_one')
for col in cols:comparison[col+'_difference']=comparison[col+'_new']-comparison[col+'_old']
comparison.to_csv(OUT/'paired_comparison.csv',index=False)
summary=pd.DataFrame([{'metric':col,'new':new[col].mean(),'old':prior[col].mean(),'delta_new_minus_old':(new[col]-prior[col]).mean(),'folds_new_better':int((new[col]<prior[col]).sum())} for col in cols]);summary.to_csv(OUT/'summary.csv',index=False)
g=pd.DataFrame(outof);g['group']=pd.qcut(g.pred_60,5,labels=False,duplicates='drop');cal=[]
for idx,d in g.groupby('group'):
 s=1.;cif=0
 for t in range(1,61):
  n=(d.duration>=t).sum();d1=((d.duration==t)&(d.status==1)).sum();da=((d.duration==t)&(d.status>0)).sum()
  if n:cif+=s*d1/n;s*=1-da/n
 cal.append({'group':int(idx)+1,'n':len(d),'cases':int(((d.duration<=60)&(d.status==1)).sum()),'predicted':d.pred_60.mean(),'observed_AJ':cif})
pd.DataFrame(cal).to_csv(OUT/'calibration_60.csv',index=False)
(OUT/'metadata.json').write_text(json.dumps({'training_only':True,'test_used_this_run':False,'K_by_fold':knots,'fit_summaries':fit_summary,'seed':20261114,'censor_assumption':'KM marginal; requires appropriate censoring','business_horizons_fixed':False},indent=2))
print(summary.to_string(index=False),flush=True)
