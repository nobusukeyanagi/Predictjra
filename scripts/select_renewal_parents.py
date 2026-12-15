"""Select nine initial parents from verified old-period theory re-evaluations
and complete common-rule evidence. No round or adoption writes.

Structure normalization v1: categorical mismatch=1, numeric difference /
fixed grammar span (clamped to 1), missing active setting=1, average within
each of the five classes. Legacy score-generator families have fixed settings;
selection-rule genes are deliberately excluded from model structure.
"""
import argparse
import gzip
import json
import math
from functools import lru_cache
from pathlib import Path
import numpy as np
from core.renewal_layout import (fingerprint,RESEARCH_YEARS,ROLES,HEATS,
    weighted_structure_difference,pair_originality,select_parent_models,
    five_year_stability,period_research_score,race_prediction_difference)
from core.research_metrics import mean_roi,totals
from core.json_io import write_json
from prepare_renewal_evidence import inputs,hold,model_structure,STORE

VERSION="renewal-initial-parents-v1"
EVIDENCE_RUN=49469671021
EVIDENCE_COMMIT="fde03b75c4949c26cee0757a222d2707ae287de1"
SPANS={"window":78000,"refit":8,"leaves":16,"iterations":45,"regularization":13,
       "runs":7,"decay":.45,"scale":12,"cap":8,"section":.6,"flow":.6,
       "classMix":.6,"recent":.6,"surface":.8,"distance":1800,"ceiling":.4,
       "course":.5,"pace":.8,"weights":.5,"blendWeight":1.}

def structure_parts(model):
    family=model["family"]
    cfg=dict(model.get("config",{}))
    if family!="expanded":
        parts={"data":{"source":"legacy-"+family},
                "method":{"algorithm":"legacy-"+family},
                "coefficients":{"scheme":"legacy-fixed"},
                "trainingRange":{"window":"annual-expanding"},
                "trainingSettings":{"refit":12,"schedule":"annual"}}
        blend=model.get("blend")
        if blend:
            parts["data"]["blendSource"]=blend["family"]
            parts["method"]["blendMethod"]="weighted-probability"
            parts["coefficients"]["blendWeight"]=blend["weight"]
        return parts
    idx=cfg.pop("index",{})
    data={k:cfg.pop(k) for k in ("source","featureMode","raceClassMode") if k in cfg}
    method={"algorithm":cfg.pop("algorithm","histogram")}
    if "clock" in idx:method["clock"]=idx["clock"]
    window={k:cfg.pop(k) for k in ("window",) if k in cfg}
    coefficients={}
    for k,v in idx.items():
        if k=="clock":continue
        if isinstance(v,list):
            coefficients.update({f"{k}.{i}":x for i,x in enumerate(v)})
        else:coefficients[k]=v
    return {"data":data,"method":method,"coefficients":coefficients,
            "trainingRange":window,"trainingSettings":cfg}

def class_diff(a,b):
    keys=set(a)|set(b)
    if not keys:return 0.
    vals=[]
    for k in sorted(keys):
        if k not in a or k not in b:vals.append(1.);continue
        x,y=a[k],b[k]
        if x==y:vals.append(0.);continue
        span=SPANS.get(k.split(".")[0])
        if span and type(x) in (int,float) and type(y) in (int,float):
            vals.append(min(1.,abs(x-y)/span))
        else:vals.append(1.)
    return math.fsum(vals)/len(vals)

def structural(a,b):
    a,b=structure_parts(a),structure_parts(b)
    parts={k:class_diff(a[k],b[k]) for k in a}
    return weighted_structure_difference(parts),parts

def encode(rows):
    axes=[];masks=[]
    for r in rows:
        if len(r)<3 or len(set(r))!=len(r) or any(type(h) is not int or not 1<=h<=63 for h in r):
            raise ValueError("invalid prediction")
        axes.append(r[:2])
        masks.append(sum(1<<h for h in r[2:]))
    return np.asarray(axes,dtype=np.int16),np.asarray(masks,dtype=np.uint64)

def rule_difference(a,b):
    axes,x=a;other,y=b
    if axes.shape!=other.shape or x.shape!=y.shape or not len(x):raise ValueError("race coverage mismatch")
    union=np.bitwise_count(x|y)
    if np.any(union==0):raise ValueError("empty opponent union")
    return float(np.mean(.5*(axes[:,0]!=other[:,0])+.25*(axes[:,1]!=other[:,1])+
                         .25*np.bitwise_count(x^y)/union))

def select(directory,output):
    hold()
    seed,counts,models=inputs()
    records={r["id"]:r for r in seed["ranked"]};records.update(seed["controls"])
    current=json.loads((STORE/"promotion"/"production.json").read_text())["events"][-1]["id"]
    if current not in seed["controls"]:raise ValueError("current adopted model not in verified controls")
    evidence={};checksums={};ref=None;rules=None;runtime=None
    for path in sorted(directory.rglob("*.json.gz")):
        wrapper=json.loads(gzip.decompress(path.read_bytes()))
        p=wrapper["payload"];mid=p["model"]["id"]
        if mid in evidence or models.get(mid)!=p["model"] or fingerprint(p)!=wrapper["digest"]:
            raise ValueError("invalid model evidence")
        if p["sourceCommit"]!=seed["sourceCommit"] or p["rawCommit"]!=seed["rawCommit"] or p["historicalFingerprint"]!=seed["researchManifest"]["historicalFingerprint"]:
            raise ValueError("different research snapshot")
        if ref is None:ref=p["raceIds"];rules=p["ruleIds"];runtime=p["runtime"]
        if p["raceIds"]!=ref or p["ruleIds"]!=rules or p["runtime"]!=runtime:
            raise ValueError("incompatible full evidence")
        if len(ref)!=sum(counts.values()) or len(set(ref))!=len(ref) or len(rules)!=8 or len(set(rules))!=8 or set(p["predictions"])!=set(rules):
            raise ValueError("invalid coverage")
        evidence[mid]={rid:encode(p["predictions"][rid]) for rid in rules}
        if any(len(v[0])!=len(ref) for v in evidence[mid].values()):raise ValueError("missing race")
        checksums[mid]=wrapper["digest"]
    if set(evidence)!=set(models):raise ValueError("incomplete candidate evidence")
    entries=[]
    for r in records.values():
        structure=model_structure(r["spec"])
        score=period_research_score(r["yearly"],RESEARCH_YEARS)
        if not math.isclose(score,r["score"],abs_tol=1e-9):raise ValueError("seed score mismatch")
        entries.append({"id":r["id"],"modelId":fingerprint(structure),"structure":structure,
                        "spec":r["spec"],"researchScore":score,"stability":five_year_stability(r["yearly"]),
                        "validationScore":mean_roi(totals(r["check"]))})
    pairs={}
    @lru_cache(None)
    def pair(a,b):
        s,parts=structural(models[a]["structure"],models[b]["structure"])
        by_rule={rid:rule_difference(evidence[a][rid],evidence[b][rid]) for rid in rules}
        p=math.fsum(by_rule.values())/len(rules)
        value=pair_originality(s,p)
        pairs[a+":"+b]={"structure":s,"classes":parts,"prediction":p,
                         "ruleDifferences":by_rule,"distance":value,
                         "evidenceDigests":[checksums[a],checksums[b]]}
        return value
    def distance(a,b):return pair(*sorted((a["modelId"],b["modelId"])))
    parents=select_parent_models(entries,lambda e:e["modelId"],lambda e:e["stability"],distance,first_existing=current)
    assert parents["score"][0]["modelId"]==fingerprint(model_structure(records[current]["spec"]))
    assert len({e["modelId"] for rows in parents.values() for e in rows})==9
    selected=[e for rows in parents.values() for e in rows]
    # Selection-stage originality uses only already allocated slots. Report
    # final nine-slot distance separately; it is not a retrospective re-rank.
    for e in selected:
        e["originality"]=min(distance(e,p) for p in selected if p["modelId"]!=e["modelId"])
        e["originalityScore"]=e["researchScore"]*(1+e["originality"])/2
    report={"version":VERSION,"evidenceRun":EVIDENCE_RUN,"evidenceCommit":EVIDENCE_COMMIT,
            "sourceCommit":seed["sourceCommit"],"rawCommit":seed["rawCommit"],"seedDigest":fingerprint(seed),
            "evidenceRuntime":runtime,"evidenceDigests":checksums,"ruleIds":rules,
            "researchYears":list(RESEARCH_YEARS),"raceCount":len(ref),"candidateModels":len(models),
            "incumbentId":current,"parents":parents,"pairEvidence":pairs,
            "heatRounds":dict.fromkeys(HEATS,None),"productionPromoted":False}
    hold()
    write_json(output,report)
    for i,h in enumerate(HEATS):
        print(h,[(role,parents[role][i]["id"],round(parents[role][i]["researchScore"],2)) for role in ROLES],flush=True)

def test():
    a=[[1,2,3,4],[3,2,1]]
    b=[[2,1,4,5],[3,2,1]]
    scalar=sum(race_prediction_difference({"axes":x[:2],"opponents":x[2:]},{"axes":y[:2],"opponents":y[2:]}) for x,y in zip(a,b))/2
    assert math.isclose(rule_difference(encode(a),encode(b)),scalar)
    assert structural({"family":"index"},{"family":"index"})[0]==0
    x={"family":"expanded","config":{"source":"raw","window":22000,"refit":8}}
    y={"family":"expanded","config":{"source":"raw","window":60000,"refit":8}}
    assert 0<structural(x,y)[0]<1 and structural(x,y)==structural(y,x)
    print("PASS exact pair distance and normalized structure classes")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory",type=Path,nargs="?");p.add_argument("output",type=Path,nargs="?");p.add_argument("--test",action="store_true")
    args=p.parse_args()
    if args.test:test()
    else:select(args.directory,args.output)
