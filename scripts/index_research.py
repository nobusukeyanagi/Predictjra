"""Experimental alternative indices calculated only from earlier race results."""
import math,re
from collections import defaultdict,deque
import numpy as np
from prediction_logic_production import parse_class_level
def num(v):
    try:
        x=float(v);return x if math.isfinite(x) else math.nan
    except (ValueError,TypeError):return math.nan
def seconds(v):
    try:
        if ":" in str(v):
            a,b=str(v).split(":",1);return float(a)*60+float(b)
        return num(v)
    except ValueError:return math.nan
def avg(values,weights):
    p=[(v,w) for v,w in zip(values,weights) if math.isfinite(v) and w>0]
    return sum(v*w for v,w in p)/sum(w for _,w in p) if p else math.nan
def clip(x):return min(100.,max(0.,x)) if math.isfinite(x) else math.nan
def settings(rng):
    return dict(runs=rng.choice((3,5,7,10)),decay=rng.choice((.55,.72,.88,1.)),
                clock=rng.choice(("relative","robust","mixed")),scale=rng.choice((10.,15.,22.)),
                cap=rng.choice((0.,1.,2.,8.)),section=rng.choice((0.,.3,.6)),
                flow=rng.choice((.2,.5,.8)),classMix=rng.choice((0.,.3,.6)),
                weights=[rng.choice((.2,.35,.5,.7)) for _ in range(3)],
                recent=rng.choice((.2,.4,.6,.8)),surface=rng.choice((.2,.35,.65,1.)),
                distance=rng.choice((600.,1200.,2400.)),ceiling=rng.choice((0.,.2,.4)),
                course=rng.choice((0.,.25,.5)),pace=rng.choice((0.,.4,.8)))
class Context:
    def __init__(self):self.groups=defaultdict(lambda:deque(maxlen=300))
    def keys(self,r):
        v=r.get("race_id","")[4:6];s=r.get("surface","");d=r.get("distance_m","")
        return [(v,s,d,r.get("track_condition","")),(v,s,d,""),("",s,d,"")]
    def reference(self,r):
        for k in self.keys(r):
            a=self.groups.get(k,())
            if len(a)>=12:
                m=float(np.median(a));return m,max(.2,float(np.median(np.abs(np.asarray(a)-m)))*1.4826)
        return math.nan,math.nan
    def enrich(self,rows,day):
        rows=[r for r in rows if r.get("date")==day]
        ts=[];ss=[];third_times=[]
        keyed=[]
        for r in rows:
            t=seconds(r.get("time"));s=num(r.get("last_3f"))
            if math.isfinite(t):
                ts.append(t)
                if num(r.get("finish_position"))==3:third_times.append(t)
            if math.isfinite(s):ss.append(s)
            keyed.append((r,tuple(self.keys(r))))
        third=min(third_times,default=math.nan)
        median=float(np.median(ts)) if ts else math.nan
        section=float(np.median(ss)) if ss else math.nan
        refs={}
        for r,key in keyed:
            if key not in refs:refs[key]=self.reference(r)
        return [{**r,"_field":len(rows),"_ref":refs[key],"_median":median,
                 "_section":section,"_third":third} for r,key in keyed]
    def update(self,rows):
        for r in rows:
            t=seconds(r.get("time"));d=num(r.get("distance_m"))
            if math.isfinite(t) and d>0:
                for k in set(self.keys(r)):self.groups[k].append(t*1000/d)
def parts(r,c):
    t=seconds(r.get("time"));d=num(r.get("distance_m"));f=num(r.get("finish_position"))
    field=max(2,r.get("_field",2));finish=100*(1-(f-1)/(field-1))
    if c["cap"]>0 and f>3 and math.isfinite(r["_third"]):t=min(t,r["_third"]+c["cap"])
    m,s=r["_ref"];clock=clip(50+c["scale"]*(m-t*1000/d)/s) if d>0 and s>0 else math.nan
    relative=clip(50+c["scale"]*(r["_median"]-t))
    run=clock if c["clock"]=="robust" else relative if c["clock"]=="relative" else avg([clock,relative],[.65,.35])
    pos=[int(x) for x in re.findall(r"\d+",r.get("passing_order",""))]
    front=1-(pos[0]-1)/(field-1) if pos else math.nan
    move=clip(50+50*(pos[-1]-f)/(field-1)) if pos else math.nan
    section=clip(50+20*(r["_section"]-num(r.get("last_3f"))))
    flow=avg([move,finish,section],[(1-c["section"])*c["flow"],(1-c["section"])*(1-c["flow"]),c["section"]])
    if "_researchClass" in r:
        # Use verified classes in transition models, not a guessed 3-win class.
        level={"新":0,"未":0,"1勝":1,"2勝":2,"3勝":3,"OP":4,"L":4,
               "GIII":5,"JGIII":5,"GII":6,"JGII":6,"GI":7,"JGI":7}.get(r["_researchClass"],math.nan)
    else:
        level=parse_class_level(r.get("race_name",""))
    power=avg([finish,100*level/7],[1-c["classMix"],c["classMix"]])
    return [run,flow,power,front]
def existing(h):
    out=[num(h.get(k)) for k in ("recentIndex","currentRun","currentFlow","currentPower","today","total","expectedPopularity")]
    for i in range(5):
        try:
            a=[float(v) for v in h.get("recent",[])[i].split("/")]
            if len(a)!=3:raise ValueError()
        except (IndexError,ValueError,TypeError,AttributeError):a=[math.nan]*3
        out+=a
    return out
def recalculate(day,race,hs,history,c,name):
    cond=(race.get("modelMeta") or {}).get("indexDetail",{}).get("raceConditions",{})
    surf=str(cond.get("surface") or "");dist=num(cond.get("distanceM"));venue=race["raceId"][4:6]
    records=[]
    for h in hs:
        rows=history.get(name(h.get("name")),[])
        rows=list(reversed(rows[-c["runs"]:])) if len({r.get("horse_id") for r in rows if r.get("horse_id")})<=1 else []
        assert all(r["date"]<day for r in rows)
        p=[parts(r,c) for r in rows];w=[c["decay"]**i for i in range(len(rows))]
        records.append((rows,p,w,avg([a[3] for a in p],w)))
    pace=sum(f>=.62 for _,_,_,f in records if math.isfinite(f))/max(1,len(hs))
    out=[]
    for rows,p,w,front in records:
        prior=[avg([a[k] for a in p],w) for k in range(3)]
        adj=[v*(1 if r.get("surface")==surf else c["surface"])*max(.15,1-abs(num(r.get("distance_m"))-dist)/c["distance"]) if math.isfinite(dist) and math.isfinite(num(r.get("distance_m"))) else v for r,v in zip(rows,w)]
        run=avg([a[0] for a in p],adj);ceil=max((a[0] for a in p if math.isfinite(a[0])),default=math.nan)
        run=avg([run,ceil],[1-c["ceiling"],c["ceiling"]])
        flow=avg([prior[1],clip(50+100*(.25-pace)*(front-.5))],[1-c["pace"],c["pace"]])
        same=[avg(a[:3],c["weights"]) for r,a in zip(rows,p) if r.get("race_id","")[4:6]==venue]
        power=avg([prior[2],avg(same,[1.]*len(same))],[1-c["course"],c["course"]])
        recent=avg(prior,c["weights"]);today=avg([run,flow,power],c["weights"])
        total=avg([recent,today],[c["recent"],1-c["recent"]])
        out.append(prior+[run,flow,power,recent,today,total,front,pace,len(rows)])
    return out
