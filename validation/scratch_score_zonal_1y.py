import sys, numpy as np, pandas as pd, pypsa, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
S=sys.argv[1]
n=pypsa.Network('resources/network/Runtime_2020_zonal_1y_solved.nc')
idx=n.snapshots
g=n.generators_t.p.T.groupby(n.generators.carrier).sum().T
su=n.storage_units_t.p.T.groupby(n.storage_units.carrier).sum().T
print('storage carriers',list(su.columns), 'links',n.links.carrier.value_counts().to_dict())
e=pd.read_csv('data/demand/espeni.csv',usecols=lambda c: c.startswith('ELEC_elex_startTime') or 'POWER' in c)
e.index=pd.to_datetime(e.iloc[:,0],utc=True).dt.tz_localize(None); e=e.drop(columns=e.columns[0])
e.columns=[c.split('ELEC_POWER_')[1].split('[')[0] for c in e.columns]
e=e.loc['2020'].resample('h').mean().reindex(idx)
obs={'nuclear':e.ELEX_NUCLEAR,'gas':e.ELEX_CCGT+e.ELEX_OCGT,'coal':e.ELEX_COAL,'biomass':e.ELEX_BIOMASS_POSTCALC,
 'wind_tx':e.ELEX_WIND,'wind_emb':e.NGEM_EMBEDDED_WIND_GENERATION,'solar':e.NGEM_EMBEDDED_SOLAR_GENERATION,
 'hydro':e.ELEX_NPSHYD,'imports_net':e.ELEX_NET_IMPORTS,'PS_net':e.ELEX_PS,'demand':e.TOTAL_ESPENI}
G=lambda *c: sum(g[x] for x in c if x in g)
imp=G('EU_import')
# links (interconnectors?) net into GB
mod={'nuclear':G('nuclear'),'gas':G('CCGT','OCGT'),'coal':G('coal'),'biomass':G('biomass'),
 'wind_tx':G('wind_onshore','wind_offshore'),'wind_emb':G('embedded_wind'),'solar':G('solar_pv','embedded_solar'),
 'hydro':G('large_hydro','small_hydro'),'imports_net':imp,'PS_net':su.sum(axis=1) if len(su.columns) else imp*0,
 'demand':n.loads_t.p.sum(axis=1)}
rows=[]
for k in obs:
    o,m=obs[k],mod[k]; ok=o.notna()
    o,m=o[ok],m[ok]
    rmse=np.sqrt(((m-o)**2).mean()); 
    rows.append(dict(q=k,obs_TWh=o.sum()/1e6,mod_TWh=m.sum()/1e6,ratio=m.sum()/o.sum() if o.sum() else np.nan,
      r=np.corrcoef(o,m)[0,1] if m.std()>0 else np.nan,nrmse=rmse/o.abs().mean(),obs_std=o.std(),mod_std=m.std()))
print(pd.DataFrame(rows).round(3).to_string(index=False))
# prices
p=n.buses_t.marginal_price
w=n.loads_t.p.groupby(n.loads.bus,axis=1).sum() if False else None
pm=p.mean(axis=1)
mid=pd.read_parquet(S+'/elexcache/mid_prices_2020.parquet'); mid.index=pd.to_datetime(mid.datetime); mid=mid.mid_price.resample('h').mean().reindex(idx)
ok=mid.notna()
a,b=pm[ok],mid[ok]
print(f"\nPRICE  model mean {a.mean():.1f} std {a.std():.1f} min {a.min():.1f} p95 {a.quantile(.95):.1f} max {a.max():.1f} neg_h {(a<0).sum()}")
print(f"       MID   mean {b.mean():.1f} std {b.std():.1f} min {b.min():.1f} p95 {b.quantile(.95):.1f} max {b.max():.1f} neg_h {(b<0).sum()}")
print(f"       r={np.corrcoef(a,b)[0,1]:.3f} MAE={np.abs(a-b).mean():.1f}  daily-spread r={np.corrcoef(a.resample('D').apply(lambda x:x.max()-x.min()),b.resample('D').apply(lambda x:x.max()-x.min()))[0,1]:.3f}")
print('spatial price spread mean', (p.max(axis=1)-p.min(axis=1)).mean().round(2))
print('price value counts top:', pm.round(1).value_counts().head(8).to_dict())
# double counting check: 'other' gen vs ESPENI other
oth=G('waste_to_energy','landfill_gas','biogas','sewage_gas','advanced_biofuel')
print('\nother-plant model TWh',round(oth.sum()/1e6,2),' ESPENI OTHER',round(e.ELEX_OTHER_POSTCALC.sum()/1e6,2))
print('demand model-ESPENI TWh', round((mod['demand']-obs['demand']).sum()/1e6,2))
# curtailment of wind
for c in ['wind_onshore','wind_offshore','embedded_wind','solar_pv']:
    if c in g:
        av=(n.generators_t.p_max_pu*n.generators.p_nom).T.groupby(n.generators.carrier).sum().T.get(c)
        if av is not None: print(c,'available',round(av.sum()/1e6,2),'dispatched',round(g[c].sum()/1e6,2))
