"""Reproduce baseline Cox and exploratory competing-risk validation.
Python dependencies: numpy pandas scipy lifelines scikit-learn matplotlib.
Run beside cox_analysis_2015.txt and cox_split_assignments.txt.
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.stats import chi2
from sklearn.metrics import roc_auc_score
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import proportional_hazard_test
from lifelines.utils import concordance_index

OUT=Path('cox_results'); OUT.mkdir(exist_ok=True)
df=pd.read_csv('cox_analysis_2015.txt',sep='|',dtype={'loan_id':str,'terminal_code':str})
split=pd.read_csv('cox_split_assignments.txt',sep='|')
df=df.merge(split,on='loan_id',validate='one_to_one')
assert len(df)==49974 and df.loan_id.is_unique
train=df[df.split=='train'].copy(); test=df[df.split=='test'].copy()
medians={k:float(train[k].median()) for k in ['dti','cltv']}
FEATURES=['fico_50','rate_pp','upb_100k','cltv_10','dti_10','age_12','dti_missing']
def design(data):
    return pd.DataFrame({'fico_50':data.classic_fico/50,
       'rate_pp':data.orig_rate,'upb_100k':data.orig_upb/100000,
       'cltv_10':data.cltv.fillna(medians['cltv'])/10,
       'dti_10':data.dti.fillna(medians['dti'])/10,
       'age_12':data.entry_age_months/12,'dti_missing':data.dti_missing,
       'duration':data.duration_months,'event':data.event},index=data.index)
tr=design(train); te=design(test)
assert tr.notna().all().all() and te.notna().all().all()
model=CoxPHFitter().fit(tr,'duration','event',batch_mode=True)
model.summary.to_csv(OUT/'cox_coefficients.csv')
ph=proportional_hazard_test(model,tr,time_transform='rank')
ph.summary.to_csv(OUT/'schoenfeld_rank_test.csv')
metrics={'train_n':len(tr),'test_n':len(te),'train_events':int(tr.event.sum()),
 'test_events':int(te.event.sum()),'train_medians':medians,
 'train_c_index':float(model.concordance_index_),
 'test_c_index':float(concordance_index(te.duration,-model.predict_partial_hazard(te),te.event)),
 'lifelines_version':__import__('lifelines').__version__}
# Standardized input-independent missingness report.
missing=[]
for name,frame in [('train',train),('test',test)]:
 for col in ['classic_fico','orig_rate','orig_upb','cltv','dti','entry_age_months']:
  missing.append({'split':name,'variable':col,'n_missing':int(frame[col].isna().sum()),'missing_rate':float(frame[col].isna().mean())})
pd.DataFrame(missing).to_csv(OUT/'missing_rates.csv',index=False)
# Diagnostic plots: binned conditional martingale residuals; scaled Schoenfeld trends.
mart=model.compute_residuals(tr,kind='martingale').martingale.reindex(tr.index)
schoen=model.compute_residuals(tr,kind='scaled_schoenfeld')
fig,axs=plt.subplots(2,3,figsize=(13,7))
for ax,col in zip(axs.flat,FEATURES[:6]):
 tmp=pd.DataFrame({'x':tr[col],'r':mart})
 tmp['bin']=pd.qcut(tmp.x,20,duplicates='drop')
 b=tmp.groupby('bin',observed=True)[['x','r']].mean()
 ax.plot(b.x,b.r,'o-');ax.axhline(0,color='gray',lw=1);ax.set_title(col);ax.set_ylabel('Mean martingale residual')
fig.tight_layout();fig.savefig(OUT/'martingale.png',dpi=150);plt.close(fig)
fig,axs=plt.subplots(3,3,figsize=(13,10))
for ax,col in zip(axs.flat,FEATURES):
 tmp=pd.DataFrame({'t':tr.loc[schoen.index,'duration'],'r':schoen[col]})
 tmp['bin']=pd.qcut(tmp.t,12,duplicates='drop')
 b=tmp.groupby('bin',observed=True)[['t','r']].mean()
 ax.plot(b.t,b.r,'o-');ax.axhline(0,color='gray',lw=1);ax.set_title(col);ax.set_xlabel('Months from first observation')
for ax in axs.flat[len(FEATURES):]:ax.set_visible(False)
fig.tight_layout();fig.savefig(OUT/'schoenfeld.png',dpi=150);plt.close(fig)
# Functional-form sensitivity: a single centered quadratic term per continuous covariate.
nonlinear=[]
for col in FEATURES[:6]:
 q=tr.copy();q[col+'_squared']=(q[col]-tr[col].mean())**2
 fit=CoxPHFitter().fit(q,'duration','event',batch_mode=True)
 stat=2*(fit.log_likelihood_-model.log_likelihood_)
 nonlinear.append({'variable':col,'LR_chi2_1df':stat,'p':chi2.sf(max(0,stat),1)})
pd.DataFrame(nonlinear).to_csv(OUT/'quadratic_form_tests.csv',index=False)
# Sensitivity fits on training only, preserving the original test set.
sens=[]
for name,mask in [('exclude_same_month',train.same_month_event_terminal==0),('exclude_late',train.entry_age_months==0)]:
 subset=tr.loc[mask].copy()
 if name=='exclude_late': subset=subset.drop(columns='age_12')
 fit=CoxPHFitter().fit(subset,'duration','event',batch_mode=True)
 for col in fit.params_.index:
  sens.append({'scenario':name,'variable':col,'HR':float(np.exp(fit.params_[col])),'baseline_HR':float(np.exp(model.params_[col]))})
 # no late group has constant age_12, handled separately below
pd.DataFrame(sens).to_csv(OUT/'sensitivity_HR.csv',index=False)
# 1=90+ delinquency, 2=prepaid/matured or REO disposal before 90+, 0=censored.
# Codes 16/96 are loss of observation; baseline assumes noninformative censoring conditional on X.
def status(data):
 return np.where(data.event==1,1,np.where(data.exit_reason.isin(['terminal_01','terminal_09']),2,0))
train_status=status(train); test_status=status(test)
competing=tr.copy();competing['event']=(train_status==2).astype(int)
comp_model=CoxPHFitter().fit(competing,'duration','event',batch_mode=True)
comp_model.summary.to_csv(OUT/'competing_cox_coefficients.csv')
# Exact discrete-time Aalen-Johansen updates, no jitter of monthly ties.
def aj(data):
 st=status(data);duration=data.duration_months.to_numpy();surv=1.;f1=0.;f2=0.;out=[]
 for t in np.sort(np.unique(duration)):
  at_risk=np.sum(duration>=t);d1=np.sum((duration==t)&(st==1));d2=np.sum((duration==t)&(st==2))
  f1+=surv*d1/at_risk;f2+=surv*d2/at_risk;surv*=1-(d1+d2)/at_risk
  out.append((t,at_risk,surv,f1,f2))
 return pd.DataFrame(out,columns=['month','n_risk','survival_all_causes','cif_90','cif_competing'])
aj_all=aj(df);aj_all.to_csv(OUT/'aalen_johansen.csv',index=False)
fig,ax=plt.subplots(figsize=(8,4));ax.step(aj_all.month,aj_all.cif_90,where='post',label='90+ delinquency');ax.step(aj_all.month,aj_all.cif_competing,where='post',label='Prepayment/maturity or disposal');ax.set(xlabel='Months from first observation',ylabel='Cumulative incidence',ylim=(0,1));ax.legend();fig.tight_layout();fig.savefig(OUT/'cif.png',dpi=150);plt.close(fig)
# Model CIF integrates both cause-specific hazards. Piecewise-constant month hazards.
def predict_cif(data,horizon=60):
 x=design(data);r1=model.predict_partial_hazard(x).to_numpy();r2=comp_model.predict_partial_hazard(x).to_numpy()
 h1=model.baseline_hazard_.iloc[:,0].reindex(range(1,horizon+1),fill_value=0).to_numpy()
 h2=comp_model.baseline_hazard_.iloc[:,0].reindex(range(1,horizon+1),fill_value=0).to_numpy()
 surv=np.ones(len(data));f=np.zeros(len(data));output=[]
 for a,b in zip(h1,h2):
  a=r1*a;b=r2*b;total=a+b
  f+=surv*(-np.expm1(-total))*np.divide(a,total,out=np.zeros_like(a),where=total>0)
  surv*=np.exp(-total);output.append(f.copy())
 return np.array(output).T
pred=predict_cif(test)
assert (np.diff(pred,axis=1)>=-1e-12).all() and (pred>=0).all() and (pred<=1).all()
# Training censoring KM. IPCW at observed events uses G(t-); at horizon G(t).
km=KaplanMeierFitter().fit(train.duration_months,event_observed=train_status==0)
kt=km.survival_function_.index.to_numpy();kg=km.survival_function_.iloc[:,0].to_numpy()
def g(time,left=False):
 ind=np.searchsorted(kt,np.asarray(time),side='left' if left else 'right')-1
 return np.where(ind<0,1.,kg[np.maximum(ind,0)])
time=test.duration_months.to_numpy();gte=g(time,left=True)
checks=[];bs=[];ajtrain=aj(train)
for t in range(1,61):
 observed_event=(time<=t)&(test_status>0);alive=time>t
 weight=np.zeros(len(test));weight[observed_event]=1/gte[observed_event];weight[alive]=1/g(np.array(t))
 y=((time<=t)&(test_status==1)).astype(int);risk=pred[:,t-1]
 brier=float(np.mean(weight*(y-risk)**2));bs.append(brier)
 base=ajtrain.loc[ajtrain.month<=t,'cif_90'];base=float(base.iloc[-1]) if len(base) else 0.
 if t in [12,24,36,60]:
  auc=float(roc_auc_score(y, risk, sample_weight=weight))
  checks.append({'month':t,'test_at_risk':int(np.sum(time>=t)),'observed_cases':int(y.sum()),'censor_survival_G':float(g(np.array(t))),
   'AUC_IPCW_competing':auc,'Brier_IPCW':brier,'Brier_null_training_AJ':float(np.mean(weight*(y-base)**2))})
pd.DataFrame(checks).to_csv(OUT/'exploratory_time_metrics.csv',index=False)
metrics['exploratory_IBS_1_60']=float(np.trapezoid(bs,np.arange(1,61))/59)
# Calibration quintiles at 24 months, exploratory; AJ within each independent test group.
t=24;group=pd.qcut(pred[:,t-1],5,labels=False,duplicates='drop');cal=[]
for k in np.unique(group):
 mask=group==k;sub=test.iloc[np.flatnonzero(mask)];curve=aj(sub);obs=curve.loc[curve.month<=t,'cif_90']
 cal.append({'group':int(k)+1,'n':int(mask.sum()),'predicted':float(pred[mask,t-1].mean()),'observed_AJ':float(obs.iloc[-1]) if len(obs) else 0.})
pd.DataFrame(cal).to_csv(OUT/'calibration_24m.csv',index=False)
fig,ax=plt.subplots(figsize=(5,5));c=pd.DataFrame(cal);ax.plot(c.predicted,c.observed_AJ,'o-');mx=max(c.predicted.max(),c.observed_AJ.max())*1.1;ax.plot([0,mx],[0,mx],'--',color='gray');ax.set(xlabel='Mean predicted CIF',ylabel='Observed Aalen-Johansen CIF',title='Exploratory 24-month calibration');fig.tight_layout();fig.savefig(OUT/'calibration_24m.png',dpi=150);plt.close(fig)
(OUT/'metrics.json').write_text(json.dumps(metrics,indent=2))
print(json.dumps(metrics,indent=2));print(model.summary[['exp(coef)','exp(coef) lower 95%','exp(coef) upper 95%','p']]);print(ph.summary);print(pd.DataFrame(checks))
# Sensitivity to effective terminal month; clamp to the March 2026 data cutoff.
def mi(values):
    s=values.astype(str).str.replace('.0','',regex=False)
    return s.str[:4].astype(int)*12+s.str[4:6].astype(int)-1
alt=tr.copy()
mask=(train.event==0)&train.terminal_effective_ym.notna()
new_end=np.minimum(mi(train.loc[mask,'terminal_effective_ym']),2026*12+3-1)
alt.loc[mask,'duration']=new_end-mi(train.loc[mask,'first_period'])
assert (alt.duration>0).all()
fit=CoxPHFitter().fit(alt,'duration','event',batch_mode=True)
pd.DataFrame({'baseline_HR':np.exp(model.params_), 'effective_date_HR':np.exp(fit.params_)}).to_csv(OUT/'effective_date_sensitivity.csv')
# Independent check of the AJ implementation with scikit-survival.
from sksurv.nonparametric import cumulative_incidence_competing_risks
aj_times,aj_values=cumulative_incidence_competing_risks(status(df),df.duration_months.to_numpy(),conf_type=None)
np.testing.assert_allclose(aj_values[1],aj_all.cif_90,rtol=1e-10,atol=1e-12)
print('AJ independent check passed; changed train durations:',int((alt.duration!=tr.duration).sum()))
