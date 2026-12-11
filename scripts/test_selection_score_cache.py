"""Actual cached/uncached research parity on a deterministic synthetic year."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from core.selection_score_cache import cache_key, load_scores, save_scores, cache_directory
import continuous_lab as lab
import gzip
import json

race={"raceId":"fixture","horseCount":5,"prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},"danger":[4],
      "status":"hit","result":{"places":[[1],[2],[3]],"winPayouts":[{"horses":[1],"payout":300}],
      "trifectas":[{"horses":[1,2,3],"payout":1200}]},
      "modelMeta":{"indexDetail":{"horses":[{"no":i,"recent":["50/60/70"],"total":80-i,"rank":i,"expectedPopularity":i} for i in range(1,6)]}}}
days=[]
for date in ("2022-01-01","2022-01-02"):
    r=deepcopy(race);r["raceId"]+=date
    days.append({"date":date,"races":[r]})
families=("index",)
runtime={"version":1,"code":"fixture"}
spec=lab.fixed_grid(0)[0]
plan={"specs":{"candidate":spec},"researchManifest":{"runtime":runtime}}
expected=[(d["date"],d["races"][0]["raceId"]) for d in days]
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    s={"round":166,"sourceCommit":"fixture"}
    with patch.object(lab,"ROOT",root),patch.object(lab,"STORE",root/"store"),patch.object(lab,"read_year",return_value=deepcopy(days)),patch.dict("os.environ",{"GITHUB_OUTPUT":""}):
        lab.evaluate(s,plan,2022)
        first=lab.load(lab.round_dir(s)/"2022.json")
        key=cache_key(days,2022,families,runtime,lab.MIN_TRAIN,lab.REFIT_DATES)
        cache=cache_directory(root)
        assert load_scores(cache,key,expected,families) is not None
        with patch.object(lab,"walk_forward_scores",side_effect=AssertionError("cache hit retrained")):
            lab.evaluate({**s,"round":167},plan,2022)
        assert lab.load(lab.round_dir({**s,"round":167})/"2022.json")==first
        assert load_scores(cache,key,expected[::-1],families) is None
        assert load_scores(cache,key,expected,("market",)) is None
        corrected=deepcopy(days);corrected[0]["races"][0]["result"]["winPayouts"][0]["payout"]=400
        assert cache_key(corrected,2022,families,runtime,lab.MIN_TRAIN,lab.REFIT_DATES)!=key
        assert cache_key(days,2022,families,{"code":"changed"},lab.MIN_TRAIN,lab.REFIT_DATES)!=key
        (cache/(key+".json.gz")).write_bytes(b"corrupt")
        assert load_scores(cache,key,expected,families) is None
        lab.evaluate({**s,"round":168},plan,2022)
        assert lab.load(lab.round_dir({**s,"round":168})/"2022.json")==first
        # A valid digest must still not permit outcome-labelled scores.
        rows=load_scores(cache,key,expected,families)
        rows[0]["scores"]["index"][0]["is_winner"]=1
        assert save_scores(cache,key,rows)
        assert load_scores(cache,key,expected,families) is None
print("PASS exact cached/uncached annual totals and fingerprints, invalidation, corruption and label guards")
