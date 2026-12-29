import numpy as np,pandas as pd
exec(compile(open('cox_cv_time_cif.py').read().split('records=[];allpred=[]; diagnostics=[]')[0],'cox_cv_time_cif.py','exec'))
rows=[]
for fold,(tr,va) in enumerate(folds.split(df,status),1):
 W,Y,detail=weights(tr,va);sv=1.;cif=0.;curve=[]
 for t in range(1,121):
  n=(T[tr]>=t).sum();d1=((T[tr]==t)&(status[tr]==1)).sum();de=((T[tr]==t)&(status[tr]>0)).sum()
  if n:cif+=sv*d1/n;sv*=1-de/n
  curve.append(cif)
 bs=np.mean(W*(Y-np.array(curve)[None,:])**2,axis=0)
 row={'fold':fold,'IBS_1_60_null':np.trapezoid(bs[:60],np.arange(1,61))/59}
 for t in H:row['Brier_null_'+str(t)]=bs[t-1] if detail[t-1]['supported'] else np.nan
 rows.append(row)
pd.DataFrame(rows).to_csv(OUT/'null_metrics.csv',index=False)
print(pd.DataFrame(rows).mean().to_string())
