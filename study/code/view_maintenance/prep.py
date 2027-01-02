"""prep.py: reads the Mozilla tracker once and stores what the measured runs of PLAN_U1.md need.
Usage: python3 -B prep.py CODE_DIR DATA_DIR OUT.pkl"""
import pickle, random, resource, sys, time
code, data, out = sys.argv[1:4]
sys.path.insert(0, code); sys.path.insert(0, code + "/exp")
import bugs
from run_cost import prepare, statements

t0 = time.time()
H = bugs.load(data, "mozilla")
rows, tx = prepare(H, 20000)                       # table before the last 20,000 transactions, as in run_rival.py
sql = statements(H, rows, 1000, 1)                 # the open previews of CP5-R1 / R5, seed 1
del H
pickle.dump({"rows": rows, "tx": tx[:10000], "sql": sql}, open(out, "wb"), protocol=5)
print("rows", len(rows), "transactions kept", min(len(tx), 10000), "previews", len(sql), "seconds", round(time.time() - t0, 1),
      "peak MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
