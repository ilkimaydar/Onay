"""common.py: small things that several programs use"""
import traceback


def literal(x):
    """a value as it stands in a statement"""
    if isinstance(x, list): return "ARRAY[" + ", ".join(map(literal, x)) + "]" if x else "'{}'"
    return "NULL" if x is None else "'" + x.replace("'", "''") + "'" if isinstance(x, str) else str(x)


def ordered(rows): return sorted(rows, key=repr)


def attempt(f, name, bad, clean):
    """one measurement. If it stops with an error, the error is kept in bad under this name, the server is cleaned up, and everything else goes on. What has failed twice is left out from then on. Without clean the error goes to the caller"""
    if len(bad.get(name, ())) > 1: return None
    try: return f()
    except Exception:
        if clean is None: raise
        e = traceback.format_exc()[-2500:]
    bad.setdefault(name, []).append(e); print("FAILED:", name, "|", e.strip().splitlines()[-1], flush=True); print(e, flush=True); clean(); return None
