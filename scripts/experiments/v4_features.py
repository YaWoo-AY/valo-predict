"""v4 search (Dec 2026): experimental features layered on FeatureBuilder. Dev periods only.

Nothing here passed (see README, "v4 search"); kept so the experiments can be rerun.
Usage, from the repo root:
    python -i scripts/experiments/v4_features.py
    >>> df = frame()                       # base + experimental features for every map
    >>> cmp(df, BASE, {"+map_resid": BASE + ["map_resid_diff"]})   # Jul 2024 - Jun 2025
    >>> cmp(df, BASE, {...}, start="2024-01")                       # wider dev window
"""
import math, json, sqlite3
from collections import defaultdict
import numpy as np, pandas as pd
from pathlib import Path
from valo.config import DB_PATH
from valo.features.build import FeatureBuilder, FeatureConfig, State, Decayed, load_side_tables, FEATURE_GROUPS
from valo.evaluate.backtest import load_dataset
from valo.ratings.elo import EloParams, expected
from valo.models.map_model import MapModel

class R:  # decayed residual mean
    __slots__=("s","n","day")
    def __init__(s): s.s=0.0; s.n=0.0; s.day=None
    def _age(s, day, hl):
        if s.day is not None and day> s.day:
            f=0.5**((day-s.day)/hl); s.s*=f; s.n*=f
        s.day=day if s.day is None else max(s.day,day)
    def add(s,v,day,hl): s._age(day,hl); s.s+=v; s.n+=1
    def mean(s,day,hl,k): s._age(day,hl); return s.s/(s.n+k)
    def cnt(s,day,hl): s._age(day,hl); return s.n

class X(FeatureBuilder):
    P = dict(map_hl=365., map_k=6., form_hl=45., form_k=4., h2h_k=3., round_k=24., share_a=1.0, pform_hl=60.)
    def __init__(s,*a,**kw):
        super().__init__(*a,**kw)
        s.mres=defaultdict(R); s.form=defaultdict(R); s.h2h=defaultdict(R); s.relo=defaultdict(float)
        s.cnt_map=defaultdict(Decayed); s.cnt_all=defaultdict(Decayed); s.pform=defaultdict(Decayed)
        s.maps_today={}
    def row(s, st, m, day, a, b, map_name, picker, side):
        f=super().row(st,m,day,a,b,map_name,picker,side); P=s.P
        if map_name:
            f["map_resid_diff"]=(s.mres[(a,map_name)].mean(day,P["map_hl"],P["map_k"])-s.mres[(b,map_name)].mean(day,P["map_hl"],P["map_k"]))*10
            def share(t):
                return math.log((s.cnt_map[(t,map_name)].count(day,P["map_hl"])+P["share_a"])/(s.cnt_all[t].count(day,P["map_hl"])+7*P["share_a"]))
            f["map_share_diff"]=share(a)-share(b)
        else:
            f["map_resid_diff"]=0.0; f["map_share_diff"]=0.0
        f["form_diff"]=(s.form[a].mean(day,P["form_hl"],P["form_k"])-s.form[b].mean(day,P["form_hl"],P["form_k"]))*10
        key=(min(a,b),max(a,b)); h=s.h2h[key].mean(day,365.,P["h2h_k"])*10
        f["h2h_diff"]= h if a<b else -h
        f["round_elo_diff"]=(s.relo[a]-s.relo[b])/100.
        def pf(t):
            players=s._lineup(m,t) or sorted(st.last_lineup.get(t,set()))
            if not players: return 1.0
            return sum(s.pform[p].rate(day,P["pform_hl"],1.0,5.) for p in players)/len(players)
        f["player_form_diff"]=(pf(a)-pf(b))*10
        return f
    def update(s, st, m, day, mp):
        a,b=m.team_a,m.team_b; P=s.P
        e=expected(st.elo.diff(a,b)); y=1.0 if mp["winner"]==a else 0.0; r=y-e
        name=mp["map_name"]
        s.mres[(a,name)].add(r,day,P["map_hl"]); s.mres[(b,name)].add(-r,day,P["map_hl"])
        s.form[a].add(r,day,P["form_hl"]); s.form[b].add(-r,day,P["form_hl"])
        key=(min(a,b),max(a,b)); s.h2h[key].add(r if a<b else -r,day,365.)
        sa,sb=mp.get("score_a") or 0, mp.get("score_b") or 0
        if sa+sb>0:
            er=expected(s.relo[a]-s.relo[b]); share=sa/(sa+sb)
            # map share 13-x: scale so round share deviations ~ win deviations
            d=P["round_k"]*(share-er)*2
            s.relo[a]+=d; s.relo[b]-=d
        for t in (a,b):
            s.cnt_map[(t,name)].add(1.0,1.0,day,P["map_hl"]); s.cnt_all[t].add(1.0,1.0,day,P["map_hl"])
            for p in s.lineups.get((mp["map_id"],t),[]):
                rr=s.player_ratings.get((mp["map_id"],p))
                if rr is not None and mp.get("stats_complete",1): s.pform[p].add(rr,1.0,day,P["pform_hl"])
        super().update(st,m,day,mp)

NEW=["map_resid_diff","map_share_diff","form_diff","h2h_diff","round_elo_diff","player_form_diff"]
BASE=["elo_diff","pick","side_bias","player_rating_diff","continuity_diff","standin_diff","experience_diff","rest_diff"]

def frame(params=None, cfg=None):
    p=json.load(open(Path(__file__).resolve().parents[2] / 'config' / 'elo_params.json')); p={k:v for k,v in p.items() if not k.startswith('_')}
    conn=sqlite3.connect(DB_PATH); data=load_dataset(conn); lu,ro,ra=load_side_tables(conn)
    b=X(data,EloParams(**p),cfg or FeatureConfig(experience_cap=80),lu,ro,ra)
    if params: b.P={**X.P,**params}
    df=pd.DataFrame(b.walk()); df["month"]=df.date.str[:7]; return df

def walk(df, feats, C=0.03, start="2024-07", end="2025-06", kind="lr"):
    months=sorted(m for m in df.month.unique() if start<=m<=end)
    out=[]
    for mon in months:
        te=df[df.month==mon]
        out.append(pd.Series(MapModel(feats,kind,C).fit(df[df.month<mon]).predict(te),index=te.index))
    p=pd.concat(out).clip(1e-9,1-1e-9); y=df.loc[p.index,"y"]
    return -(y*np.log(p)+(1-y)*np.log(1-p)), p

def cmp(df, base, variants, **kw):
    lb,_=walk(df,base,**kw); print(f"{'base':28s} {lb.mean():.5f}  n={len(lb)}")
    for name,fs in variants.items():
        l,_=walk(df,fs,**kw); d=l-lb
        print(f"{name:28s} {l.mean():.5f}  {d.mean():+.5f} ± {d.std()/math.sqrt(len(d)):.5f}")

from scipy.optimize import minimize
def _fit_scales(z, y, groups, ridge=0.0):
    G=sorted(set(groups)); idx={g:i for i,g in enumerate(G)}; gi=np.array([idx[g] for g in groups])
    def nll(a):
        s=a[gi]*z; return np.sum(np.logaddexp(0,-s)*y+np.logaddexp(0,s)*(1-y))+ridge*np.sum((a-1)**2)
    a=minimize(nll,np.ones(len(G)),method="L-BFGS-B").x
    return dict(zip(G,a))

def walk_scaled(df, feats, C=0.03, start="2024-07", end="2025-06", grp=lambda d:(d.pick==0).map({True:"dec",False:"pick"}), ridge=0.0, oos=True):
    months=sorted(m for m in df.month.unique() if start<=m<=end); out=[]; scales=[]
    for mon in months:
        tr=df[df.month<mon]; te=df[df.month==mon]
        if oos:  # scales fitted on out-of-sample predictions of earlier months (12-month walk inside train)
            inner=sorted(m for m in tr.month.unique())[-12:]
            zs=[];ys=[];gs=[]
            for im in inner:
                itr=tr[tr.month<im]; ite=tr[tr.month==im]
                if len(itr)<300: continue
                pp=MapModel(feats,"lr",C).fit(itr).predict(ite).clip(1e-9,1-1e-9)
                zs.append(np.log(pp/(1-pp))); ys.append(ite.y.to_numpy()); gs+=list(grp(ite))
            z=np.concatenate(zs); y=np.concatenate(ys); g=gs
        else:
            pp=MapModel(feats,"lr",C).fit(tr).predict(tr).clip(1e-9,1-1e-9); z=np.log(pp/(1-pp)); y=tr.y.to_numpy(); g=list(grp(tr))
        sc=_fit_scales(z,y,g,ridge); scales.append(sc)
        m=MapModel(feats,"lr",C).fit(tr); pt=m.predict(te).clip(1e-9,1-1e-9); zt=np.log(pt/(1-pt))
        a=np.array([sc.get(x,1.0) for x in grp(te)])
        out.append(pd.Series(1/(1+np.exp(-a*zt)),index=te.index))
    p=pd.concat(out).clip(1e-9,1-1e-9); y=df.loc[p.index,"y"]
    return -(y*np.log(p)+(1-y)*np.log(1-p)), p, scales
