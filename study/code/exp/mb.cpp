// mb.cpp: which voted edits of MusicBrainz were overtaken by other changes before the vote was over? (PLAN.md, Section 1)
// Reads the unpacked tar of mbdump-edit from stdin, once, and writes sums only (no editor, no name leaves the program).
//   g++ -O2 -std=c++17 -o mb mb.cpp ;  lbzip2 -dc mbdump-edit.tar.bz2 | ./mb OUTDIR 2011-06-01 2026-12-01 [SECONDS [BYTES]]
// With a limit (seconds of reading, or bytes of the unpacked archive) it stops there and counts the part that it has seen completely. The table of
// the changes lies in stretches of rising edit numbers. The longest stretch of edits in which at most one change row in 10,000 is missing gives the
// part: proposals decided before its last edit was opened and opened at least 15 days after its first one (no later limit if it starts with the
// first edit). A change that was applied before the end had been opened before the end; a proposal stays open for at most 14 days, so 15 days after
// the start no older edit is open any more. "missing_before_horizon" counts the exceptions.
// Tables used: edit, edit_data, vote (order in the archive: edit before edit_data before vote; checked).
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <map>
#include <string>
#include <string_view>
#include <vector>
using namespace std;
typedef string_view sv;

// ---------- input: a tar stream
static char *buf; static const size_t CAP = 1 << 26; static size_t pos_ = 0, len_ = 0; static uint64_t total = 0;
static bool cut_ = false; static const char *why_ = "nothing, read to the end"; static double end_ = 0; static uint64_t cap_ = 0;
static double clock_() { return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count(); }
static void cut(const char *w) { cut_ = true; why_ = w; }
static bool more() {                                          // keeps the unread rest and reads on
  if (cut_) return false;
  if (end_ > 0 && clock_() > end_) { cut("the time limit"); return false; }
  if (cap_ && total >= cap_) { cut("the size limit"); return false; }
  if (pos_ > 0) { memmove(buf, buf + pos_, len_ - pos_); len_ -= pos_; pos_ = 0; }
  if (len_ == CAP) { fprintf(stderr, "line too long\n"); exit(3); }
  size_t n = fread(buf + len_, 1, cap_ ? min<uint64_t>(CAP - len_, cap_ - total) : CAP - len_, stdin); len_ += n; total += n; return n > 0;
}
static bool need(size_t n) { while (len_ - pos_ < n) if (!more()) return false; return true; }
static void skip(uint64_t n) { while (n) { if (pos_ == len_ && !more()) { if (!cut_) cut("the end of the download"); return; } uint64_t k = min<uint64_t>(n, len_ - pos_); pos_ += k; n -= k; } }
static uint64_t tarnum(const char *p, int n) {
  if ((unsigned char)p[0] & 0x80) { uint64_t v = (unsigned char)p[0] & 0x7f; for (int i = 1; i < n; i++) v = v << 8 | (unsigned char)p[i]; return v; }
  uint64_t v = 0; for (int i = 0; i < n && p[i]; i++) if (p[i] >= '0' && p[i] <= '7') v = v * 8 + (p[i] - '0'); return v;
}
template <class F> static uint64_t lines(uint64_t size, F f) {  // calls f(line) for each line of one table
  uint64_t n = 0;
  while (size) {
    size_t from = pos_; char *e = nullptr;
    while (true) {
      e = (char *)memchr(buf + from, '\n', min<uint64_t>(len_ - from, size - (from - pos_)));
      if (e) break;
      if (len_ - pos_ >= size) break;                          // last line without an end
      size_t off = len_ - pos_; if (!more()) { if (!cut_) cut("the end of the download"); return n; } from = pos_ + off;
    }
    size_t l = e ? e - (buf + pos_) : size; f(sv(buf + pos_, l)); n++;
    size_t u = e ? l + 1 : l; pos_ += u; size -= u;
  }
  return n;
}
static int split(sv l, sv *f, int m) { int n = 0; size_t a = 0; while (n < m) { size_t b = l.find('\t', a); if (b == sv::npos) { f[n++] = l.substr(a); break; } f[n++] = l.substr(a, b - a); a = b + 1; } return n; }
static int64_t num(sv s) { int64_t v = 0; bool g = false; for (char c : s) { if (c == '-') g = true; else if (c >= '0' && c <= '9') v = v * 10 + (c - '0'); else break; } return g ? -v : v; }
static double when(sv s) {                                    // 2011-05-16 14:57:06.530063+00
  if (s.size() < 19 || s[0] == '\\') return -1;
  int y = num(s.substr(0, 4)), m = num(s.substr(5, 2)), d = num(s.substr(8, 2)); y -= m <= 2; int era = y / 400, yoe = y - era * 400, doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  int64_t days = era * 146097LL + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468;
  double t = days * 86400.0 + num(s.substr(11, 2)) * 3600 + num(s.substr(14, 2)) * 60 + num(s.substr(17, 2));
  size_t p = 19; if (p < s.size() && s[p] == '.') { double f = 0.1; for (p++; p < s.size() && s[p] >= '0' && s[p] <= '9'; p++, f /= 10) t += (s[p] - '0') * f; }
  if (p < s.size() && (s[p] == '+' || s[p] == '-')) t -= (s[p] == '-' ? -1 : 1) * num(s.substr(p + 1, 2)) * 3600.0;
  return t;
}

// ---------- JSON: just enough to find members and to compare values
struct J { const char *p, *e; };
static void ws(J &j) { while (j.p < j.e && (*j.p == ' ' || *j.p == '\t')) j.p++; }
static sv str(J &j) { const char *a = ++j.p; while (j.p < j.e && *j.p != '"') j.p += *j.p == '\\' ? 2 : 1; sv s(a, j.p - a); j.p++; return s; }
static sv raw(J &j) {                                          // the text of one value
  ws(j); const char *a = j.p;
  if (*j.p == '"') { str(j); return sv(a, j.p - a); }
  if (*j.p == '{' || *j.p == '[') { int d = 0; do { if (*j.p == '"') { str(j); continue; } if (*j.p == '{' || *j.p == '[') d++; if (*j.p == '}' || *j.p == ']') d--; j.p++; } while (d && j.p < j.e); return sv(a, j.p - a); }
  while (j.p < j.e && *j.p != ',' && *j.p != '}' && *j.p != ']') j.p++;
  sv s(a, j.p - a); while (!s.empty() && s.back() == ' ') s.remove_suffix(1); return s;
}
template <class F> static void members(sv o, F f) { if (o.size() < 2 || o[0] != '{') return; J j{o.data() + 1, o.data() + o.size()}; while (true) { ws(j); if (j.p >= j.e || *j.p != '"') break; sv k = str(j); ws(j); j.p++; f(k, raw(j)); ws(j); if (j.p < j.e && *j.p == ',') j.p++; else break; } }
template <class F> static void items(sv o, F f) { if (o.size() < 2 || o[0] != '[') return; J j{o.data() + 1, o.data() + o.size()}; while (true) { ws(j); if (j.p >= j.e || *j.p == ']') break; f(raw(j)); ws(j); if (j.p < j.e && *j.p == ',') j.p++; else break; } }
static sv get(sv o, sv key) { sv r; members(o, [&](sv k, sv v) { if (k == key) r = v; }); return r; }
static sv bare(sv v) { return v.size() >= 2 && v[0] == '"' ? v.substr(1, v.size() - 2) : v; }
static void norm(sv v, string &o) {                            // equal values get equal texts: "3" and 3, null and "" and a missing member, true and 1
  if (v.empty() || v == "null") return;
  if (v[0] == '{') { o += '{'; members(v, [&](sv k, sv x) { string t; norm(x, t); if (!t.empty()) { o += k; o += ':'; o += t; o += ';'; } }); if (o.back() == '{') o.pop_back(); else o += '}'; return; }
  if (v[0] == '[') { size_t a = o.size(); o += '['; items(v, [&](sv x) { norm(x, o); o += ';'; }); if (o.size() == a + 1) o.pop_back(); else o += ']'; return; }
  if (v == "true") { o += '1'; return; }
  if (v == "false") { o += '0'; return; }
  o += bare(v);
}
static void credit(sv v, string &o) {                          // artist credit: artist number, credited name, joining words (as the site compares it)
  if (v.empty() || v == "null") return;
  sv n = v[0] == '{' ? get(v, "names") : v;
  if (n.empty() || n[0] != '[') { norm(v, o); return; }
  items(n, [&](sv x) { if (x[0] != '{') { o += bare(x); o += '|'; return; } o += bare(get(get(x, "artist"), "id")); o += '|'; o += bare(get(x, "name")); o += '|'; sv jp = get(x, "join_phrase"); if (jp != "null") o += bare(jp); o += '|'; });
}
static uint64_t h64(sv s) { uint64_t h = 1469598103934665603ULL; for (unsigned char c : s) { h ^= c; h *= 1099511628211ULL; } h ^= h >> 32; h *= 0x9E3779B97F4A7C15ULL; return h ^ h >> 29; }

// ---------- edit types: class of entity and kind (1 edit, 2 merge, 3 delete)
struct Ty { int cls, kind; };
// classes 0..10: "artist", "label", "release group", "release", "work", "place", "recording", "area", "instrument", "series", "event"
static const int EDIT_[] = {2, 11, 21, 32, 42, 62, 72, 82, 132, 141, 151}, MERGE_[] = {4, 14, 24, 311, 44, 64, 74, 84, 134, 143, 153}, DEL_[] = {3, 13, 23, 310, 43, 63, 73, 83, 133, 142, 152};
static Ty ty[4096];
#pragma pack(push, 2)
struct Ed { double open, close; int32_t id, who; int16_t type; int8_t status, automatic; };
static vector<Ed> ed; static vector<uint8_t> want;
struct Ch { double t; uint64_t val; int32_t e, ent; int8_t cls; uint8_t prop; };            // prop 255: the entity vanishes
struct Pr { uint64_t old_, new_; int32_t e, ent; int8_t cls; uint8_t prop; };                 // one column of a proposal
static vector<Ch> ch; static vector<Pr> pr; static map<string, int, less<>> props; static vector<string> pname;
struct Vo { double t; int32_t e; }; static vector<Vo> vo;
#pragma pack(pop)
template <class V> static void room(V &v) { if (v.size() == v.capacity()) v.reserve(v.size() + v.size() / 4 + 100000); }     // grows by a quarter, to save memory
static int find(int32_t id) { auto it = lower_bound(ed.begin(), ed.end(), id, [](const Ed &a, int32_t b) { return a.id < b; }); return it != ed.end() && it->id == id ? it - ed.begin() : -1; }
static int prop(sv k) { auto it = props.find(k); if (it != props.end()) return it->second; int n = pname.size(); if (n >= 250) return 250; props.emplace(string(k), n); pname.push_back(string(k)); return n; }

int main(int c, char **a) {
  if (c < 4) { fprintf(stderr, "usage: mb OUT FROM TO\n"); return 2; }
  string out = a[1]; double from = when(string(a[2]) + " 00:00:00+00"), to = when(string(a[3]) + " 00:00:00+00");
  if (c > 4 && atof(a[4]) > 0) end_ = clock_() + atof(a[4]);
  if (c > 5) cap_ = strtoull(a[5], nullptr, 10);
  buf = (char *)malloc(CAP); for (int i = 0; i < 11; i++) { ty[EDIT_[i]] = {i, 1}; ty[MERGE_[i]] = {i, 2}; ty[DEL_[i]] = {i, 3}; }
  bool gotEdit = false, gotData = false, gotVote = false, dataCut = false; vector<uint8_t> seen;
  auto rel = [&](const Ed &E) { Ty T = ty[E.type]; return pair<bool, bool>(!E.automatic && T.kind == 1 && E.open >= from && E.close > 0 && E.close < to && E.status != 1, E.status == 2 && E.close >= from); }; uint64_t nedit = 0, ndata = 0, nvote = 0, bad = 0, badvote = 0; FILE *lg = fopen((out + "/tables.txt").c_str(), "w");
  string paxpath; uint64_t paxsize = 0; bool pax = false; string dec, t1; map<pair<int, int>, uint64_t> all;   // (type, status) of all edits
  while (need(512)) {
    char h[512]; memcpy(h, buf + pos_, 512); pos_ += 512; if (!h[0]) break;
    string name(h, strnlen(h, 100)); if (!memcmp(h + 257, "ustar\0", 6) && h[345]) name = string(h + 345, strnlen(h + 345, 155)) + "/" + name;
    uint64_t size = tarnum(h + 124, 12), pad; char f = h[156];
    if (f == 'x' || f == 'g' || f == 'L') {
      pad = (512 - size % 512) % 512; if (!need(size + pad)) return 3; string r(buf + pos_, size); pos_ += size + pad;
      if (f == 'L') { paxpath = r.c_str(); continue; }
      for (size_t p = 0; p < r.size();) { size_t l = strtoul(r.c_str() + p, nullptr, 10); if (!l) break; string x = r.substr(p, l); size_t s = x.find(' '), q = x.find('='); string k = x.substr(s + 1, q - s - 1), v = x.substr(q + 1, x.size() - q - 2); if (f == 'x' && k == "path") paxpath = v; if (f == 'x' && k == "size") { paxsize = strtoull(v.c_str(), nullptr, 10); pax = true; } p += l; }
      continue;
    }
    if (!paxpath.empty()) { name = paxpath; paxpath.clear(); }
    if (pax) { size = paxsize; pax = false; }
    pad = (512 - size % 512) % 512; string base = name.substr(name.rfind('/') == string::npos ? 0 : name.rfind('/') + 1);
    fprintf(lg, "%s\t%llu\n", name.c_str(), (unsigned long long)size); fflush(lg); printf("%s %.2f GB, read so far %.1f GB\n", name.c_str(), size / 1e9, total / 1e9); fflush(stdout);
    if (f != '0' && f != 0) { skip(size + pad); continue; }
    if (base == "edit") {
      nedit = lines(size, [&](sv l) { sv x[10]; if (split(l, x, 10) < 8) { bad++; return; } int64_t id = num(x[0]); int t = num(x[2]), st = num(x[3]); all[{t, st}]++;
        if (t < 0 || t >= 4096 || !ty[t].kind || id <= 0 || id > 2000000000) return;
        room(ed); ed.push_back({when(x[5]), when(x[6]), (int32_t)id, (int32_t)num(x[1]), (int16_t)t, (int8_t)st, (int8_t)num(x[4])});
        if ((size_t)id >= want.size()) want.resize(max<size_t>(id + 1, want.size() * 3 / 2)); want[id] = 1; });
      sort(ed.begin(), ed.end(), [](const Ed &p, const Ed &q) { return p.id < q.id; }); gotEdit = !cut_; seen.assign(ed.size(), 0); printf("edits %llu, kept %zu\n", (unsigned long long)nedit, ed.size()); fflush(stdout);
    } else if (base == "edit_data") {
      if (!gotEdit) { fprintf(stderr, "order of tables\n"); return 4; }
      ndata = lines(size, [&](sv l) {
        int64_t id = num(l); if (id <= 0 || (size_t)id >= want.size() || !want[id]) return; int e = find(id); if (e < 0) return; const Ed &E = ed[e]; Ty T = ty[E.type];
        auto [prop_, appl] = rel(E); if (!prop_ && !appl) return;
        seen[e] = 1; const bool isp = prop_, isa = appl;
        sv s = l.substr(min(l.size(), l.find('\t') + 1)); if (s.find('\\') != sv::npos) { dec.clear(); for (size_t i = 0; i < s.size(); i++) { if (s[i] == '\\' && i + 1 < s.size()) { i++; dec += s[i] == 'n' ? '\n' : s[i] == 't' ? '\t' : s[i] == 'r' ? '\r' : s[i]; } else dec += s[i]; } s = dec; }
        if (T.kind == 1) {
          int ent = num(bare(get(get(s, "entity"), "id"))); sv o = get(s, "old"), n = get(s, "new"); if (!ent || n.empty()) { if (bad++ < 5) printf("unread, type %d: %.*s\n", E.type, (int)min<size_t>(s.size(), 160), s.data()); return; }
          static bool seen[4096]; if (!seen[E.type]) { seen[E.type] = true; printf("first of type %d: %.*s\n", E.type, (int)min<size_t>(s.size(), 160), s.data()); }
          members(n, [&](sv k, sv v) { int p = prop(k); auto hv = [&](sv z) { t1.clear(); if (k == "artist_credit") credit(z, t1); else norm(z, t1); return h64(t1); }; uint64_t hn = hv(v), ho = hv(get(o, k));
            if (hn == ho) return;                              // not a change
            room(ch); room(pr); if (isa) ch.push_back({E.close, hn, e, ent, (int8_t)T.cls, (uint8_t)p}); if (isp) pr.push_back({ho, hn, e, ent, (int8_t)T.cls, (uint8_t)p}); });
        } else if (isa) {
          if (T.kind == 3) { sv x = get(s, "entity_id"); int ent = num(bare(x.empty() ? get(get(s, "entity"), "id") : x)); if (ent) ch.push_back({E.close, 0, e, ent, (int8_t)T.cls, 255}); else bad++; }
          else { int n = 0; items(get(s, "old_entities"), [&](sv x) { int ent = num(bare(get(x, "id"))); if (ent) { ch.push_back({E.close, 0, e, ent, (int8_t)T.cls, 255}); n++; } }); if (!n) bad++; }
        } });
      gotData = true; dataCut = cut_; printf("data rows %llu, changes %zu, proposed columns %zu, unread %llu\n", (unsigned long long)ndata, ch.size(), pr.size(), (unsigned long long)bad); fflush(stdout);
    } else if (base == "vote") {
      nvote = lines(size, [&](sv l) { sv x[6]; if (split(l, x, 6) < 5) { badvote++; return; } int64_t id = num(x[2]); if (id <= 0 || (size_t)id >= want.size() || !want[id]) return; int e = find(id); if (e < 0 || ed[e].automatic || ty[ed[e].type].kind != 1 || ed[e].open < from) return; room(vo); vo.push_back({when(x[4]), e}); });
      gotVote = !cut_; printf("votes %llu, kept %zu\n", (unsigned long long)nvote, vo.size()); fflush(stdout);
    } else skip(size);
    if (cut_) break;
    skip(pad);
  }
  fclose(lg); if (!gotEdit || !gotData || (!gotVote && !cut_)) { fprintf(stderr, "a table is missing\n"); return 5; }
  double horizon = to, start = from; uint64_t ks = 0, ku = 0, miss = 0;
  if (dataCut) {                                                // the stretch with the largest sum of +1 for a row that is there and -10,000 for one that is not
    int64_t best = 0, cur = 0; size_t a0 = 0, b0 = 0, st = 0, firstRel = ed.size(); uint64_t cs = 0, cu = 0;
    for (size_t i = 0; i < ed.size(); i++) {
      auto [p, q] = rel(ed[i]); if (!p && !q) continue; if (firstRel == ed.size()) firstRel = i;
      if (cur <= 0) { cur = 0; st = i; cs = cu = 0; }
      if (seen[i]) { cur++; cs++; } else { cur -= 10000; cu++; }
      if (cur > best) { best = cur; a0 = st; b0 = i; ks = cs; ku = cu; }
    }
    if (!best) { fprintf(stderr, "the part that was read is no stretch of time\n"); return 6; }
    horizon = min(to, ed[b0].open); if (a0 != firstRel) start = max(from, ed[a0].open + 15 * 86400.0);
    for (size_t i = 0; i < ed.size(); i++) { auto [p, q] = rel(ed[i]); if ((p || q) && !seen[i] && ed[i].close < horizon && ed[i].close >= start) miss++; }
  } else ks = count(seen.begin(), seen.end(), 1);
  if (!gotVote) vo.clear();
  char z0[32]; { time_t h = (time_t)start; strftime(z0, sizeof z0, "%Y-%m-%d %H:%M:%S", gmtime(&h)); }
  { time_t h = (time_t)horizon; char z[32]; strftime(z, sizeof z, "%Y-%m-%d %H:%M:%S", gmtime(&h)); printf("stopped by %s; opened from %s, decided before %s; change rows seen %llu, missing in the part %llu; votes %s\n", why_, z0, z, (unsigned long long)ks, (unsigned long long)miss, gotVote ? "complete" : "not read"); fflush(stdout); }
  // ---------- analysis
  auto key = [](auto &x) { return (uint64_t)x.cls << 32 | (uint32_t)x.ent; };
  sort(ch.begin(), ch.end(), [&](const Ch &p, const Ch &q) { return key(p) != key(q) ? key(p) < key(q) : p.t != q.t ? p.t < q.t : p.e < q.e; });
  sort(pr.begin(), pr.end(), [&](const Pr &p, const Pr &q) { return p.e != q.e ? p.e < q.e : p.prop < q.prop; });
  sort(vo.begin(), vo.end(), [](const Vo &p, const Vo &q) { return p.e != q.e ? p.e < q.e : p.t < q.t; });
  FILE *f = fopen((out + "/proposals.csv").c_str(), "w");       // one row per class of proposals with equal entries, so that no single proposal is printed
  // year, class, status, wait bucket, overtaken (0 no, 1 value, 2 gone), at decision, strict, by other editor, part of wait left (20 bins, -1), votes, votes after (0..5+), count
  map<vector<int>, uint64_t> cell; vector<double> waits; const double B[] = {3600, 6 * 3600, 86400, 2 * 86400, 3 * 86400, 5 * 86400, 6.9 * 86400, 7.1 * 86400, 14 * 86400}; const int NB = 9;
  size_t v = 0; uint64_t np = 0;
  for (size_t i = 0; i < pr.size();) {
    size_t j = i; while (j < pr.size() && pr[j].e == pr[i].e) j++;
    const Ed &E = ed[pr[i].e]; uint64_t K = key(pr[i]); if (E.close >= horizon || E.open < start) { i = j; continue; }
    size_t q = lower_bound(ch.begin(), ch.end(), K, [&](const Ch &x, uint64_t k) { return key(x) < k; }) - ch.begin();
    int m = j - i; vector<char> off(m, 0), str_(m, 0); bool gone = false; double first = -1, firstS = -1, firstO = -1; int kind = 0;
    for (; q < ch.size() && key(ch[q]) == K && ch[q].t < E.close; q++) {
      const Ch &x = ch[q]; if (x.t <= E.open || x.e == pr[i].e) continue;
      if (x.prop == 255) gone = true;
      for (int z = 0; z < m; z++) if (pr[i + z].prop == x.prop) { off[z] = x.val != pr[i + z].old_ && x.val != pr[i + z].new_; str_[z] = x.val != pr[i + z].old_; }
      bool o = gone || count(off.begin(), off.end(), 1), s = gone || count(str_.begin(), str_.end(), 1);
      if (o && first < 0) { first = x.t; kind = gone ? 2 : 1; }
      if (s && firstS < 0) firstS = x.t;
      if (o && firstO < 0 && ed[x.e].who != E.who) firstO = x.t;
    }
    bool now = gone || count(off.begin(), off.end(), 1); double w = E.close - E.open; waits.push_back(w);
    while (v < vo.size() && vo[v].e < pr[i].e) v++;
    int nv = 0, na = 0; for (size_t k = v; k < vo.size() && vo[k].e == pr[i].e; k++) { nv++; if (first >= 0 && vo[k].t > first && vo[k].t <= E.close) na++; }
    int b = 0; while (b < NB && w >= B[b]) b++;
    time_t tt = (time_t)E.open; int year = gmtime(&tt)->tm_year + 1900;
    cell[{year, E.type, E.status, b, first < 0 ? 0 : kind, now, firstS >= 0, firstO >= 0, first < 0 ? -1 : min(19, (int)(20 * (E.close - first) / max(w, 1e-9))), min(nv, 9), min(na, 9)}]++;
    np++; i = j;
  }
  fprintf(f, "year,type,status,wait,overtaken,at_decision,strict,by_other,left20,votes,votes_after,count\n");
  for (auto &x : cell) { for (int y : x.first) fprintf(f, "%d,", y); fprintf(f, "%llu\n", (unsigned long long)x.second); } fclose(f);
  sort(waits.begin(), waits.end()); f = fopen((out + "/meta.json").c_str(), "w");
  { time_t h = (time_t)horizon; char z[32]; strftime(z, sizeof z, "%Y-%m-%d %H:%M:%S", gmtime(&h)); fprintf(f, "{\"stopped_by\": \"%s\", \"opened_from\": \"%s\", \"decided_before\": \"%s\", \"start\": %.6f, \"horizon\": %.6f, \"change_rows_seen\": %llu, \"missing_in_order\": %llu, \"missing_before_horizon\": %llu, \"votes_complete\": %s, ", why_, z0, z, start, horizon, (unsigned long long)ks, (unsigned long long)ku, (unsigned long long)miss, gotVote ? "true" : "false"); }
  fprintf(f, "\"edits\": %llu, \"data_rows\": %llu, \"votes\": %llu, \"proposals\": %llu, \"changes\": %zu, \"unread\": %llu, \"bytes\": %llu, \"wait_percentiles_s\": [", (unsigned long long)nedit, (unsigned long long)ndata, (unsigned long long)nvote, (unsigned long long)np, ch.size(), (unsigned long long)(bad + badvote), (unsigned long long)total);
  for (int p = 1; p <= 100; p++) fprintf(f, "%s%.1f", p > 1 ? ", " : "", waits.empty() ? 0 : waits[min(waits.size() - 1, (size_t)max(0.0, ceil(p / 100.0 * waits.size()) - 1))]);
  fprintf(f, "], \"columns\": {"); for (size_t i = 0; i < pname.size(); i++) fprintf(f, "%s\"%s\": %zu", i ? ", " : "", pname[i].c_str(), i);
  fprintf(f, "}, \"all_edits_by_type_and_status\": {"); bool s1 = true; for (auto &x : all) { fprintf(f, "%s\"%d,%d\": %llu", s1 ? "" : ", ", x.first.first, x.first.second, (unsigned long long)x.second); s1 = false; }
  fprintf(f, "}}\n"); fclose(f); printf("proposals %llu, cells %zu\n", (unsigned long long)np, cell.size()); return 0;
}
