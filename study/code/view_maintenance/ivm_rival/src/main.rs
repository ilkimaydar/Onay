//! ivm_rival: the open previews kept by DBSP, an incremental view maintenance engine (PLAN_U1.md).
//!
//! The database is the same SQLite file, with the same triggers and the same log, as the watcher reads. This program
//! applies the recorded changes one by one. After each commit it reads the new log rows, gives them to a DBSP circuit,
//! takes the change of the maintained views and decides which previews hold. Timed: from the commit to that decision.
//!
//! Usage: ivm_rival SPEC.json TX.json DB OUT.json
//!   SPEC mode "old": log of old and new rows, no table inside the engine (selections only)
//!        mode "new": log of new rows, the table is kept inside the engine (an upsert input)
//! Everything runs inside the one worker thread of a DBSP runtime, so that no step pays for a hand-over between
//! threads: the most favourable case for the engine.
use anyhow::{bail, Result};
use dbsp::operator::Min;
use dbsp::utils::{Tup2, Tup3, Tup4};
use dbsp::{operator::Update, typed_batch::IndexedZSetReader, typed_batch::SpineSnapshot, OrdZSet, OutputHandle, RootCircuit, Runtime, Stream};
use rusqlite::{params_from_iter, types::Value as Sql, Connection};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};
use std::time::Instant;

const COLS: [&str; 10] = ["product", "component", "version", "op_sys", "priority", "severity", "status", "resolution", "owner", "title"];
const PRODUCT: usize = 0;
const COMPONENT: usize = 1;
const STATUS: usize = 6;
const OWNER: usize = 8;
const TITLE: usize = 9;

type Row = Vec<String>;

#[derive(Deserialize, Clone)]
struct Preview {
    pid: u32,
    #[serde(default)]
    eq: Vec<(usize, String)>,
    #[serde(default)]
    neq: Vec<(usize, String)>,
    #[serde(default)]
    shown_cols: Vec<usize>,
    #[serde(default)]
    set_vals: Vec<String>,
    #[serde(default)]
    shown: Vec<(u64, Vec<String>)>,
    #[serde(default)]
    t: u8,
    #[serde(default)]
    product: String,
    #[serde(default)]
    component: String,
    #[serde(default)]
    status: String,
    #[serde(default)]
    k: i64,
}

#[derive(Deserialize)]
struct Spec {
    mode: String,
    previews: Vec<Preview>,
    steps: usize,
}

/// (id, row before or none, row after, changed columns)
#[derive(Deserialize)]
struct Tx(u64, Option<Row>, Row, Vec<usize>);

#[derive(Serialize, Default)]
struct Out {
    mode: String,
    previews: usize,
    transactions: usize,
    after_us: Vec<f64>,
    log_us: Vec<f64>,
    write_us: Vec<f64>,
    told: Vec<(usize, u32, bool)>,
    open_ms: f64,
    rss_before_mb: f64,
    rss_open_mb: f64,
    rss_end_mb: f64,
    initial_view_matches: Option<bool>,
    log_rows: usize,
    output_changes: usize,
    sqlite: String,
    empty_step_us: f64,
}

fn rss_mb() -> f64 {
    let s = std::fs::read_to_string("/proc/self/statm").unwrap_or_default();
    let pages: f64 = s.split_whitespace().nth(1).and_then(|x| x.parse().ok()).unwrap_or(0.0);
    pages * 4096.0 / 1e6
}

/// an entry of a view: preview, row key, listed values
type Entry = Tup3<u32, u64, Vec<String>>;

fn matches(p: &Preview, r: &Row) -> bool {
    p.eq.iter().all(|(c, v)| &r[*c] == v) && p.neq.iter().all(|(c, v)| &r[*c] != v)
}

fn entry(p: &Preview, id: u64, r: &Row) -> Entry {
    let mut e: Vec<String> = p.shown_cols.iter().map(|c| r[*c].clone()).collect();
    e.extend(p.set_vals.iter().cloned());
    Tup3(p.pid, id, e)
}

/// the selections of all previews in one operator, as the watcher evaluates them in one query
fn old_circuit(c: &mut RootCircuit, previews: Vec<Preview>) -> Result<(dbsp::ZSetHandle<Tup2<u64, Row>>, OutputHandle<OrdZSet<Entry>>), anyhow::Error> {
    let (s, h) = c.add_input_zset::<Tup2<u64, Row>>();
    let out = s.flat_map(move |Tup2(id, r): &Tup2<u64, Row>| previews.iter().filter(|p| matches(p, r)).map(|p| entry(p, *id, r)).collect::<Vec<_>>());
    Ok((h, out.output()))
}

type Params = dbsp::ZSetHandle<Tup4<u32, String, String, i64>>;
type Rows = dbsp::MapHandle<u64, Row, Row>;

/// selections and the three templates; the rows stay inside the engine
fn new_circuit(c: &mut RootCircuit, previews: Vec<Preview>) -> Result<(Rows, Params, Out_), anyhow::Error> {
    let (rows, hr) = c.add_input_map::<u64, Row, Row, _>(|v, u| *v = u.clone());
    let (params, hp) = c.add_input_zset::<Tup4<u32, String, String, i64>>();
    let sel: Vec<Preview> = previews.iter().filter(|p| p.t == 0).cloned().collect();
    if !sel.is_empty() {
        let out = rows.flat_map(move |(id, r)| sel.iter().filter(|p| matches(p, r)).map(|p| entry(p, *id, r)).collect::<Vec<_>>());
        return Ok((hr, hp, Out_::Step(out.output())));
    }
    // parameters of the templates: (preview, A, B, k), where k = -t for templates 2 and 3
    let which = |t: i64| params.filter(move |p: &Tup4<u32, String, String, i64>| if t == 1 { p.3 >= 0 } else { p.3 == -t });
    // T1: rows of component A and status B whose owner has more than k rows in status B
    let p1 = which(1);
    let p1_sc = p1.map_index(|Tup4(pid, a, b, k)| (Tup2(b.clone(), a.clone()), Tup2(*pid, *k)));
    let rows_sc = rows.map_index(|(id, r)| (Tup2(r[STATUS].clone(), r[COMPONENT].clone()), Tup2(*id, r[OWNER].clone())));
    let cand1 = rows_sc.join_index(&p1_sc, |Tup2(s, _): &Tup2<String, String>, Tup2(id, o): &Tup2<u64, String>, Tup2(pid, k): &Tup2<u32, i64>| {
        Some((Tup3(s.clone(), o.clone(), *k), Tup2(*pid, *id)))
    });
    let counts = rows.map(|(_, r)| Tup2(r[STATUS].clone(), r[OWNER].clone())).weighted_count();
    let by_status = counts.map_index(|(Tup2(s, o), n)| (s.clone(), Tup2(o.clone(), *n)));
    let sk = p1.map(|Tup4(_, _, b, k)| Tup2(b.clone(), *k)).distinct().map_index(|Tup2(s, k)| (s.clone(), *k));
    let over = by_status.join_index(&sk, |s: &String, Tup2(o, n): &Tup2<String, i64>, k: &i64| (n > k).then(|| (Tup3(s.clone(), o.clone(), *k), ())));
    let out1: Stream<RootCircuit, OrdZSet<Entry>> = cand1.join(&over, |_, Tup2(pid, id): &Tup2<u32, u64>, _| Tup3(*pid, *id, Vec::<String>::new()));
    // T2: all rows of product A with an equal title but the one with the smallest number
    let p2 = which(2).map_index(|Tup4(pid, a, _, _)| (a.clone(), *pid));
    let prods = which(2).map(|Tup4(_, a, _, _)| a.clone()).distinct().map_index(|a| (a.clone(), ()));
    let rows_p = rows.map_index(|(id, r)| (r[PRODUCT].clone(), Tup2(r[TITLE].clone(), *id)));
    let in_p = rows_p.join_index(&prods, |p: &String, Tup2(t, id): &Tup2<String, u64>, _: &()| Some((Tup2(p.clone(), t.clone()), *id)));
    let mins = in_p.aggregate(Min);
    let dups = in_p.join_index(&mins, |k: &Tup2<String, String>, id: &u64, m: &u64| (id != m).then(|| (k.0.clone(), *id)));
    let out2: Stream<RootCircuit, OrdZSet<Entry>> = dups.join(&p2, |_, id: &u64, pid: &u32| Tup3(*pid, *id, Vec::<String>::new()));
    // T3: rows of product A and status B with a number below the average number of that group
    let p3 = which(3).map_index(|Tup4(pid, a, b, _)| (Tup2(a.clone(), b.clone()), *pid));
    let groups = which(3).map(|Tup4(_, a, b, _)| Tup2(a.clone(), b.clone())).distinct().map_index(|g| (g.clone(), ()));
    let rows_ps = rows.map_index(|(id, r)| (Tup2(r[PRODUCT].clone(), r[STATUS].clone()), *id));
    let in_g = rows_ps.join_index(&groups, |g: &Tup2<String, String>, id: &u64, _: &()| Some((g.clone(), *id)));
    let sum = in_g.aggregate_linear(|id: &u64| *id as i64);
    let cnt = in_g.weighted_count();
    let avg = sum.join_index(&cnt, |g: &Tup2<String, String>, s: &i64, n: &i64| Some((g.clone(), Tup2(*s, *n))));
    let older = in_g.join_index(&avg, |g: &Tup2<String, String>, id: &u64, Tup2(s, n): &Tup2<i64, i64>| ((*id as i64) * n < *s).then(|| (g.clone(), *id)));
    let out3: Stream<RootCircuit, OrdZSet<Entry>> = older.join(&p3, |_, id: &u64, pid: &u32| Tup3(*pid, *id, Vec::<String>::new()));
    Ok((hr, hp, Out_::Whole(out1.plus(&out2).plus(&out3).accumulate_output())))
}

/// The templates (joins and aggregates) may give the change of one transaction in several pieces, which `output`
/// does not all keep: their circuit needs the accumulated output. The selections give theirs in one piece.
enum Out_ {
    Step(OutputHandle<OrdZSet<Entry>>),
    Whole(OutputHandle<SpineSnapshot<OrdZSet<Entry>>>),
}

struct Views {
    diff: HashMap<(u32, u64, Vec<String>), i64>, // view now minus view as shown
    count: BTreeMap<u32, i64>,                  // number of entries that differ, by preview
    holds: BTreeMap<u32, bool>,
}

impl Views {
    fn add(&mut self, pid: u32, id: u64, e: Vec<String>, w: i64) {
        use std::collections::hash_map::Entry as H;
        match self.diff.entry((pid, id, e)) {
            H::Vacant(v) => {
                if w != 0 {
                    v.insert(w);
                    *self.count.entry(pid).or_insert(0) += 1;
                }
            }
            H::Occupied(mut o) => {
                *o.get_mut() += w;
                if *o.get() == 0 {
                    o.remove();
                    *self.count.entry(pid).or_insert(0) -= 1;
                }
            }
        }
    }

    fn take(&mut self, h: &Out_, touched: &mut Vec<u32>) -> usize {
        let mut n = 0;
        let delta = match h {
            Out_::Step(h) => h.consolidate(),
            Out_::Whole(h) => h.concat().consolidate(),
        };
        for (e, _, w) in delta.iter() {
            let Tup3(pid, id, vals) = e;
            self.add(pid, id, vals, w);
            touched.push(pid);
            n += 1;
        }
        n
    }
}

fn db_write(db: &Connection, tx: &Tx) -> Result<()> {
    let Tx(id, before, after, changed) = tx;
    db.prepare_cached("BEGIN IMMEDIATE")?.execute([])?;
    match before {
        None => {
            let mut v: Vec<Sql> = vec![Sql::Integer(*id as i64)];
            v.extend(after.iter().map(|x| Sql::Text(x.clone())));
            db.prepare_cached("INSERT INTO bug VALUES (?,?,?,?,?,?,?,?,?,?,?)")?.execute(params_from_iter(v))?;
        }
        Some(_) => {
            let q = format!("UPDATE bug SET {} WHERE id = ?", changed.iter().map(|c| format!("{} = ?", COLS[*c])).collect::<Vec<_>>().join(", "));
            let mut v: Vec<Sql> = changed.iter().map(|c| Sql::Text(after[*c].clone())).collect();
            v.push(Sql::Integer(*id as i64));
            db.prepare_cached(&q)?.execute(params_from_iter(v))?;
        }
    }
    db.prepare_cached("COMMIT")?.execute([])?;
    Ok(())
}

/// the log rows after a position: (seq, key, new row or none, old row or none)
fn db_log(db: &Connection, after: i64) -> Result<Vec<(i64, u64, Option<Row>, Option<Row>)>> {
    let mut q = db.prepare_cached("SELECT * FROM _log_bug WHERE seq > ?1 ORDER BY seq")?;
    let mut rows = q.query([after])?;
    let mut out = Vec::new();
    // columns: seq, _key, _new, id, 10 values, _old, old_id, 10 old values
    let text = |r: &rusqlite::Row, i: usize| -> rusqlite::Result<String> { Ok(r.get::<_, Option<String>>(i)?.unwrap_or_default()) };
    while let Some(r) = rows.next()? {
        let seq: i64 = r.get(0)?;
        let key: i64 = r.get(1)?;
        let has_new: i64 = r.get(2)?;
        let new = if has_new != 0 { Some((4..14).map(|i| text(r, i)).collect::<rusqlite::Result<Row>>()?) } else { None };
        let has_old: i64 = r.get(14)?;
        let old = if has_old != 0 { Some((16..26).map(|i| text(r, i)).collect::<rusqlite::Result<Row>>()?) } else { None };
        out.push((seq, key as u64, new, old));
    }
    Ok(out)
}

fn replay(a: Vec<String>) -> Result<()> {
    if a.len() != 5 {
        bail!("usage: ivm_rival SPEC.json TX.json DB OUT.json");
    }
    let spec: Spec = serde_json::from_slice(&std::fs::read(&a[1])?)?;
    let tx: Vec<Tx> = serde_json::from_slice(&std::fs::read(&a[2])?)?;
    let steps = spec.steps.min(tx.len());
    let db = Connection::open(&a[3])?;
    db.query_row("PRAGMA journal_mode=WAL", [], |_| Ok(()))?;
    db.execute_batch("PRAGMA synchronous=NORMAL; PRAGMA cache_size=-200000;")?;
    db.set_prepared_statement_cache_capacity(256);
    // as run_cost.py: one read of all rows fills the page cache
    let _: i64 = db.query_row("SELECT SUM(LENGTH(title)) FROM bug", [], |r| r.get(0))?;
    let mut pos: i64 = db.query_row("SELECT COALESCE(MAX(seq), 0) FROM _log_bug", [], |r| r.get(0))?;
    let mut out = Out { mode: spec.mode.clone(), previews: spec.previews.len(), transactions: steps, sqlite: rusqlite::version().to_string(), ..Default::default() };
    let mut views = Views { diff: HashMap::new(), count: BTreeMap::new(), holds: BTreeMap::new() };
    for p in &spec.previews {
        views.holds.insert(p.pid, true);
    }
    let previews = spec.previews.clone();
    out.rss_before_mb = rss_mb();

    enum C {
        Old(dbsp::ZSetHandle<Tup2<u64, Row>>),
        New(Rows),
    }
    let t0 = Instant::now();
    let (circuit, input, output) = match spec.mode.as_str() {
        "old" => {
            let (c, (h, o)) = RootCircuit::build(move |c| old_circuit(c, previews))?;
            (c, C::Old(h), Out_::Step(o))
        }
        "new" => {
            let (c, (mut hr, hp, o)) = RootCircuit::build(move |c| new_circuit(c, previews))?;
            for p in spec.previews.iter().filter(|p| p.t > 0) {
                let (a, b) = match p.t {
                    1 => (p.component.clone(), p.status.clone()),
                    2 => (p.product.clone(), String::new()),
                    _ => (p.product.clone(), p.status.clone()),
                };
                hp.push(Tup4(p.pid, a, b, if p.t == 1 { p.k } else { -(p.t as i64) }), 1);
            }
            let mut q = db.prepare("SELECT * FROM bug")?;
            let mut rows = q.query([])?;
            // loaded in parts of 100,000 rows, so that the table is not held twice while it is read
            let mut batch = Vec::new();
            let mut touched = Vec::new();
            loop {
                let next = rows.next()?;
                let end = next.is_none();
                if let Some(r) = next {
                    let id: i64 = r.get(0)?;
                    let row = (1..11).map(|i| Ok(r.get::<_, Option<String>>(i)?.unwrap_or_default())).collect::<rusqlite::Result<Row>>()?;
                    batch.push(Tup2(id as u64, Update::Insert(row)));
                }
                if batch.len() >= 100_000 || (end && !batch.is_empty()) {
                    hr.append(&mut batch);
                    c.transaction()?;
                    views.take(&o, &mut touched);
                    batch = Vec::new();
                }
                if end {
                    break;
                }
            }
            // the views as they are now against the views as they were shown by the database
            for p in &spec.previews {
                for (id, e) in &p.shown {
                    views.add(p.pid, *id, e.clone(), -1);
                }
            }
            let ok = views.diff.is_empty();
            out.initial_view_matches = Some(ok);
            if !ok {
                for ((pid, id, e), w) in views.diff.iter().take(5) {
                    eprintln!("initial difference: preview {pid} row {id} {e:?} weight {w}");
                }
                eprintln!("initial differences: {}", views.diff.len());
            }
            (c, C::New(hr), o)
        }
        m => bail!("unknown mode {m}"),
    };
    out.open_ms = t0.elapsed().as_secs_f64() * 1e3;
    out.rss_open_mb = rss_mb();

    let mut input = input;
    for (k, t) in tx.iter().take(steps).enumerate() {
        let x = Instant::now();
        db_write(&db, t)?;
        let y = Instant::now();
        let log = db_log(&db, pos)?;
        let y2 = Instant::now();
        let mut touched = Vec::new();
        if let Some(last) = log.last() {
            pos = last.0;
        }
        out.log_rows += log.len();
        match &mut input {
            C::Old(h) => {
                for (_, id, new, old) in log {
                    if let Some(r) = old {
                        h.push(Tup2(id, r), -1);
                    }
                    if let Some(r) = new {
                        h.push(Tup2(id, r), 1);
                    }
                }
            }
            C::New(h) => {
                for (_, id, new, _) in log {
                    h.push(id, match new {
                        Some(r) => Update::Insert(r),
                        None => Update::Delete,
                    });
                }
            }
        }
        circuit.transaction()?;
        out.output_changes += views.take(&output, &mut touched);
        touched.sort_unstable();
        touched.dedup();
        for pid in touched {
            let holds = views.count.get(&pid).copied().unwrap_or(0) == 0;
            let was = views.holds.insert(pid, holds).unwrap_or(true);
            if was != holds {
                out.told.push((k, pid, holds));
            }
        }
        let z = Instant::now();
        out.write_us.push((y - x).as_secs_f64() * 1e6);
        out.log_us.push((y2 - y).as_secs_f64() * 1e6);
        out.after_us.push((z - y).as_secs_f64() * 1e6);
    }
    out.rss_end_mb = rss_mb();
    // what a step of this circuit costs when nothing has changed
    let mut empty = Vec::new();
    for _ in 0..101 {
        let e = Instant::now();
        circuit.transaction()?;
        empty.push(e.elapsed().as_secs_f64() * 1e6);
    }
    empty.sort_by(|a, b| a.total_cmp(b));
    out.empty_step_us = empty[50];
    std::fs::write(&a[4], serde_json::to_vec(&out)?)?;
    Ok(())
}

fn main() -> Result<()> {
    let a: Vec<String> = std::env::args().collect();
    let runtime = Runtime::run(1, move |_parker| {
        if let Err(e) = replay(a.clone()) {
            panic!("{e:?}");
        }
    })?;
    if runtime.join().is_err() {
        bail!("the worker failed");
    }
    Ok(())
}
