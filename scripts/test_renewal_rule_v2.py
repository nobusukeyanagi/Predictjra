"""Isolated contract tests; no production state changes."""
import random
import unittest
from core.renewal_rule_policy import (DEFAULT, canonical_rule, rule_id, mutate, explore,
    structural_difference, model_originality, sample_races, theory_number, select_parents,
    generate_bank, ROLES, RESEARCH_YEARS)
from core.renewal_shared_v2 import evaluate_shared
from core.renewal_rules import evaluate_portable

class RuleV2Tests(unittest.TestCase):
    def test_numbering(self):
        self.assertEqual(sorted(theory_number(g,m,r) for g in range(3) for m in range(3) for r in range(12)),list(range(1,109)))
        self.assertEqual(theory_number(0,2,0),3)
        self.assertEqual(theory_number(1,0,0),37)

    def test_sample(self):
        coverage={str(y):[str(y)+str(i) for i in range(100)] for y in RESEARCH_YEARS}
        coverage["2025"]=["judgment"]
        s=sample_races(coverage)
        self.assertEqual(set(s),{str(y) for y in RESEARCH_YEARS})
        self.assertTrue(all(len(x)==10 for x in s.values()))
        self.assertEqual(s,sample_races({y:list(reversed(x)) for y,x in coverage.items()}))

    def test_mutation(self):
        rng=random.Random(41)
        for _ in range(30):
            p=explore(rng)
            a=mutate(p,rng,"improve")
            b=mutate(p,rng,"deepen")
            self.assertEqual(sum(p[k]!=a[k] for k in ("formula","selection","combination")),0)
            self.assertTrue(1<=sum(p[k]!=b[k] for k in ("formula","selection","combination"))<=2)
        self.assertAlmostEqual(model_originality(1,0),.2)
        self.assertAlmostEqual(model_originality(0,1),.8)
        self.assertEqual(structural_difference(DEFAULT,DEFAULT),0)

    def test_legacy_portable_replay(self):
        rng=random.Random(8)
        for n in (5,9,18):
            for _ in range(10):
                vectors=[[rng.random() for i in range(n)] for j in range(3)]
                rules=[{"winWeight":x,"winCap":c,"triCap":t} for x,c,t in [(0.,None,None),(.5,20.,2000.),(1.,12.,None)]]
                args=(list(range(n,0,-1)),*vectors,2)
                old=evaluate_portable(*args,rules);new=evaluate_shared(*args,rules)
                # Pure trifecta ties may swap main/second. All six tickets
                # remain the same; a v2 tie uses win EV then horse number.
                self.assertEqual(set(old[0]["axes"]),set(new[0]["axes"]))
                self.assertEqual(set(old[0]["opponents"]),set(new[0]["opponents"]))
                self.assertEqual(old[1:],new[1:])
                self.assertEqual(new,evaluate_shared(list(reversed(args[0])),*[list(reversed(v)) for v in vectors],2,rules))
                for p in evaluate_shared(*args,[explore(rng) for i in range(12)]):
                    self.assertEqual(len(set(p["axes"]+p["opponents"])),4)

    def test_pure_trifecta_axis_symmetry(self):
        from core.renewal_rules import _normalized
        rng=random.Random(923)
        for _ in range(100):
            n=9;horses=list(range(1,n+1));w,t,m=[[rng.random() for i in horses] for j in range(3)]
            rule={**DEFAULT,"winWeight":0.,"winCap":20.,"triCap":2000.}
            pick=evaluate_shared(horses,w,t,m,3,[rule])[0]
            import numpy as np
            merit=np.round(_normalized(w,n)*np.minimum(1/np.maximum(_normalized(m,n),1e-8),20.),10)
            a,b=pick["axes"]
            self.assertGreaterEqual((merit[a-1],-a),(merit[b-1],-b))

    def test_batched_predictions(self):
        rng=random.Random(104)
        for n in (5,9,18):
            for _ in range(8):
                vectors=[[rng.random() for i in range(n)] for j in range(3)]
                rules=[{**DEFAULT,"winWeight":w} for w in (0.,.5,1.)]
                rules += [explore(rng) for i in range(6)]
                r=explore(rng)
                rules += [{**r,"winWeight":w} for w in (0.,.5,1.)]
                args=(list(range(n,0,-1)),*vectors,2)
                self.assertEqual(evaluate_shared(*args,rules),[evaluate_shared(*args,[r])[0] for r in rules])

    def test_sample_duplicate_shortcut(self):
        parents={r:{**DEFAULT,"winWeight":w} for r,w in zip(ROLES,(.1,.5,.9))}
        prior={**DEFAULT,"winWeight":.333}
        calls=[]
        def d(a,b,stage):
            calls.append((rule_id(a),rule_id(b),stage))
            return .3 if rule_id(a)!=rule_id(b) else 0.
        generate_bank(247,parents,[prior],d)
        self.assertTrue(any(b==rule_id(prior) and stage=="sample" for a,b,stage in calls))
        self.assertFalse(any(b==rule_id(prior) and stage=="full" for a,b,stage in calls))

    def test_legacy_mutation(self):
        from core.renewal_legacy_rules import KIND
        r={"kind":"index-policy","policy":{"edge":.2,"place":.35,"delta":0,"minWinRatio":.45}}
        wrapped=canonical_rule(r)
        self.assertEqual(wrapped["kind"],KIND)
        self.assertEqual(rule_id(r),rule_id(wrapped))
        rng=random.Random(5)
        for _ in range(30):
            changed=mutate(wrapped,rng,"improve")
            self.assertEqual(changed["legacy"]["policy"]["delta"],0)
            self.assertNotEqual(rule_id(wrapped),rule_id(changed))
        self.assertEqual(structural_difference(wrapped,wrapped),0)
        self.assertEqual(structural_difference(wrapped,DEFAULT),1.)

    def test_layout(self):
        from core.renewal_rule_round_v2 import build_layout
        from core.renewal_generation import model_id
        from core.renewal_layout import GROUPS
        parents={r:{**DEFAULT,"winWeight":w} for r,w in zip(ROLES,(.1,.5,.9))}
        bank=generate_bank(247,parents,[],lambda a,b,stage:.3 if rule_id(a)!=rule_id(b) else 0.)
        models=[]
        for i,g in enumerate(GROUPS):
            for j,r in enumerate(ROLES):
                m={"structure":{"family":"index","test":i*3+j},"spec":{}}
                models.append({"group":g,"role":r,"model":m,"modelIdentity":model_id(m)})
        layout=build_layout(247,models,bank)
        self.assertEqual(layout["theoryCount"],108)
        for m in layout["models"]:
            self.assertEqual([t["ruleId"] for t in m["theories"]],[r["id"] for r in bank])
        self.assertEqual(sorted(t["number"] for m in layout["models"] for t in m["theories"]),list(range(1,109)))

    def test_bank_and_selection(self):
        parents={r:{**DEFAULT,"winWeight":w} for r,w in zip(ROLES,(.1,.5,.9))}
        # Synthetic oracle tests generation policy, not real race outcomes.
        def d(a,b,stage):return .3 if rule_id(a)!=rule_id(b) else 0.
        bank=generate_bank(247,parents,[],d)
        self.assertEqual(bank,generate_bank(247,parents,[],d))
        self.assertEqual(len(bank),12)
        self.assertEqual([x["group"] for x in bank],["maintain"]*3+["improve"]*3+["deepen"]*3+["explore"]*3)
        def year(score):return {"win":score,"tri":score,"winStake":100,"triStake":100}
        rows={x["id"]:{str(m):{str(y):year(80+i) for y in RESEARCH_YEARS} for m in range(9)} for i,x in enumerate(bank)}
        result=select_parents(bank,rows,{},lambda a,b:d(a,b,"full"))
        self.assertEqual(result["parentIds"]["score"],bank[-1]["id"])
        self.assertEqual(len(set(result["parentIds"].values())),3)
        with self.assertRaises(ValueError):generate_bank(247,parents,[],lambda a,b,stage:0.)

if __name__=="__main__":unittest.main()
