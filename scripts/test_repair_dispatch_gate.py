from repair_dispatch_gate import live_gaps,grade_gaps
ok={"success":True,"dates":[]}
assert not live_gaps(ok,ok)
assert live_gaps(ok,{"success":True,"partial":True})
assert live_gaps({"success":True,"dates":[{"error":"failed discovery"}]},ok)
assert live_gaps(ok,{"success":True,"dates":[{"unresolvedRaceIds":["r"]}]})
assert live_gaps(ok,None)
rid="202605010101";entries={rid:("2026-01-01",{})}
assert grade_gaps(entries,{}, {},30000)
assert not grade_gaps(entries,{}, {rid[2:10]:29999},30000)
assert not grade_gaps({rid:("2026-01-01",{"raceGrade":"GI"})},{},{},30000)
print("PASS bounded live/grade gap detection and cooldown")
