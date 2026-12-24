import json, os, sys
d = sys.argv[1]; r = {}
for t, f in (("windows", "windows.json"), ("eclipse", "bugs_eclipse.json"), ("mozilla", "bugs_mozilla.json")):
    if os.path.exists(os.path.join(d, f)): r[t] = json.load(open(os.path.join(d, f)))
json.dump(r, open(d + "/result.json", "w")); print("joined", list(r), len(json.dumps(r)), "bytes")
