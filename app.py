"""Jhansi Ahmedabad Road Lines - bolkar LR (Bilty) bharein.
SSG Softech Solution"""
import io, json, re, sqlite3, difflib, datetime as dt
import pandas as pd
import re
import streamlit as st
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

st.set_page_config(page_title="Jhansi Ahmedabad Road Lines LR", page_icon="🚚", layout="centered")
try:
    S = dict(st.secrets)
except Exception:
    S = {}
import os
# LR par chhapne wali details (Company Details page ya secrets.toml se badal sakte hain)
DEFAULTS = {
    "COMPANY_NAME": "JHANSI AHMEDABAD ROAD LINES", "TAGLINE": "(TRANSPORT CONTRACTORS & COMMISSION AGENT)",
    "COMPANY_ADDRESS": "NEAR NAMO HOMES, SHIVPURI BYPASS ROAD, JHANSI (U.P.) 284 003",
    "MOBILES": "9452591802, 9415025628, 9455147722", "BRANCH_OFFICE": "Morbi (Gujrat)", "BRANCH_MOBILES": "9726915548, 9726129448",
    "GSTIN": "09AECPY1239F1ZE", "PAN": "AECPY1239F", "JURISDICTION": "Jhansi",
    "BANK_HOLDER": "JHANSI AHMEDABAD ROAD LINES", "BANK_NAME": "HDFC Bank", "BANK_AC": "50200082233324", "BANK_IFSC": "HDFC0003858",
    "BANK_BRANCH": "SIPRI BAZAR, JHANSI",
    "LR_START": "597", "BILL_PREFIX": "JARL/", "BILL_START": "1",
}
TABLE = str(S.get("LR_TABLE") or "lr_jhansi")   # Supabase table: har company ki alag
FTYPES = ["To Pay", "Paid", "TBB"]
HOME_STATE = "09"   # Uttar Pradesh
PW_ROW = "__APP_PASSWORD__"   # Supabase mein password ka hash isi naam ki row mein (LR list mein nahi dikhti)
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lr.db")

# ---------- database ----------
def db():
    c = sqlite3.connect(DB)
    c.execute("create table if not exists parties(name text primary key)")
    c.execute("create table if not exists settings(k text primary key, v text)")
    c.execute("""create table if not exists lr(id integer primary key autoincrement,
        lr_no text, date text, consignor text, consignee text, frm text, to_ text,
        truck text, packages text, packing text, descr text, weight text, cweight text,
        ftype text, freight text, advance text, created text)""")
    have = [r[1] for r in c.execute("pragma table_info(lr)")]
    for col in ("rate", "stch", "gench", "value", "invoice", "items", "data", "updated"):
        if col not in have:
            c.execute(f"alter table lr add column {col} text")
    return c

def parties():
    with db() as c:
        return [r[0] for r in c.execute("select name from parties order by name")]

def cfg(key, default=""):
    """Pehle app ki Company Details (database), phir secrets.toml, phir default."""
    if _sb():
        v = company_kv().get(key)
    else:
        with db() as c:
            r = c.execute("select v from settings where k=?", (key,)).fetchone()
        v = r[0] if r else None
    if v is not None:          # Company Details mein jaan-boojhkar khaali kiya ho to khaali hi rahe
        return str(v)
    return str(S.get(key) or DEFAULTS.get(key) or default)

@st.cache_data(ttl=300, show_spinner=False)
def company_kv():
    """Online: Company Details Supabase mein rehti hain, taaki app restart hone par na mitein."""
    try:
        return json.loads(kv_get("__COMPANY__") or "{}")
    except Exception:
        return {}

def comp_full():
    return cfg("COMPANY_NAME").strip()

def truck_key(t):
    """UP-93 A 1234 = up93a1234 (space, dash, chhote-bade akshar ka farak nahi)."""
    return re.sub(r"[^A-Z0-9]", "", str(t or "").upper())

def lr_money(d):
    """(freight, labour, freight+labour, advance, balance). Paid mein baaki kuch nahi."""
    fr, ham, adv = num(d.get("freight")), num(d.get("hamali")), num(d.get("advance"))
    tot = round(fr + ham, 2)
    return fr, ham, tot, adv, (0.0 if d.get("ftype") == "Paid" else round(tot - adv, 2))

def bill_wt(d):
    """Jis weight par bhada lagta hai: Charged likha ho to wahi, warna Actual. (text, unit)"""
    t, u = parse_wt(d.get("chwt"))
    return (t, u) if re.search(r"\d", t) else (str(d.get("weight") or ""), d.get("wunit") or "KG")

def lr_kg(d):
    """Weight kilo mein (MT ho to x1000). Number na ho to 0."""
    t = wtxt(d, "weight")
    m = re.search(r"\d[\d,]*(?:\.\d+)?", t)
    if not m:
        return 0.0
    v = float(m.group(0).replace(",", ""))
    return round(v * 1000, 3) if re.search(r"\bMT\b", t.upper()) else v

# ---------- LR storage (laptop: SQLite file | online: Supabase, taaki restart par LR na mitein) ----------
def _sb():
    u, k = str(S.get("SUPABASE_URL", "")).strip().rstrip("/"), str(S.get("SUPABASE_KEY", "")).strip()
    if not (u and k):
        return None
    h = {"apikey": k, "Content-Type": "application/json"}
    if not k.startswith("sb_"):   # purani (JWT) keys ko Authorization bhi chahiye; naye sb_secret_/sb_publishable_ keys ko nahi
        h["Authorization"] = "Bearer " + k
    return u, h

def storage_mode():
    return "Supabase (online, surakshit)" if _sb() else "Is computer ki file (lr.db)"

def _chk(r):
    if r.status_code >= 400:
        raise RuntimeError(f"Supabase {r.status_code}: {r.text[:300]}")

def lr_pack(d):
    o = {k: d.get(k, "") for k in KEYS + ["cweight", "date", "ftype", "wunit", "cunit", "consignor_gst", "consignee_gst", "consignor_addr", "consignee_addr", "po_no", "rate", "runit"]}
    o["sign"] = bool(d.get("sign", True)); o["items"] = d.get("items") or []
    if d.get("bill"):
        o["bill"] = d["bill"]
    if d.get("billed_in"):   # ye LR kisi doosri LR ke bill mein juda hai
        o["billed_in"] = d["billed_in"]
    if d.get("no_lr"):       # bina LR ka bill (sirf invoice)
        o["no_lr"] = True
    return o

def _from_row(r):
    if r.get("data"):
        d = json.loads(r["data"])
    else:   # purane LR (jo naye format se pehle save hue)
        d = {k: r.get(k) or "" for k in KEYS + ["date", "ftype"]}
        d["frm"], d["to"] = r.get("frm") or "", r.get("to_") or ""
        d["items"] = json.loads(r["items"]) if r.get("items") else [{"packages": r.get("packages") or "", "packing": r.get("packing") or "", "descr": r.get("descr") or ""}]
        d["sign"] = True
    d.setdefault("wunit", "KG"); d.setdefault("cunit", "KG")
    for k in KEYS + ["date", "ftype"]:
        d.setdefault(k, "")
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["_updated"] = r.get("updated") or r.get("created") or ""
    return d

@st.cache_resource(show_spinner=False)
def _lr_cache():
    return {}

def _sb_rows(sb):
    """Supabase se SAARI rows. Supabase ek baar mein max 1000 row deta hai, isliye tukdon mein laate hain.
    Pehle chhota sa check (kitni row + aakhri save); kuch badla na ho to pichhli list hi use hoti hai."""
    import requests
    url = sb[0] + "/rest/v1/" + TABLE
    h = dict(sb[1]); h["Prefer"] = "count=exact"
    r = requests.get(url + "?select=updated&order=updated.desc&limit=1", headers=h, timeout=20)
    _chk(r)
    total = int(r.headers["Content-Range"].split("/")[-1])
    top = r.json()
    last = str(top[0].get("updated") or "") if top else ""
    cache, key = _lr_cache(), (url, total, last)
    if cache.get("key") == key:
        return cache["rows"]
    rows, seen, off = [], set(), 0
    while True:
        r = requests.get(url + f"?select=lr_no,data,updated&order=updated.desc,lr_no.asc&limit=1000&offset={off}", headers=sb[1], timeout=30)
        _chk(r)
        part = r.json()
        for x in part:
            if x["lr_no"] not in seen:
                seen.add(x["lr_no"]); rows.append(x)
        off += len(part)
        if not part or off >= total:
            break
    try:   # abhi-abhi save hua ho to yaad mat rakho (usi second mein doosra save chhoot sakta hai)
        old = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() > 5
    except (ValueError, TypeError):
        old = False
    if old:
        cache.update(key=key, rows=rows)
    return rows

def _lr_all_raw():
    """Saare saved LR, sabse naya pehle."""
    sb = _sb()
    if sb:
        return [_from_row({"data": x["data"], "updated": x.get("updated")}) for x in _sb_rows(sb) if not str(x.get("lr_no", "")).startswith("__")]
    with db() as c:
        c.row_factory = sqlite3.Row
        rows = [dict(x) for x in c.execute("select * from lr order by coalesce(updated, created) desc, id desc")]
    return [_from_row(x) for x in rows]

NOLR_PRE = "BINA-LR-"   # bina LR wale bill ki andar ki entry (LR list / register mein nahi dikhti)

def is_nolr(x):
    return bool((x or {}).get("no_lr")) or str((x or {}).get("lr_no", "")).startswith(NOLR_PRE)

def lr_show(no):
    """Bill / PDF par LR number; bina LR wale bill mein khaali."""
    return "" if str(no or "").startswith(NOLR_PRE) else str(no or "")

def lr_all(with_nolr=False):
    """Saare saved LR, sabse naya pehle. with_nolr=True: bina LR wale bill bhi."""
    out = _lr_all_raw()
    return out if with_nolr else [x for x in out if not is_nolr(x)]

def _norm_no(no):
    return str(no or "").strip().upper()

def lr_serial(rows):
    """LR number ke kram mein, sabse bada number upar (99 ke baad 100). Edit karne se LR apni jagah se nahi hilta."""
    key = lambda r: [int(x) if i % 2 else x for i, x in enumerate(re.split(r"([0-9]+)", _norm_no(r["lr_no"])))]
    return sorted(rows, key=key, reverse=True)

def lr_exists(no):
    n = _norm_no(no)
    return bool(n) and any(_norm_no(x["lr_no"]) == n for x in lr_all(True))

@st.cache_data(ttl=60, show_spinner=False)
def lr_numbers():
    """Live duplicate warning ke liye saved LR numbers (1 min cache, save par turant refresh)."""
    try:
        return {_norm_no(x["lr_no"]) for x in lr_all()}
    except Exception:
        return set()

def lr_get(no):
    """Ek saved LR (ya None)."""
    n = _norm_no(no)
    try:
        return next((x for x in lr_all(True) if _norm_no(x["lr_no"]) == n), None)
    except Exception:
        return None

def lr_save(d):
    """Naya LR jodta hai ya wahi LR number ho to usi ko update karta hai."""
    if "bill" not in d or "billed_in" not in d:   # LR edit karne par uska bill / bill ka link na mite
        old = lr_get(d.get("lr_no")) or {}
        d = dict(d)
        if "bill" not in d and old.get("bill"):
            d["bill"] = old["bill"]
        if "billed_in" not in d and old.get("billed_in"):
            d["billed_in"] = old["billed_in"]
    data = json.dumps(lr_pack(d), ensure_ascii=False)
    now = dt.datetime.now().isoformat(timespec="seconds")
    with db() as c:
        for p in filter(None, (d["consignor"], d["consignee"])):
            c.execute("insert or ignore into parties values(?)", (p,))
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + "/rest/v1/" + TABLE + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": d["lr_no"], "data": data, "updated": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"})
        _chk(r)
        lr_numbers.clear()
        party_names.clear(); place_names.clear(); truck_names.clear()
        remember_gst(d)
        return
    cols = ["lr_no", "date", "consignor", "consignee", "frm", "to_", "truck", "packages", "packing", "descr",
            "weight", "cweight", "ftype", "freight", "advance", "value", "invoice"]
    vals = [wtxt(d, "weight") if c_ == "weight" else wtxt(d, "cweight") if c_ == "cweight" else d.get("to" if c_ == "to_" else c_, "") for c_ in cols]
    vals += [json.dumps(d.get("items") or [], ensure_ascii=False), data, now]
    with db() as c:
        row = c.execute("select id from lr where lr_no=?", (d["lr_no"],)).fetchone()
        if row:
            c.execute("update lr set " + ",".join(f"{x}=?" for x in cols + ["items", "data", "updated"]) + " where id=?", vals + [row[0]])
        else:
            c.execute(f"insert into lr({','.join(cols)},items,data,updated,created) values({','.join('?' * (len(cols) + 4))})", vals + [now])
    lr_numbers.clear()
    party_names.clear(); place_names.clear(); truck_names.clear()
    remember_gst(d)

def next_lr_no():
    """Agla LR No.: sabse bade number ke baad. Pehla number Company Details > LR_START (597)."""
    pre = cfg("LR_PREFIX", "")
    try:
        start = int(cfg("LR_START", "1"))
    except ValueError:
        start = 1
    try:
        nums = [int(m.group(1)) for x in lr_all() if (m := re.fullmatch(re.escape(pre) + r"(\d+)", str(x["lr_no"]).strip()))]
    except Exception:
        nums = []
    return f"{pre}{max(nums + [start - 1]) + 1}"

def match_party(name):
    if not name:
        return name
    p = parties()
    low = {x.lower(): x for x in p}
    m = difflib.get_close_matches(name.lower(), list(low), n=1, cutoff=0.75)
    return low[m[0]] if m else name

# ---------- voice + AI ----------
# Model band ho jaaye (404) to agle model par apne aap chala jaata hai
GEM_MODELS = [m for m in [S.get("GEMINI_MODEL"), "gemini-3.5-flash-lite", "gemini-flash-latest"] if m]

@st.cache_resource
def _gem():
    # client ko cache mein sambhal ke rakhte hain, warna request ke beech band ho jaata hai
    from google import genai
    return genai.Client(api_key=S["GEMINI_API_KEY"])

def _gen(**kw):
    last = None
    for m in GEM_MODELS:
        try:
            return _gem().models.generate_content(model=m, **kw)
        except Exception as e:
            last = e
            if "404" in str(e) or "NOT_FOUND" in str(e):
                continue
            raise
    raise last

def transcribe(audio_bytes, mime="audio/wav", name="voice.wav"):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=[
            "Transcribe this Hindi/Hinglish/English transport LR dictation exactly. "
            "Write names in English letters, numbers as digits. Return only the text.",
            types.Part.from_bytes(data=audio_bytes, mime_type=mime)])
        return r.text.strip()
    from openai import OpenAI
    cl = OpenAI(api_key=S["OPENAI_API_KEY"])
    r = cl.audio.transcriptions.create(
        model="whisper-1", file=(name, audio_bytes), language="hi",
        prompt="Transport LR bilty: from, to, consignor, consignee, packages, wooden box, "
               "weight kg, freight, labour charge, rate per ton, delivery at, owner name, driver name, TBB, To Pay, Paid, truck number, advance")
    return r.text

PROMPT = """Extract transport LR (consignment note) fields from the spoken text (Hindi/Hinglish/English).
Return ONLY a JSON object with these keys; use "" if not said, never guess:
lr_no, date (YYYY-MM-DD or ""), consignor, consignee, frm, to, truck (uppercase, no spaces, e.g. UP93AT1234),
items (LIST, one entry per different goods/item mentioned; each entry is an object with: packages (number), packing (e.g. wooden box, bori, drum), descr (goods name); example: "2 wooden box copper rod aur 5 bori chawal" gives two entries), weight (actual weight, number exactly as said, do NOT convert), wunit (unit of actual weight: "KG", "QTL" (quintal), "MT" (ton/tonne/metric ton) or "Fixed" if the weight is said to be fixed; "" if not said), chwt (CHARGED weight with its unit as text, only if a separate charged weight is said, e.g. "25 MT"; else ""),
consignor_addr, consignee_addr (address of each party if said), ftype (one of "To Pay", "Paid", "TBB", or ""), rate (rupees number, rate per ton/kg if said), runit ("MT" if rate is per ton, "KG" if per kg, "" if not said), freight (total freight in rupees, number, only if said), hamali (labour / hamali / loading charge, rupees number), esugam (e-way bill number, as said), advance (advance given to the truck owner/driver, rupees number), delivery (delivery at: place or address of delivery), owner (truck owner name), owner_mob (owner mobile, digits), driver (driver name), driver_mob (driver mobile, digits), remarks (any remark said for the LR), value (declared value of goods as said, text, e.g. "As per challan" or an amount), invoice (INVOICE NUMBER(S) / bill number as text, exactly as said, e.g. INV-2456; several invoices separated by comma).
If a weight has no unit said, leave its unit "". Write names in English letters. Text: """

def extract(text):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=PROMPT + text,
            config=types.GenerateContentConfig(response_mime_type="application/json"))
        raw = r.text
    else:
        import anthropic
        cl = anthropic.Anthropic(api_key=S["ANTHROPIC_API_KEY"])
        m = cl.messages.create(model=S.get("CLAUDE_MODEL", "claude-haiku-5-5"), max_tokens=500,
                               messages=[{"role": "user", "content": PROMPT + text}])
        raw = m.content[0].text
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    return json.loads(raw)

# ---------- Party GST (ek baar daala to yaad rehta hai) ----------
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

def _pkey(name):
    return re.sub(r"\s+", " ", str(name or "")).strip().upper()

def gst_master():
    """{PARTY NAAM: GSTIN} - bill wali party list se."""
    try:
        return {k: v.get("gstin", "") for k, v in bill_parties().items() if v.get("gstin")}
    except Exception:
        return {}

def remember_gst(d):
    """LR save hone par Consignor/Consignee ka GSTIN party list mein yaad rakho (address/GST type wahi rehte hain)."""
    try:
        p = bill_parties(); changed = False
        for who in ("consignor", "consignee"):
            nm, g = str(d.get(who, "") or "").strip(), str(d.get(who + "_gst", "") or "").strip().upper()
            a = str(d.get(who + "_addr", "") or "").strip()
            if not nm or not (g or a):
                continue
            rec = p.get(_pkey(nm), {"name": nm, "addr": "", "tax": "NONE"})
            if a and rec.get("addr") != a:
                rec["addr"] = a; p[_pkey(nm)] = rec; changed = True
            if g and rec.get("gstin") != g:
                rec["gstin"] = g
                code = state_of(g)[0]
                if code in GST_STATES:
                    rec["state"] = code
                p[_pkey(nm)] = rec; changed = True
        if changed:
            kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()
    except Exception:
        pass   # GST yaad na rahe to bhi LR save ho jaana chahiye

ADDR_K = {"consignor": "f_cnor_addr", "consignee": "f_cnee_addr"}

def _party_gst_cb(who):
    """Consignor/Consignee ka naam badla to uska saved GSTIN bhar do (na mile to khaali)."""
    ss = st.session_state
    k = "f_cnor_gst" if who == "consignor" else "f_cnee_gst"
    gm = gst_master()
    g = gm.get(_pkey(ss.get("f_" + who)), "")
    cur = str(ss.get(k, "")).strip().upper()
    if g:
        ss[k] = g
    elif cur and cur in set(gm.values()):   # pichhli (doosri) party ka GSTIN tha - hatao; haath se daala naya GSTIN rehne do
        ss[k] = ""
    ak = ADDR_K[who]; bp = bill_parties()          # address bhi party ke saath yaad rehta hai
    a = str((bp.get(_pkey(ss.get("f_" + who))) or {}).get("addr", "") or "")
    if a:
        ss[ak] = a
    elif str(ss.get(ak, "")).strip() in {str(v.get("addr", "")).strip() for v in bp.values()}:
        ss[ak] = ""

@st.cache_data(ttl=60, show_spinner=False)
def party_names():
    """Dropdown ke liye saved Consignor/Consignee naam: Parties list + purane LR + laptop ki list."""
    seen = {}
    def add(n):
        n = re.sub(r"\s+", " ", str(n or "")).strip()
        if n and _pkey(n) not in seen:
            seen[_pkey(n)] = n
    try:
        for v in bill_parties().values():
            add(v.get("name"))
    except Exception:
        pass
    try:
        for x in lr_all():
            add(x.get("consignor")); add(x.get("consignee"))
    except Exception:
        pass
    try:
        for n in parties():
            add(n)
    except Exception:
        pass
    return sorted(seen.values(), key=str.upper)

@st.cache_data(ttl=60, show_spinner=False)
def place_names():
    """From / To dropdown ke liye purane LR ki jagah ke naam."""
    seen = {}
    try:
        for x in lr_all():
            for n in (x.get("frm"), x.get("to")):
                n = re.sub(r"\s+", " ", str(n or "")).strip()
                if n and _pkey(n) not in seen:
                    seen[_pkey(n)] = n
    except Exception:
        pass
    return sorted(seen.values(), key=str.upper)

@st.cache_data(ttl=60, show_spinner=False)
def truck_names():
    """Saari gaadiyan (ek gaadi ek hi baar, sabse naye LR wali likhawat)."""
    seen = {}
    try:
        for x in lr_all():
            t = re.sub(r"\s+", " ", str(x.get("truck") or "")).strip().upper()
            if truck_key(t):
                seen.setdefault(truck_key(t), t)
    except Exception:
        pass
    return sorted(seen.values())

def _place_pick_cb(k):
    ss = st.session_state
    if ss.get("pick_" + k):
        ss["f_" + k] = ss["pick_" + k]
        if k == "truck":
            _truck_fill_cb()

def _truck_fill_cb():
    """Gaadi number likha/chuna: usi gaadi ki pichhli LR se owner aur driver bhar do."""
    ss = st.session_state
    tk = truck_key(ss.get("f_truck"))
    if not tk:
        return
    try:
        old = next((x for x in lr_all() if truck_key(x.get("truck")) == tk and (x.get("owner") or x.get("driver"))), None)
    except Exception:
        old = None
    for k in ("owner", "owner_mob", "driver", "driver_mob"):   # doosri gaadi ka purana naam na reh jaaye
        ss["f_" + k] = str((old or {}).get(k) or "") if old or ss.get("_truck_filled") else ss.get("f_" + k, "")
    ss["_truck_filled"] = bool(old)

def _party_pick_cb(who):
    """Dropdown se party chuni to naam aur saved GSTIN form mein bhar do."""
    ss = st.session_state
    v = ss.get("pick_" + who)
    if v:
        ss["f_" + who] = v
        _party_gst_cb(who)

def _gst_upper_cb(k):
    st.session_state[k] = re.sub(r"\s+", "", str(st.session_state.get(k, ""))).upper()

# ---------- LR copies: 1 ya 4 (user ki choice, yaad rehti hai) ----------
def lr_all_copies():
    return [x.strip().upper() for x in str(cfg("LR_COPIES", "CONSIGNEE COPY,CONSIGNOR COPY,DRIVER COPY,TRANSPORTER COPY")).split(",") if x.strip()]

def lr_copy_mode():
    m = st.session_state.get("lr_ncopy") or cfg("LR_COPY_MODE", "all")
    return "1" if str(m) == "1" else "all"

def lr_copy_list():
    allc = lr_all_copies()
    return [""] if lr_copy_mode() == "1" or not allc else allc

def _ncopy_cb(wkey):
    v = st.session_state.get(wkey, "all")
    st.session_state["lr_ncopy"] = v
    try:
        with db() as c:
            c.execute("insert or replace into settings values('LR_COPY_MODE', ?)", (v,))
    except Exception:
        pass

def copy_choice(wkey):
    """LR PDF ki copies chunne ka option (Naya LR aur Saved LR dono jagah, ek hi choice)."""
    n = len(lr_all_copies()) or 1
    st.session_state[wkey] = lr_copy_mode()
    st.radio("LR PDF mein kitni copies?", ["1", "all"], key=wkey, horizontal=True, on_change=_ncopy_cb, args=(wkey,),
             format_func=lambda v: "1 copy" if v == "1" else f"{n} copies ({', '.join(x.title() for x in lr_all_copies())})")

# ---------- form state ----------
MAXI = 8   # ek LR mein max item lines
KEYS = ["lr_no", "consignor", "consignee", "frm", "to", "truck",
        "weight", "chwt", "freight", "hamali", "advance", "value", "invoice", "esugam",
        "delivery", "owner", "owner_mob", "driver", "driver_mob", "remarks"]
def init():
    for k in KEYS:
        st.session_state.setdefault("f_" + k, "")
    st.session_state.setdefault("n_items", 1)
    for i in range(MAXI):
        for p in ("ipk", "ipack", "idesc"):
            st.session_state.setdefault(f"f_{p}_{i}", "")
    st.session_state.setdefault("f_ftype", "To Pay")
    st.session_state.setdefault("f_date", dt.date.today())
    st.session_state.setdefault("f_cnor_gst", ""); st.session_state.setdefault("f_cnee_gst", ""); st.session_state.setdefault("f_po", "")
    st.session_state.setdefault("f_cnor_addr", ""); st.session_state.setdefault("f_cnee_addr", "")
    st.session_state.setdefault("f_rate", ""); st.session_state.setdefault("f_runit", "MT")
    if not st.session_state["f_lr_no"]:
        st.session_state["f_lr_no"] = next_lr_no()

LABEL = {"lr_no": "LR No.", "consignor": "Consignor", "consignee": "Consignee", "frm": "From", "to": "To",
         "truck": "Truck No.",
         "weight": "Weight Actual", "cweight": "Weight Charged", "freight": "Freight Rs.", "advance": "Advance",
         "value": "Value", "invoice": "Invoice No.", "hamali": "Labour Charge", "esugam": "E-Way Bill No.",
         "chwt": "Weight Charged", "delivery": "Delivery at", "owner": "Owner", "owner_mob": "Owner Mobile", "driver": "Driver",
         "driver_mob": "Driver Mobile", "remarks": "Remarks"}

def apply(d):
    """Sirf wahi fields bharta hai jo bole gaye; baaki jaise hain waise rehte hain."""
    for _p in ("consignor", "consignee", "frm", "to", "truck"):   # dropdown khaali
        st.session_state["pick_" + _p] = None
    filled = []
    for k in KEYS:
        v = str(d.get(k, "") or "").strip()
        if k in ("consignor", "consignee"):
            v = match_party(v)
        if v:
            st.session_state["f_" + k] = v
            filled.append(LABEL[k])
    items = d.get("items")
    if not isinstance(items, list):
        items = []
    if not items and any(d.get(x) for x in ("packages", "packing", "descr")):
        items = [{"packages": d.get("packages", ""), "packing": d.get("packing", ""), "descr": d.get("descr", "")}]
    items = [it for it in items if isinstance(it, dict) and any(str(it.get(x, "") or "").strip() for x in ("packages", "packing", "descr"))][:MAXI]
    if items:
        st.session_state["n_items"] = len(items)
        for i in range(MAXI):
            it = items[i] if i < len(items) else {}
            st.session_state[f"f_ipk_{i}"] = str(it.get("packages", "") or "").strip()
            st.session_state[f"f_ipack_{i}"] = str(it.get("packing", "") or "").strip()
            st.session_state[f"f_idesc_{i}"] = str(it.get("descr", "") or "").strip()
        filled.append(f"Items ({len(items)})")
    w = str(d.get("weight", "") or "").strip() or str(d.get("cweight", "") or "").strip()
    u = str(d.get("wunit", "") or "").strip() or str(d.get("cunit", "") or "").strip()
    if w or u:
        st.session_state["f_weight"] = parse_wt(f"{w} {u}")[0]
        if "Weight Actual" not in filled:
            filled.append("Weight Actual")
    if d.get("ftype") in FTYPES:
        st.session_state["f_ftype"] = d["ftype"]
        filled.append("Freight type")
    try:
        if d.get("date"):
            st.session_state["f_date"] = dt.date.fromisoformat(d["date"])
    except ValueError:
        pass
    for who in ("consignor", "consignee"):
        if str(d.get(who, "") or "").strip():
            _party_gst_cb(who)
        if str(d.get(who + "_addr", "") or "").strip():
            st.session_state[ADDR_K[who]] = str(d[who + "_addr"]).strip(); filled.append(LABEL[who] + " address")
    if num(d.get("rate")):
        st.session_state["f_rate"] = str(d["rate"]).strip(); filled.append("Rate")
        if d.get("runit") in ("MT", "KG"):
            st.session_state["f_runit"] = d["runit"]
        if not num(d.get("freight")):
            _lr_rate_cb()          # Freight = Weight x Rate
    return filled

def num(x):
    try:
        return float(str(x).replace(",", "") or 0)
    except ValueError:
        return 0.0

def get_items(ss):
    out = []
    for i in range(int(ss.get("n_items", 1))):
        it = {"packages": str(ss.get(f"f_ipk_{i}", "")).strip(), "packing": str(ss.get(f"f_ipack_{i}", "")).strip(),
              "descr": re.sub(r"\s*\n\s*", " ", str(ss.get(f"f_idesc_{i}", ""))).strip()}
        if any(it.values()):
            out.append(it)
    return out

def parse_wt(text):
    """Actual Wt box ka text ('2 MT', '500 kg', '2.5 ton', 'Fixed', '5 MT fixed') ->
    (chhapne wala text, unit 'KG'/'MT'/'Fixed'). Unit na likha ho to KG."""
    t = str(text or "").strip()
    if not t:
        return "", "KG"
    low = t.lower()
    m = re.search(r"\d[\d,]*(?:\.\d+)?", t)
    n = m.group(0).replace(",", "") if m else ""
    fixed = "fix" in low
    low = re.sub(r"fix(ed)?", " ", low)   # '3mtfixed' jaisa likha ho to bhi MT pakde
    # number se chipka unit bhi chalega: 3MT, 3mt, 2.5ton, 500kg
    if re.search(r"(?<![a-z])(mt|m\.\s*t\.?|tons?|tonnes?|tn)(?![a-z])|टन", low):
        base = "MT"
    elif re.search(r"(kg|kgs|kilo|किलो)", low):
        base = "KG"
    else:
        base = "KG" if n else ""
    if n and re.search(r"(qtls?|quintals?|kuntal)(?![a-z])|क्विंटल|कुंटल", low):   # 250 quintal = 25000 KG
        n, base = f"{float(n) * 100:g}" if float(n) * 100 < 1e6 else str(int(float(n) * 100)), "KG"
    if fixed:
        return (f"{n} {base} FIXED".replace("  ", " ") if n else "FIXED"), "Fixed"
    return (f"{n} {base}" if n else t), (base or "KG")

def wtxt(d, which="weight"):
    """Chhapa jaane wala text. Actual: '2 MT', '500 KG', 'Fixed'. Charged: sirf unit - 'MT', 'KG' ya 'FIXED'."""
    wunit = d.get("wunit") or "KG"
    v = str(d.get("weight", "") or "").strip()
    if which == "weight":
        if wunit == "Fixed" and not v:
            return "FIXED"
        if v and not re.search(r"[A-Za-z\u0900-\u097F]", v):   # purane LR: sirf number + alag unit
            return f"{v} {wunit}"
        return v
    if str(d.get("chwt") or "").strip():      # Charged weight alag se likha ho
        return parse_wt(d["chwt"])[0]
    unit = d.get("cunit") or wunit
    if not v and unit != "Fixed":
        return ""
    return {"Fixed": "FIXED"}.get(unit, unit)

def items_summary(items):
    """DB / list / WhatsApp ke liye chhota saar."""
    pk = [it["packages"] for it in items if it["packages"]]
    try:
        total = f"{sum(float(x) for x in pk):g}" if pk else ""
    except ValueError:
        total = " + ".join(pk)
    packing = ", ".join(dict.fromkeys(it["packing"] for it in items if it["packing"]))
    descr = "; ".join(it["descr"] for it in items if it["descr"])
    return total, packing, descr

# ---------- QR code ----------
def lr_qr_text(d):
    """QR mein LR ki zaroori details (scan karne par text dikhta hai)."""
    try:
        dd = dt.date.fromisoformat(d["date"]).strftime("%d-%m-%Y")
    except ValueError:
        dd = d["date"]
    goods = "; ".join(" ".join(x for x in (it["packages"], it["packing"], it["descr"]) if x) for it in (d.get("items") or []))
    rows = [("LR No", d["lr_no"]), ("Date", dd), ("From", d["frm"]), ("To", d["to"]), ("Consignor", d["consignor"]),
            ("Consignee", d["consignee"]), ("Truck", d["truck"]), ("Goods", goods[:70]),
            ("Wt", wtxt(d)), ("Freight", d["ftype"] + (f" Rs {inr(lr_money(d)[2])}" if lr_money(d)[2] else "")),
            ("Inv", d.get("invoice", "")[:40])]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)

import re, base64, hmac, hashlib, zlib

_F = ["lr_no", "date", "frm", "to", "consignor", "consignee", "truck", "weight", "cweight", "ftype",
      "freight", "advance", "rate", "runit", "hamali", "value", "invoice", "esugam", "consignor_addr", "consignee_addr",
      "chwt", "delivery", "owner", "owner_mob", "driver", "driver_mob", "remarks"]

def _qr_secret():
    return str(S.get("QR_SECRET") or "jhansi-ahmedabad-lr").encode()

def _clean(x):
    return str(x or "").replace("\x1f", " ").replace("\x1e", " ").replace("\x1d", " ")

def lr_token(d, descr_max=None):
    """LR ki saari details ek chhote, signed token mein (database ke bina link se LR wapas ban jaata hai)."""
    items = d.get("items") or []
    rows = []
    for it in items:
        ds = _clean(it["descr"])
        rows.append("\x1f".join([_clean(it["packages"]), _clean(it["packing"]), ds[:descr_max] if descr_max else ds]))
    head = "\x1f".join((_clean(d.get(k, ""))[:descr_max] if descr_max and k.endswith("_addr") else _clean(d.get(k, ""))) for k in _F) + "\x1f" + ("1" if d.get("sign", True) else "0") + "\x1f" + _clean(d.get("wunit") or "KG") + "\x1f" + _clean(d.get("cunit") or "KG")
    head += "\x1f" + _clean(d.get("consignor_gst", "")) + "\x1f" + _clean(d.get("consignee_gst", "")) + "\x1f" + _clean(d.get("po_no", ""))   # purane QR mein ye nahi the - koi dikkat nahi
    raw = (head + "\x1d" + "\x1e".join(rows)).encode("utf-8")
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(raw) + co.flush()
    sig = hmac.new(_qr_secret(), comp, hashlib.sha256).digest()[:6]
    return base64.urlsafe_b64encode(sig + comp).decode().rstrip("=")

def lr_from_token(tok):
    b = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
    sig, comp = b[:6], b[6:]
    if not hmac.compare_digest(sig, hmac.new(_qr_secret(), comp, hashlib.sha256).digest()[:6]):
        raise ValueError("signature galat")
    do = zlib.decompressobj(-15)
    raw = do.decompress(comp, 20000).decode("utf-8")
    head, _, rest = raw.partition("\x1d")
    p = head.split("\x1f")
    d = {k: p[i] if i < len(p) else "" for i, k in enumerate(_F)}
    d["sign"] = (p[len(_F)] != "0") if len(p) > len(_F) else True
    d["wunit"] = p[len(_F) + 1] if len(p) > len(_F) + 1 and p[len(_F) + 1] else "KG"
    d["cunit"] = p[len(_F) + 2] if len(p) > len(_F) + 2 and p[len(_F) + 2] else "KG"
    d["consignor_gst"] = p[len(_F) + 3] if len(p) > len(_F) + 3 else ""
    d["consignee_gst"] = p[len(_F) + 4] if len(p) > len(_F) + 4 else ""
    d["po_no"] = p[len(_F) + 5] if len(p) > len(_F) + 5 else ""
    items = []
    for r in rest.split("\x1e") if rest else []:
        q = (r.split("\x1f") + ["", "", ""])[:3]
        items.append({"packages": q[0], "packing": q[1], "descr": q[2]})
    d["items"] = items
    d["packages"], d["packing"], d["descr"] = items_summary(items)
    return d

def lr_qr_payload(d):
    """APP_URL ho to QR mein LR kholne ka link, warna LR ki details ka text."""
    base = str(cfg("APP_URL")).strip().rstrip("/")
    if base:
        if not base.startswith("http"):
            base = "https://" + base
        url = base + "/?lr=" + lr_token(d)
        if len(url) > 520:
            url = base + "/?lr=" + lr_token(d, descr_max=40)
        return url
    return lr_qr_text(d)

def pdf_name(d):
    """PDF ki file ka naam = Consignor + LR number + date (search karna aasaan)."""
    import unicodedata
    def clean(x, n):
        t = "".join(ch if (unicodedata.category(ch)[0] in "LMN" or ch in " .-_") else " " for ch in str(x or ""))
        return re.sub(r"\s+", " ", t).strip(" .")[:n]
    try:
        ds = dt.date.fromisoformat(str(d.get("date"))).strftime("%d-%m-%Y")
    except Exception:
        ds = ""
    return " ".join(x for x in (clean(d.get("consignor"), 50), clean(d.get("lr_no"), 20), "" if d.get("consignor") else clean(d.get("truck"), 20), ds) if x) + ".pdf"

def fit_a4(pdf_bytes, landscape=True, margin=18):
    """Har page ko A4 par (printer ke kinare chhod kar) poora fit karo - koi column na kate."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return pdf_bytes
    src = fitz.open(stream=pdf_bytes, filetype="pdf")
    out = fitz.open()
    W, H = (842, 595) if landscape else (595, 842)
    for i in range(len(src)):
        r = src[i].rect
        sc = min((W - 2 * margin) / r.width, (H - 2 * margin) / r.height)
        w, h = r.width * sc, r.height * sc
        x0, y0 = (W - w) / 2, margin if not landscape else (H - h) / 2
        pg = out.new_page(width=W, height=H)
        pg.show_pdf_page(fitz.Rect(x0, y0, x0 + w, y0 + h), src, i)
    out.set_metadata(src.metadata or {})
    return out.tobytes(garbage=3, deflate=True)

def _auto_dl(data, fname, mime="application/pdf"):
    """Save ke baad PDF apne aap download (browser mein)."""
    import streamlit.components.v1 as components, time as _t
    b64 = base64.b64encode(data).decode()
    components.html(f"""<!-- {_t.time()} --><script>
(function(){{ const s = atob("{b64}"); const a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
let W = window; try {{ if (window.parent && window.parent.document) W = window.parent; }} catch (e) {{}}
const l = W.document.createElement("a"); l.href = W.URL.createObjectURL(new W.Blob([a], {{type: "{mime}"}})); l.download = {json.dumps(fname)};
l.style.display = "none"; W.document.body.appendChild(l); l.click(); setTimeout(() => l.remove(), 2000); }})();
</script>""", height=0)

def _defer_cb(key):
    """Button ka kaam agle run mein (taaza details ke saath) - taaki aakhri bhara box bhi save/PDF mein aaye."""
    st.session_state["_defer"] = key

def _run_defer(key, cb, args=(), dl=None):
    ss = st.session_state
    if dl is not None and ss.get("_autodl") == key:
        ss.pop("_autodl", None)
        _auto_dl(*dl)
        st.download_button("⬇️ Download na hua ho to yahan dabayein", dl[0], file_name=dl[1], mime=dl[2] if len(dl) > 2 else "application/pdf",
                           use_container_width=True, key="again_" + key)
    if ss.get("_defer") != key:
        return
    ss.pop("_defer", None)
    for m in ("msg2", "bmsg"):
        ss.pop(m, None)
    _before = {k: ss[k] for k in list(ss.keys()) if str(k).startswith(("msg", "bmsg"))}
    g = globals()
    _ob = g.get("open_bill_cb")
    if _ob:   # bill page kholna agle run ki shuruaat mein (menu ban chuka hai)
        g["open_bill_cb"] = lambda no, *a, **k: ss.__setitem__("_open_bill_next", no)
    try:
        r = cb(*args)
    finally:
        if _ob:
            g["open_bill_cb"] = _ob
    ok = r is True or (r is None and any(str(k).startswith(("msg", "bmsg")) and isinstance(v, (tuple, list)) and v and v[0] == "success"
                                         and _before.get(k) is not v for k, v in ss.items()))
    if dl is not None and ok:
        ss["_autodl"] = key
    st.rerun()

def print_button(pdf_bytes, label="🖨️ Print", key="p", auto=False):
    """Button dabate hi browser ka Print dialog khulta hai (PDF chhupi frame mein load hoti hai).
    Mobile par PDF naye tab mein khulti hai, wahan se Share > Print karein."""
    import streamlit.components.v1 as components
    b64 = base64.b64encode(pdf_bytes).decode()
    components.html(f"""
<style>
 body{{margin:0;font-family:"Source Sans Pro",sans-serif}}
 button{{width:100%;height:40px;border-radius:8px;border:1px solid rgba(49,51,63,.25);background:#fff;
   font-size:15px;cursor:pointer;color:#31333F}}
 button:hover{{border-color:#ff4b4b;color:#ff4b4b}}
</style>
<button id="b">{label}</button>
<script>
const b64 = "{b64}";
function blobUrl(){{
  const bin = atob(b64); const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([arr], {{type: "application/pdf"}}));
}}
document.getElementById("b").onclick = function(){{
  const url = blobUrl();
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)) {{ window.open(url, "_blank"); return; }}
  let f = document.getElementById("pf");
  if (f) f.remove();
  f = document.createElement("iframe");
  f.id = "pf"; f.style.position = "fixed"; f.style.width = "1px"; f.style.height = "1px";
  f.style.border = "0"; f.style.opacity = "0"; f.src = url;
  f.onload = function(){{
    setTimeout(function(){{
      try {{ f.contentWindow.focus(); f.contentWindow.print(); }}
      catch (e) {{ window.open(url, "_blank"); }}
    }}, 300);
  }};
  document.body.appendChild(f);
}};
if ({'true' if auto else 'false'} && !/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)) {{ document.getElementById("b").click(); }}
</script>""", height=44)

def pdf_to_png(pdf_bytes):
    try:
        try:
            import pymupdf as fz
        except ImportError:
            import fitz as fz
        doc = fz.open(stream=pdf_bytes, filetype="pdf")
        return doc[0].get_pixmap(dpi=140).tobytes("png")
    except Exception:
        return None

def _qr(text):
    """QR banata hai reportlab ke apne encoder se (koi extra library nahi chahiye)."""
    from reportlab.graphics.barcode import qrencoder
    q = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.L)
    q.addData(text)
    q.make()
    return q

def qr_matrix(text):
    q = _qr(text)
    n = q.getModuleCount()
    return [[bool(q.isDark(r, c)) for c in range(n)] for r in range(n)]

def qr_png(text, box=12, border=4):
    from PIL import Image
    m = qr_matrix(text)
    n = len(m)
    im = Image.new("1", ((n + 2 * border) * box,) * 2, 1)
    px = im.load()
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                for y in range((r + border) * box, (r + border + 1) * box):
                    for x in range((c + border) * box, (c + border + 1) * box):
                        px[x, y] = 0
    buf = io.BytesIO()
    im.convert("L").save(buf, "PNG")
    return buf.getvalue()

# ---------- LR ki kala: company ka naam, Hindi lines (vector), gaadi aur JARL watermark (photo) ----------
# File ke andar hi hai, taaki GitHub par alag files na daalni padein.
_ART_PATHS = (
    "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"
    "0VCDOg=="
)
_ART_TRUCK = (
    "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"
)
_ART_WM = (
    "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"
    "oooqkSwooopMaCiiikMKKKKAP//Z"
)

# ---------- PDF (Jhansi Ahmedabad Road Lines ki LR) ----------
# Code string mein hai taaki Streamlit ka 'magic' har draw call ka None screen par na chhape.
_PDF_SRC = r'''
from reportlab.lib.utils import simpleSplit, ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
_HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(_HERE, "logo.png")
SIGN = os.path.join(_HERE, "signature.png")
STAMP = os.path.join(_HERE, "stamp.png")   # rubber stamp (bill par sign ke saath)
_ART = json.loads(zlib.decompress(base64.b64decode(_ART_PATHS)))
K = 0.5                       # 1 photo pixel = 0.5 pt
TOP = -26                     # frame ke upar COPY ka naam likhne ki patti
PW, PH = 1600 * K, 1294 * K
PINK = (0.84, 0.075, 0.545); PURPLE = (0.66, 0.10, 0.55); INK = (0.10, 0.09, 0.09)
FB, FR, FX = "Helvetica-Bold", "Helvetica", "Helvetica-Bold"

def art_path(c, key, fx, fy):
    """Chhapi hui LR se liya gaya akar (company ka naam, Hindi lines) - saaf vector, kitna bhi bada karo."""
    p = c.beginPath()
    for cv in _ART[key]:
        x, y = cv[0]; p.moveTo(fx(x), fy(y))
        for s in cv[1:]:
            q = [fx(v) if i % 2 == 0 else fy(v) for i, v in enumerate(s)]
            if len(s) == 4:
                p.lineTo(*q[:2]); p.lineTo(*q[2:])
            else:
                p.curveTo(*q)
        p.close()
    c.drawPath(p, stroke=0, fill=1, fillMode=0)

def draw_name(c, x, y_top, w):
    """Company ka naam LR wale akshar mein (bill aur report ke liye). Oonchai wapas deta hai."""
    k = w / 1096.0
    if cfg("COMPANY_NAME") == DEFAULTS["COMPANY_NAME"]:
        c.setFillColorRGB(*PINK); art_path(c, "name", lambda v: x + (v - 252) * k, lambda v: y_top - (v - 57) * k)
    else:
        sz = 90 * k
        while stringWidth(cfg("COMPANY_NAME").upper(), "Times-Bold", sz) > w:
            sz -= 0.5
        c.setFillColorRGB(*PINK); c.setFont("Times-Bold", sz); c.drawCentredString(x + w / 2, y_top - 70 * k, cfg("COMPANY_NAME").upper())
    return 78 * k

def _jpg(b64):
    return ImageReader(io.BytesIO(base64.b64decode(b64)))

def _flow(words, widths, font, sz):
    """Shabdon ko lines mein baantta hai; har line ki chaudai alag ho sakti hai (aakhri chaudai aage bhi)."""
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if cur and stringWidth(t, font, sz) > widths[min(len(lines), len(widths) - 1)]:
            lines.append(cur); cur = w
        else:
            cur = t
    return lines + ([cur] if cur else [])

def make_pdf(d):
    """Jhansi Ahmedabad Road Lines ki LR - unki chhapi hui copy jaisi. Saare x,y us photo ke pixel hain."""
    NAME = cfg("COMPANY_NAME")
    MOB = [m.strip() for m in cfg("MOBILES").split(",") if m.strip()]
    BMOB = [m.strip() for m in cfg("BRANCH_MOBILES").split(",") if m.strip()]
    N = 82.0                  # Arial Narrow jaisi patli chaudai (%)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PW, PH))
    c.setTitle(f"LR {d.get('lr_no', '')}")
    X = lambda x: x * K
    Y = lambda y: PH - (y - TOP) * K
    def T(x, y, s, sz=26, f=FR, rgb=INK, al="l", maxw=None, hs=N):
        """sz aur maxw photo ke pixel mein; hs = akshar ki chaudai %."""
        s = str(s or "")
        if not s:
            return 0
        w = stringWidth(s, f, sz) * hs / 100
        if maxw and w > maxw:
            k = maxw / w
            if k < 0.8:                 # bahut lamba: size bhi chhota
                sz *= k / 0.8; k = 0.8
            hs *= k; w = stringWidth(s, f, sz) * hs / 100
        x0 = x - (w if al == "r" else w / 2 if al == "c" else 0)
        t = c.beginText(X(x0), Y(y)); t.setFont(f, sz * K); t.setHorizScale(hs); t.setFillColorRGB(*rgb)
        t.textOut(s); c.drawText(t)
        return w
    def P(x1, x2, y, s, sz=26, f=FR, rgb=INK):
        """Chhapa hua label: photo wali jagah aur chaudai mein bilkul fit."""
        T(x1, y, s, sz, f, rgb, hs=100.0 * (x2 - x1) / stringWidth(s, f, sz))
    def L(x1, y1, x2, y2, w=2.4):
        c.setStrokeColorRGB(*INK); c.setLineWidth(w * K); c.line(X(x1), Y(y1), X(x2), Y(y2))
    def DOTS(x1, x2, y):
        c.setStrokeColorRGB(*INK); c.setLineCap(1); c.setLineWidth(2.3 * K); c.setDash([0.01, 5.8 * K])
        c.line(X(x1), Y(y), X(x2), Y(y)); c.setDash(); c.setLineCap(0)
    def BOX(x1, y1, x2, y2, w=2.4):
        c.setStrokeColorRGB(*INK); c.setLineWidth(w * K); c.rect(X(x1), Y(y2), (x2 - x1) * K, (y2 - y1) * K, stroke=1, fill=0)
    IN = (0.03, 0.10, 0.42)   # bhari hui details gehre neele rang mein, chhapai kaali

    fr, lab, tot, adv, _bal = lr_money(d)
    net = round(tot - adv, 2)               # Freight + Labour - Advance
    ft = d.get("ftype") or ""
    truck_im, wm_im = _jpg(_ART_TRUCK), _jpg(_ART_WM)
    for COPY in lr_copy_list():   # har copy alag page
        c.setFillColorRGB(1, 1, 1); c.rect(0, 0, PW, PH, fill=1, stroke=0)
        if COPY:
            T(1597, -7, COPY, 20, FB, al="r")
        BOX(2.5, 2.5, 1597, 1265, 5)
        # ---------- header ----------
        c.drawImage(truck_im, X(16), Y(214), 208 * K, 144 * K)
        if os.path.exists(LOGO):
            c.drawImage(ImageReader(LOGO), X(227), Y(207), 88 * K, 55 * K, preserveAspectRatio=True, anchor="c", mask="auto")
        if cfg("GSTIN"):
            P(19, 101, 36, "GSTIN. :", 26); T(107, 36, cfg("GSTIN"), 26, FB, hs=81.5, maxw=200)
        if cfg("PAN"):
            P(19, 111, 66, "PAN No. :", 26); T(117, 66, cfg("PAN"), 26, FB, hs=81.5, maxw=140)
        c.setFillColorRGB(*PURPLE)
        for k_ in ("h1", "h2"):
            art_path(c, k_, X, Y)
        if cfg("JURISDICTION"):
            T(805.5, 36, f"All disputes Subject to {cfg('JURISDICTION')} Jurisdiction", 26, al="c", maxw=430, hs=81.5)
        if NAME == DEFAULTS["COMPANY_NAME"]:
            c.setFillColorRGB(*PINK); art_path(c, "name", X, Y)
        else:
            T(800, 130, NAME, 92, "Times-Bold", PINK, "c", maxw=1090, hs=100)
        T(800.5, 172, cfg("TAGLINE"), 26.5, FB, al="c", maxw=700, hs=100.0 * 683 / stringWidth(DEFAULTS["TAGLINE"], FB, 26.5))
        T(800.5, 202, cfg("COMPANY_ADDRESS"), 26.5, al="c", maxw=880, hs=100.0 * 861 / stringWidth(DEFAULTS["COMPANY_ADDRESS"], FR, 26.5))
        c.setFillColorRGB(*INK); art_path(c, "wa", X, Y)
        for i, m in enumerate(MOB[:3]):
            T(1578, 36 + 29.3 * i, m, 26, al="r", maxw=130, hs=81.5)
        if len(MOB) > 2:
            P(1396, 1454, 95, "Mob. :", 26)
        elif MOB:
            P(1346, 1404, 36, "Mob. :", 26)
        if cfg("BRANCH_OFFICE"):
            P(1355, 1458, 122, "Branch Office.:", 24); T(1578, 122, cfg("BRANCH_OFFICE"), 24, FB, al="r", maxw=114)
        for i, m in enumerate(BMOB[:2]):
            T(1578, 153 + 29 * i, m, 26, al="r", maxw=130, hs=81.5)
        P(1321, 1394, 193, "L.R. No", 26, FB)
        no = str(d["lr_no"])
        if len(BMOB) > 1 and len(no) <= 4:      # branch ke doosre number ke baayen
            T(1404, 194, no, 33, "Times-Bold", maxw=53, hs=100)
        else:                                   # lamba number: thoda neeche, poori jagah
            T(1402, 212 if len(BMOB) > 1 else 194, no, 28, "Times-Bold", maxw=186, hs=100)
        # ---------- date, gaadi, kahan se kahan ----------
        for x1, x2 in ((116, 760), (928, 1572.5)):
            BOX(x1, 221, x2, 281); BOX(x1, 288.5, x2, 348)
        P(39, 97, 259, "Date :", 26, FB); P(801, 909, 259, "Truck No. :", 26, FB)
        P(32, 97, 328, "From :", 26, FB); P(867, 909, 328, "To, :", 26, FB)
        try:
            dd = dt.date.fromisoformat(d["date"]).strftime("%d-%m-%Y")
        except ValueError:
            dd = d["date"]
        for x_, y_, v in ((134, 261, dd), (946, 261, d["truck"]), (134, 328, d["frm"]), (946, 328, d["to"])):
            T(x_, y_, v, 32, FB, IN, maxw=606, hs=88)
        # ---------- consignor / consignee ----------
        for x0, xn, x1, who, lb in ((36, 173, 766, "consignor", "Consignor M/s"), (835, 976, 1570, "consignee", "Consignee M/s")):
            P(x0, xn - 1, 388, lb, 26); DOTS(xn + 3, x1, 387); DOTS(x0 + 1, x1 - 2, 426); DOTS(x0 + 1, x1 - 2, 465)
            P(x0, x0 + 64, 507, "GSTIN", 26); DOTS(x0 + 73, x1 - 2, 505)
            T(x0 + 82, 502, str(d.get(who + "_gst") or "").strip().upper(), 27, FB, IN, maxw=500, hs=88)
            nm = re.sub(r"\s+", " ", str(d.get(who) or "")).strip()
            ad = re.sub(r"\s+", " ", str(d.get(who + "_addr") or "").replace("\n", ", ")).strip()
            w1, w2 = (x1 - xn - 12) / .86, (x1 - x0 - 10) / .86
            sz = 28.0
            while True:   # naam (zaroorat ho to 2 line) + address: 3 dotted line mein
                a_ = _flow(nm.split(), [w1, w2], FB, sz)
                sa = min(sz, 25.0)
                b_ = _flow(ad.split(), [w2], FR, sa)
                if len(a_) + len(b_) <= 3 or sz <= 13:
                    break
                sz -= 0.5
            if len(a_) + len(b_) > 3:
                keep = max(1, 3 - len(a_)); b_ = b_[:keep - 1] + [" ".join(b_[keep - 1:])]
            for i, ln in enumerate((a_ or [""]) + b_):
                T((xn + 8) if i == 0 else x0 + 4, (383, 422, 461)[min(i, 2)], ln, sz if i < len(a_) else sa, FB if i < len(a_) else FR, IN,
                  maxw=(w1 if i == 0 else w2) * .86, hs=86)
        # ---------- table ----------
        for y in (535, 602, 1113.5, 1162.5, 1221.5):
            L(3, y, 1597, y)
        L(118, 535, 118, 1114); L(636, 532, 636, 1048); L(896.5, 535, 896.5, 1114); L(1026.5, 535, 1026.5, 1114); L(1312.5, 535, 1312.5, 1114)
        P(33, 89, 562, "No. of", 26); P(20, 102, 591, "Package", 26)
        P(227, 566, 575, "DESCRIPTION (Said to be Contain)", 26)
        P(736, 801, 562, "Weight", 26); P(654, 713, 591, "Actual", 26); P(802, 882, 591, "Charged", 26)
        P(938, 983, 575, "Rate", 26)
        P(1135, 1227, 562, "FREIGHT", 26); P(1086, 1117, 591, "Rs.", 26); P(1259, 1275, 591, "P.", 26)
        P(1418, 1502, 575, "Remarks", 26)
        for y in (937, 995.5, 1054.5):
            L(1026.5, y, 1312.5, y)
        P(925, 997, 956, "Labour", 26, FB); P(925, 997, 986, "Charge", 26, FB); P(917, 1005, 1036, "Advance", 26, FB); P(936, 985, 1093, "Total", 26, FB)
        for x1, x2, y, s in ((1324, 1581, 643, "NOTE : COMPANY IS NOT"), (1353, 1553, 672, "RESPONSIBLE FOR"), (1346, 1560, 701, "BREAKAGE DAMAGE"),
                             (1401, 1505, 730, "LEAKAGE,"), (1363, 1543, 760, "FIRE & ACCIDENT")):
            P(x1, x2, y, s, 26)
        # ---------- maal ----------
        c.drawImage(wm_im, X(230), Y(848), 324 * K, 148 * K)
        items = d.get("items") or []
        rows, sz = [], 28
        for sz in (28, 26, 24, 22, 20, 18, 16, 14, 12):
            rows, n = [], 0
            for it in items:
                ln = simpleSplit(" - ".join(x for x in (it.get("packing", ""), it.get("descr", "")) if x), FB, sz, 494 / .86) or [""]
                rows.append((it.get("packages", ""), ln)); n += len(ln)
            if n * sz * 1.3 <= 232:
                break
        y = 612 + sz
        for pk, ln in rows:
            T(61, y, pk, max(sz, 14), FB, IN, "c", maxw=100, hs=88)
            for s in ln:
                T(130, y, s, sz, FB, IN, maxw=496, hs=86); y += sz * 1.3
        if len([1 for pk, _ in rows if pk]) > 1:      # kai item: kul package
            L(20, 1060, 102, 1060, 1.6); T(61, 1090, items_summary(items)[0], 26, FB, IN, "c", maxw=100, hs=88)
        # ---------- weight, rate, bhada ----------
        y = 640
        T(684, y, wtxt(d, "weight"), 27, FB, IN, "c", maxw=90, hs=86)
        T(842, y, wtxt(d, "cweight"), 27, FB, IN, "c", maxw=92, hs=86)
        rt, ru = num(d.get("rate")), d.get("runit")
        if rt:
            T(961, y, f"{rt:,.2f}".rstrip("0").rstrip("."), 27, FB, IN, "c", maxw=116, hs=86)
            T(961, y + 27, RATE_UNITS.get(ru, ""), 20, FR, IN, "c", maxw=116, hs=86)
        def money(yy, v):
            rs, _, ps = inr(abs(v)).partition(".")
            T(1212, yy, ("-" if v < 0 else "") + rs, 28, FB, IN, "r", maxw=178, hs=88); T(1267, yy, ps, 28, FB, IN, "c", hs=88)
        if fr:
            money(y, fr)
        if lab:
            money(976, lab)
        if adv:
            money(1034, adv)
        if tot or adv:
            money(1093, net)
        # ---------- bank ----------
        yb = 886
        for lb, x2, key in (("Bank Holder Name", 314, "BANK_HOLDER"), ("A/c No.", 214, "BANK_AC"), ("IFSC Code", 246, "BANK_IFSC"), ("Branch Name", 269, "BANK_BRANCH")):
            if cfg(key):
                P(151, x2, yb, lb, 25); T(320, yb, ":", 25); T(337, yb, cfg(key), 25, maxw=290, hs=79 if key == "BANK_HOLDER" else 70.5)
            yb += 32.6
        # ---------- delivery, gaadi wale ka advance ----------
        L(135.5, 998.5, 896.5, 998.5); L(135.5, 1047.5, 896.5, 1047.5); L(135.5, 1096.5, 896.5, 1096.5); L(135.5, 998.5, 135.5, 1096.5)
        P(151, 253, 1031, "Delivery at :", 26); T(264, 1031, d.get("delivery"), 26, FB, IN, maxw=362, hs=86)
        c.setFillColorRGB(*INK); art_path(c, "adv1", X, Y); art_path(c, "adv2", X, Y); DOTS(281, 463, 1076.5)
        if adv:
            T(371, 1072, inr(adv).replace(".00", "") + "/-", 27, FB, IN, "c", maxw=175, hs=88)
        # ---------- remarks khaana: baaki details + QR ----------
        extra = [("Inv. No.", d.get("invoice")), ("Value", d.get("value")), ("E-Way Bill", d.get("esugam")), ("PO No.", d.get("po_no"))]
        lines = [(f"{k_}: {v}", FB) for k_, v in extra if str(v or "").strip()]
        rem = re.sub(r"\s+", " ", str(d.get("remarks") or "")).strip()
        for sz in (23, 21, 19, 17, 15, 13, 11):
            out = [(s, f) for t_, f in lines + ([(rem, FB)] if rem else []) for s in simpleSplit(t_, f, sz, 262 / .84)]
            if len(out) * sz * 1.2 <= 142:
                break
        y = 768 + sz + 4
        for s, f in out:
            T(1324, y, s, sz, f, IN, maxw=264, hs=84); y += sz * 1.2
        try:    # QR: scan karne par LR
            mat = qr_matrix(lr_qr_payload(d)); nq = len(mat); qs = 172.0; cq = qs / nq; qx, qy = 1455 - qs / 2, 932
            c.setFillColorRGB(0, 0, 0)
            for r_, row_ in enumerate(mat):
                for k_, v_ in enumerate(row_):
                    if v_:
                        c.rect(X(qx + k_ * cq), Y(qy + (r_ + 1) * cq), cq * K + 0.1, cq * K + 0.1, stroke=0, fill=1)
        except Exception:
            pass
        # ---------- owner, driver, sign ----------
        P(36, 158, 1147, "Owners Name", 26); P(517, 573, 1147, "Mobile", 26); P(824, 940, 1147, "Drivers Name", 26); P(1300, 1356, 1147, "Mobile", 26)
        T(168, 1147, d.get("owner"), 26, FB, IN, maxw=338, hs=86); T(583, 1147, d.get("owner_mob"), 26, FB, IN, maxw=230, hs=86)
        T(950, 1147, d.get("driver"), 26, FB, IN, maxw=340, hs=86); T(1366, 1147, d.get("driver_mob"), 26, FB, IN, maxw=222, hs=86)
        P(36, 259, 1203, "Sign. of Owners/Drivers", 26); DOTS(263, 686, 1201); P(689, 837, 1203, "Sig. of Sender's", 26); DOTS(841, 1136, 1201)
        T(1584, 1202, "For - " + (NAME.title() if NAME.isupper() else NAME), 25.5, FB, PURPLE, "r", maxw=364, hs=88)
        signed = d.get("sign", True) and os.path.exists(SIGN)
        e = 104 if signed else 0      # sign ke liye neeche ki line thodi baayen, daayen kone mein jagah
        P(140 - e, 881 - e, 1251, "The Consignment note issued Subject to terms & Condition Printed overleaf To Pay Rs.", 25)
        L(882 - e, 1251, 1010 - e, 1251, 1.6)
        P(1010 - e, 1463 - e, 1251, "Only we are not responsible the leakage & Breakage.", 25)
        T(946 - e, 1248, "PAID" if ft == "Paid" else "TBB" if ft == "TBB" else (inr(net).replace(".00", "") if (tot or adv) else ""), 25, FB, IN, "c", maxw=122, hs=86)
        if signed:                    # company ke naam ke theek neeche
            c.drawImage(ImageReader(SIGN), X(1370), Y(1262), 220 * K, 58 * K, preserveAspectRatio=True, anchor="c", mask="auto")
        c.showPage()
    c.save()
    return fit_a4(buf.getvalue(), landscape=True, margin=14)   # A4 page par, kinaron se andar
'''
exec(compile(_PDF_SRC, 'pdf_code', 'exec'), globals())

def prep_png(data, ink=None, max_w=700):
    """Logo/signature ki photo ko transparent PNG banata hai (light ya kaale background se)."""
    from PIL import Image, ImageFilter, ImageDraw
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.width > 1100:
        im = im.resize((1100, int(im.height * 1100 / im.width)), Image.LANCZOS)
    if im.mode in ("RGBA", "LA") and im.getchannel("A").getextrema()[0] < 250:
        out = im.convert("RGBA")
    else:
        g = im.convert("L")
        mean = g.resize((1, 1), Image.BOX).getpixel((0, 0))
        if mean > 100:      # halka background (safed/copy ka kaagaz), gehri lakeer
            import numpy as np
            a = np.asarray(im.convert("RGB")).astype(np.float32)
            gg = a.mean(axis=2)
            gi = Image.fromarray(gg.astype(np.uint8))
            bg = np.asarray(gi.filter(ImageFilter.MaxFilter(23)).filter(ImageFilter.GaussianBlur(18))).astype(np.float32)
            al = np.clip((np.clip(bg - gg, 0, 255) - 38) / 45.0, 0, 1)
            al = al ** 0.7                               # halki lakeer thodi gehri
            strong = al > 0.8
            if ink:
                col = tuple(ink)                         # signature: tay kiya hua ink rang
            else:                                        # logo: photo ka apna rang (aam taur par kaala)
                col = tuple(int(x) for x in (np.median(a[strong], axis=0) if strong.sum() > 50 else (0, 0, 0)))
            out = Image.new("RGBA", im.size, col + (0,))
            out.putalpha(Image.fromarray((al * 255).astype(np.uint8)))
        else:               # kaala background, patli outline wali lakeer
            mask = g.point(lambda v: 255 if v > 8 else 0).filter(ImageFilter.MaxFilter(3))
            fl = mask.copy()
            ImageDraw.floodfill(fl, (0, 0), 128)
            filled = fl.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3))
            alpha = filled.filter(ImageFilter.GaussianBlur(1.2))
            out = Image.new("RGBA", im.size, tuple(ink or (10, 25, 140)) + (0,))
            out.putalpha(alpha)
    box = out.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    if box:
        m = 6
        out = out.crop((max(0, box[0] - m), max(0, box[1] - m), min(out.width, box[2] + m), min(out.height, box[3] + m)))
    if out.width > max_w:
        out = out.resize((max_w, int(out.height * max_w / out.width)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()

# ---------- WhatsApp par PDF bhejna (Meta WhatsApp Cloud API) ----------
def wa_ready():
    return bool(S.get("WA_TOKEN") and S.get("WA_PHONE_ID"))

def wa_number(raw):
    n = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return "91" + n if len(n) == 10 else n

def send_wa(pdf_bytes, fname, to, caption, summary):
    """PDF ko WhatsApp par bhejta hai. WA_TEMPLATE ho to approved template (kabhi bhi chalta hai),
    warna seedha document (sirf tab jab samne wale ne pichhle 24 ghante mein business number ko message kiya ho)."""
    import requests
    ver = S.get("WA_API_VERSION", "v25.0")
    base = f"https://graph.facebook.com/{ver}/{S['WA_PHONE_ID']}"
    head = {"Authorization": "Bearer " + str(S["WA_TOKEN"])}
    r = requests.post(base + "/media", headers=head, timeout=60,
                      data={"messaging_product": "whatsapp", "type": "application/pdf"},
                      files={"file": (fname, pdf_bytes, "application/pdf")})
    if r.status_code >= 300:
        raise RuntimeError("PDF upload fail: " + r.text[:300])
    media_id = r.json()["id"]
    to = wa_number(to)
    if S.get("WA_TEMPLATE"):
        msg = {"messaging_product": "whatsapp", "to": to, "type": "template",
               "template": {"name": S["WA_TEMPLATE"], "language": {"code": S.get("WA_LANG", "en")},
                            "components": [
                                {"type": "header", "parameters": [{"type": "document", "document": {"id": media_id, "filename": fname}}]},
                                {"type": "body", "parameters": [{"type": "text", "text": summary}]}]}}
    else:
        msg = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "document",
               "document": {"id": media_id, "filename": fname, "caption": caption}}
    r = requests.post(base + "/messages", headers=head, json=msg, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(r.text[:400])
    return r.json()

def wa_after_download(pdf_bytes, fname, to, caption, summary):
    try:
        send_wa(pdf_bytes, fname, to, caption, summary)
        st.session_state["msg2"] = ("success", f"PDF WhatsApp par {wa_number(to)} ko bhej diya gaya.")
    except Exception as e:
        st.session_state["msg2"] = ("error", f"WhatsApp par nahi gaya: {e}")

MIME = {"wav": "audio/wav", "mp3": "audio/mp3", "m4a": "audio/aac", "aac": "audio/aac",
        "ogg": "audio/ogg", "opus": "audio/ogg", "oga": "audio/ogg", "flac": "audio/flac"}

def do_fill():
    ss = st.session_state
    text = ss.get("spoken", "").strip()
    g = ss.get("audio_gen", 0)
    up, mic = ss.get(f"upl_{g}"), ss.get(f"mic_{g}")
    src = up or mic
    try:
        if not (S.get("GEMINI_API_KEY") or S.get("ANTHROPIC_API_KEY")):
            ss["msg"] = ("error", "API key nahi mili. .streamlit/secrets.toml mein GEMINI_API_KEY daalein, phir app dobara chalayein. Tab tak form haath se bhar sakte hain.")
            return
        if src is not None:
            data = src.getvalue()
            h = hash(data)
            if ss.get("last_audio") != h or not text:
                ext = (src.name.rsplit(".", 1)[-1].lower() if up else "wav")
                mime = MIME.get(ext, "audio/wav")
                fname = "voice." + ("ogg" if ext in ("opus", "oga") else ext)
                ss["spoken"] = text = transcribe(data, mime, fname)
                ss["last_audio"] = h
        if not text:
            ss["msg"] = ("warning", "Pehle bolein, audio file upload karein ya likhein.")
            return
        filled = apply(extract(text))
        empty = [LABEL[k] for k in ("consignor", "consignee", "frm", "to", "truck", "weight", "freight") if not ss["f_" + k]]
        if not get_items(ss):
            empty.insert(0, "Items")
        if filled:
            m = f"{len(filled)} field bhare: " + ", ".join(filled) + "."
            if empty:
                m += " Baaki haath se bharein: " + ", ".join(empty) + "."
            ss["msg"] = ("success", m + " Check karke theek karein.")
        else:
            ss["msg"] = ("warning", "Awaaz/text mein koi field nahi mila. Form haath se bhar sakte hain, ya dobara bolkar dekhein.")
    except Exception as e:
        ss["msg"] = ("error", f"Error: {e}")

def add_item():
    if st.session_state["n_items"] < MAXI:
        st.session_state["n_items"] += 1

def del_item():
    n = st.session_state["n_items"]
    if n > 1:
        for p in ("ipk", "ipack", "idesc"):
            st.session_state[f"f_{p}_{n - 1}"] = ""
        st.session_state["n_items"] = n - 1

def _lr_key_del(key):
    """Edit mein LR ka number badla (ya purane number mein space tha) to purani entry hatao."""
    sb = _sb()
    if sb:
        import requests
        _chk(requests.delete(sb[0] + "/rest/v1/" + TABLE, headers=sb[1], params={"lr_no": "eq." + str(key)}, timeout=20))
    else:
        with db() as c:
            c.execute("delete from lr where lr_no=?", (str(key),))
    st.cache_data.clear()


def save_current(d, auto=False):
    """LR ko save/update karta hai. auto=True: PDF download par apne aap."""
    ss = st.session_state
    no = str(d.get("lr_no", "")).strip()
    d = dict(d, lr_no=no)   # LR number ke aage-peeche ka space hata do
    _old_edit = ss.get("edit_lr")
    if not no or not (d["truck"] or (d["consignor"] and d["consignee"])):   # LR No. + Truck No. kaafi hai, baaki khaali chal jaata hai
        ss["msg2"] = ("warning" if auto else "error", "LR No. aur Truck No. zaroori hain" + (" - isliye LR save nahi hua." if auto else "."))
        return False
    try:
        if lr_exists(no) and _norm_no(_old_edit) != _norm_no(no):
            ss["msg2"] = ("error", f"LR {no} pehle se saved hai, naya save nahi hua. LR number badlein, ya 'Saved LR' se use edit karein.")
            return False
        was = _norm_no(_old_edit) == _norm_no(no)
        lr_save(d)
        if str(_old_edit or "").strip() and str(_old_edit) != no:   # number badla / purane mein space tha
            try:
                _lr_key_del(_old_edit)
            except Exception:
                pass
        ss["edit_lr"] = no
        ss["msg2"] = ("success", f"LR {no} " + ("update ho gaya." if was else "save ho gaya."))
        return True
    except Exception as e:
        ss["msg2"] = ("error", f"LR save nahi hua: {e}")
        return False

def save_print_cb(d):
    """Save + Print: pehle LR save, phir print khulega."""
    if save_current(d):
        st.session_state["do_print_lr"] = True

def dl_cb(d, *wa):
    save_current(d, auto=True)
    if wa:
        wa_after_download(*wa)

def edit_lr_cb(d):
    for _p in ("consignor", "consignee", "frm", "to", "truck"):   # dropdown khaali
        st.session_state["pick_" + _p] = None
    ss = st.session_state
    for k in KEYS:
        ss["f_" + k] = str(d.get(k, "") or "")
    items = d.get("items") or []
    ss["n_items"] = max(1, min(len(items), MAXI))
    for i in range(MAXI):
        it = items[i] if i < len(items) else {}
        ss[f"f_ipk_{i}"] = str(it.get("packages", "") or "")
        ss[f"f_ipack_{i}"] = str(it.get("packing", "") or "")
        ss[f"f_idesc_{i}"] = str(it.get("descr", "") or "")
    ss["f_ftype"] = d.get("ftype") if d.get("ftype") in FTYPES else "To Pay"
    ss["f_weight"] = wtxt(d, "weight")
    ss["f_sign"] = bool(d.get("sign", True))
    gm = gst_master()
    ss["f_cnor_gst"] = d.get("consignor_gst") or gm.get(_pkey(d.get("consignor")), "")
    ss["f_cnee_gst"] = d.get("consignee_gst") or gm.get(_pkey(d.get("consignee")), "")
    ss["f_po"] = d.get("po_no", "")
    ss["f_cnor_addr"] = d.get("consignor_addr", ""); ss["f_cnee_addr"] = d.get("consignee_addr", "")
    ss["f_rate"] = str(d.get("rate", "") or "")
    ss["f_runit"] = d.get("runit") if d.get("runit") in RATE_UNITS else "MT"
    try:
        ss["f_date"] = dt.date.fromisoformat(str(d.get("date")))
    except ValueError:
        ss["f_date"] = dt.date.today()
    ss["edit_lr"] = d["lr_no"]
    ss["page"] = "Naya LR"

def _lr_rate_cb():
    """LR form: Rate ya unit badla to Freight = Weight x Rate."""
    ss = st.session_state
    w, _u = bill_wt({"chwt": ss.get("f_chwt"), "weight": parse_wt(ss.get("f_weight", ""))[0]})
    a = rate_amount(w, ss.get("f_rate"), ss.get("f_runit"))
    if a is not None:
        ss["f_freight"] = f"{a:.2f}".rstrip("0").rstrip(".")

@st.fragment
def _party_block():
    """Consignor, Consignee, From, To, Truck: dropdown chunne par sirf ye hissa dobara chalta hai - jaldi select hota hai."""
    for who, gk in (("consignor", "f_cnor_gst"), ("consignee", "f_cnee_gst")):
        _pn = party_names()
        st.selectbox(f"📋 Saved {who} chunein", _pn, index=None, key="pick_" + who,
                     placeholder="Naam type karke dhoondhein, ya neeche naya naam likhein" if _pn else "LR save karte hi naam yahan aa jaayenge",
                     on_change=_party_pick_cb, args=(who,))
        n1, n2 = st.columns([2, 1])
        n1.text_input(who.capitalize(), key="f_" + who, on_change=_party_gst_cb, args=(who,))
        n2.text_input(f"{who.capitalize()} GSTIN", key=gk, on_change=_gst_upper_cb, args=(gk,),
                      placeholder="ek baar daalne par yaad rahega")
        st.text_input(f"{who.capitalize()} ka address", key=ADDR_K[who], placeholder="LR par naam ke neeche chhapega; ek baar daalne par yaad rahega")
        g = str(st.session_state.get(gk, "")).strip()
        if g and not GSTIN_RE.match(g):
            n2.caption("⚠️ GSTIN sahi nahi lag raha (15 akshar, jaise 09AECPY1239F1ZE)")
    c1, c2 = st.columns(2)
    _pl = place_names()
    for col_, k, lab in ((c1, "frm", "From"), (c2, "to", "To")):
        col_.selectbox(f"📋 Saved {lab} chunein", _pl, index=None, key="pick_" + k,
                       placeholder="Jagah type karke dhoondhein" if _pl else "LR save karte hi jagah yahan aa jaayegi", on_change=_place_pick_cb, args=(k,))
        col_.text_input(lab, key="f_" + k)
    c1, c2 = st.columns(2)
    _tn = truck_names()
    c1.selectbox("📋 Saved Truck chunein", _tn, index=None, key="pick_truck", placeholder="Gaadi number type karke dhoondhein" if _tn else "LR save karte hi gaadi yahan aa jaayegi",
                 on_change=_place_pick_cb, args=("truck",))
    c2.text_input("Truck No.", key="f_truck", placeholder="UP93AT1234", on_change=_truck_fill_cb)
    c1, c2 = st.columns(2)
    c1.text_input("Owner ka naam", key="f_owner"); c2.text_input("Owner Mobile", key="f_owner_mob")
    c1.text_input("Driver ka naam", key="f_driver"); c2.text_input("Driver Mobile", key="f_driver_mob")

def reset_form():
    for _p in ("consignor", "consignee", "frm", "to", "truck"):   # dropdown khaali
        st.session_state["pick_" + _p] = None
    st.session_state["edit_lr"] = None
    st.session_state["n_items"] = 1
    for i in range(MAXI):
        for p in ("ipk", "ipack", "idesc"):
            st.session_state[f"f_{p}_{i}"] = ""
    for k in KEYS:
        st.session_state["f_" + k] = ""
    st.session_state["f_ftype"] = "To Pay"
    st.session_state["f_cnor_gst"] = ""; st.session_state["f_cnee_gst"] = ""; st.session_state["f_po"] = ""
    st.session_state["f_cnor_addr"] = ""; st.session_state["f_cnee_addr"] = ""
    st.session_state["f_rate"] = ""; st.session_state["f_runit"] = "MT"
    st.session_state["spoken"] = ""
    st.session_state["last_audio"] = None
    # mic recording aur upload ki hui file bhi hatao: naya key = naya khaali widget
    _g = st.session_state.get("audio_gen", 0)
    for _k in (f"mic_{_g}", f"upl_{_g}"):
        st.session_state.pop(_k, None)
    st.session_state["audio_gen"] = _g + 1

# ---------- BILL / INVOICE (har LR ka ek bill, GST invoice format) ----------
GST_STATES = {"01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory"}
TAX_OPTS = {   # GST: RCM 5% ki table dikhe (total mein nahi judta) | Non GST: tax ka kuch nahi chhapta
    "RCM5": "GST (RCM 5%)",
    "NONE": "Non GST",
}

def tax_mode(v):
    """Purane bill/party mein 5%/12%/18% wala option tha - ab GST matlab RCM 5%."""
    v = str(v or "")
    return "RCM5" if v.startswith(("RCM", "FCM")) else "NONE"
TAX_RATE = {"NONE": 0, "RCM5": 5, "FCM5": 5, "FCM12": 12, "FCM18": 18}

def state_of(gstin, fallback=""):
    """GSTIN ke pehle 2 ank se state code. Na ho to fallback code."""
    g = str(gstin or "").strip()
    code = g[:2] if len(g) >= 2 and g[:2].isdigit() else str(fallback or "")
    return code, GST_STATES.get(code, "")

def inr(x):
    """Indian style: 1,23,456.00"""
    v = round(float(x or 0) + 1e-9, 2)
    neg = v < 0; v = abs(v)
    whole, dec = f"{v:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + "," + tail
    return ("-" if neg else "") + whole + "." + dec

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
def _w99(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))
def _w999(n):
    h, r = divmod(n, 100)
    return ((_ONES[h] + " Hundred" + (" " if r else "")) if h else "") + (_w99(r) if r else "")
def words_in(n):
    n = int(n)
    if n == 0:
        return "Zero"
    out = []
    for div, name in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        q, n = divmod(n, div)
        if q:
            out.append((words_in(q) if q > 99 else _w99(q)) + " " + name)
    if n:
        out.append(_w999(n))
    return " ".join(out)
def amount_words(x):
    v = round(float(x or 0) + 1e-9, 2)
    r, p = int(v), int(round((v - int(v)) * 100))
    return "INR " + words_in(r) + (f" and {words_in(p)} paise" if p else "") + " Only"

def tax_calc(b):
    """(rate, igst?, taxable, half/igst amount, total tax, grand total)"""
    mode = tax_mode(b.get("tax")); rate = TAX_RATE.get(mode, 0)
    taxable = num(b.get("amount"))
    comp = state_of(cfg("GSTIN"), HOME_STATE)[0]
    buyer = b.get("buyer_state") or comp
    igst = buyer != comp
    tax = round(taxable * rate / 100, 2)
    grand = taxable + (tax if mode.startswith("FCM") else 0)
    return rate, igst, taxable, tax, grand

def fmt_d(x):
    try:
        return dt.date.fromisoformat(str(x)).strftime("%d-%b-%y")
    except ValueError:
        return str(x or "")

# ---- chhoti key-value jagah (online: Supabase special row, laptop: settings) ----
def kv_get(key):
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + "/rest/v1/" + TABLE + f"?select=data&lr_no=eq.{key}", headers=sb[1], timeout=20)
        _chk(r)
        rows = r.json()
        return rows[0]["data"] if rows else ""
    with db() as c:
        r = c.execute("select v from settings where k=?", (key,)).fetchone()
    return r[0] if r and r[0] else ""

def kv_set(key, val):
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + "/rest/v1/" + TABLE + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": key, "data": val, "updated": "2000-01-01T00:00:00Z"})
        _chk(r)
        return
    with db() as c:
        c.execute("insert or replace into settings values(?,?)", (key, val))

PARTY_KEY = "__BILL_PARTIES__"
def bill_parties():
    try:
        return json.loads(kv_get(PARTY_KEY) or "{}")
    except Exception:
        return {}

def bill_party_save(name, addr, gstin, state, tax):
    if not str(name).strip():
        return
    p = bill_parties()
    rec = dict(p.get(_pkey(name), {}))
    rec.update({"name": str(name).strip(), "addr": addr, "gstin": str(gstin).strip().upper(), "state": state, "tax": tax})
    p[_pkey(name)] = rec
    kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()

def bill_party_delete(name):
    p = bill_parties()
    if p.pop(_pkey(name), None) is not None:
        kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear(); place_names.clear(); truck_names.clear()

def bill_numbers(skip_lr=None, rows=None):
    out = {}
    try:
        for x in (rows if rows is not None else lr_all(True)):
            b = x.get("bill") or {}
            if b.get("inv_no") and _norm_no(x["lr_no"]) != _norm_no(skip_lr):
                out[_norm_no(b["inv_no"])] = x["lr_no"]
    except Exception:
        pass
    return out

def next_bill_no():
    pre = cfg("BILL_PREFIX", "INV/")
    try:
        start = int(cfg("BILL_START", "1") or 1)
    except ValueError:
        start = 1
    best = None   # sabse bada (aakhri) bill number - prefix chahe jo ho
    for k in bill_numbers():
        m = re.search(r"(\d+)$", k)
        if m and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), k[:m.start()], len(m.group(1)))
    if best is None or best[0] < start:
        return f"{pre}{start}"
    n, p, w = best   # jaise aakhri 234 tha to 235 (aage ke 0 bhi wahi rahenge: 009 -> 010)
    return f"{p}{str(n + 1).zfill(w)}"

def lr_line(d):
    """Ek LR se bill ki ek line: LR no, description, quantity, amount."""
    qty = "1 Fixed"
    wt, wu = bill_wt(d)
    if wu in ("MT", "KG"):
        m = re.search(r"\d[\d,]*(?:\.\d+)?", wt)
        if m:
            qty = f"{m.group(0)} {wu}"
    descr = f"{d.get('consignor', '')} {d.get('frm', '')} TO {d.get('consignee', '')} {d.get('to', '')}"
    return {"lr_no": str(d.get("lr_no", "")), "descr": re.sub(r"\s+", " ", descr).strip().upper(), "qty": qty,
            "rate": str(d.get("rate", "") or ""),
            "runit": d.get("runit") if (d.get("runit") in ("MT", "KG", "FIXED") and num(d.get("rate"))) else (wu if wu in ("MT", "KG") else "FIXED"),
            "hamali": str(d.get("hamali", "") or ""),
            "amount": f"{lr_money(d)[2]:.2f}".rstrip("0").rstrip(".") if lr_money(d)[2] else ""}

RATE_UNITS = {"MT": "Per MT", "KG": "Per KG", "FIXED": "Fixed"}

def rate_txt(x):
    """Bill par rate: jaise '850.00/MT' ya '2.50/KG'; rate na ho to khaali."""
    r = num(x.get("rate"))
    if not r:
        return ""
    u = str(x.get("runit") or "").upper()
    return inr(r) + (f"/{u}" if u in ("MT", "KG") else "")

def rate_amount(qty, rate, unit):
    """Quantity x Rate (MT/KG badal kar). Fixed ho to rate hi amount. Na bane to None."""
    r = num(rate)
    if not r:
        return None
    unit = str(unit or "").upper()
    if unit == "FIXED":
        return round(r, 2)
    m = re.match(r"\s*([\d,]*\.?\d+)\s*([A-Za-z]*)", str(qty or ""))
    if not m:
        return None
    q = float(m.group(1).replace(",", "")); qu = m.group(2).upper()
    if qu == "MT" and unit == "KG":
        q *= 1000
    elif qu == "KG" and unit == "MT":
        q /= 1000
    return round(q * r, 2)

def bill_lines(d, b):
    """Bill ki saari lines (purane ek-LR wale bill ke liye bhi)."""
    ls = [x for x in (b.get("lines") or []) if isinstance(x, dict)]
    if ls:
        return ls
    return [{"lr_no": str(d.get("lr_no", "")), "descr": b.get("descr", ""), "qty": b.get("qty", ""),
             "rate": b.get("rate", ""), "runit": b.get("runit", ""), "hamali": b.get("hamali", ""), "amount": b.get("amount", "")}]

def qty_total(lines):
    """Sab line ka unit ek ho to jod (jaise 3 Fixed), warna khaali."""
    tot, unit = 0.0, None
    for ln in lines:
        m = re.match(r"\s*([\d,]*\.?\d+)\s*(.*)$", str(ln.get("qty", "") or ""))
        if not m:
            return ""
        u = m.group(2).strip().upper()
        if unit is None:
            unit = u
        elif u != unit:
            return ""
        tot += float(m.group(1).replace(",", ""))
    if unit is None:
        return ""
    u0 = next((re.match(r"\s*[\d,.]+\s*(.*)$", str(l.get("qty"))).group(1).strip() for l in lines), unit)
    return f"{tot:g} {u0}"

def _bill_defaults_lr(d):
    """LR se bill ke shuru ke details."""
    ln = lr_line(d)
    qty, descr = ln["qty"], ln["descr"]
    return {"lines": [ln], "lrs": [str(d.get("lr_no", ""))], "inv_no": next_bill_no(), "inv_date": str(dt.date.today()), "bill_to": "Consignor",
            "buyer": d.get("consignor", ""), "ship_same": True, "shipto": d.get("consignee", ""),
            "dn": d.get("lr_no", ""), "dn_date": str(d.get("date", "")), "disp_doc": d.get("lr_no", ""),
            "through": "BY TRUCK", "dest": d.get("to", ""), "vehicle": d.get("truck", ""),
            "ref": "", "order": "", "other": "", "lading": "", "remarks": "",
            "descr": descr, "hsn": "996791", "qty": qty,
            "hamali": ln["hamali"], "amount": ln["amount"], "sign": True}

def bill_defaults(d, *a, **k):
    """LR se bill ke shuru ke details (bina LR ho to sab khaali)."""
    b = _bill_defaults_lr(d, *a, **k)
    if is_nolr(d):
        if str(b.get("inv_no", "")).startswith(NOLR_PRE):   # bill no. LR no. se banta tha - bina LR mein naya number
            try:
                _u = {str((x.get("bill") or {}).get("inv_no", "")).strip().upper() for x in lr_all(True)}
            except Exception:
                _u = set()
            _n = 1
            while f"B-{_n}" in _u:
                _n += 1
            b["inv_no"] = f"B-{_n}"
        for k_ in ("buyer", "shipto", "dn", "disp_doc", "through", "dest", "vehicle", "descr", "qty", "amount", "rate", "lading"):
            if k_ in b:
                b[k_] = ""
        if "bill_to" in b:
            b["bill_to"] = "Doosri party"
        b["lines"] = [{"lr_no": d["lr_no"], "descr": "", "qty": "", "rate": "", "runit": "FIXED", "amount": ""}]
        b["lrs"] = [d["lr_no"]]
    return b

def _rupee(c, x, y, sz):
    """Rupee ka nishaan (Helvetica mein nahi hota), x,y = baseline ka baayan kona."""
    w = sz * 0.55; t = y + sz * 0.70
    c.setLineWidth(sz * 0.07); c.setStrokeColorRGB(0, 0, 0)
    c.line(x, t, x + w, t); c.line(x, t - sz * 0.22, x + w, t - sz * 0.22)
    p = c.beginPath(); p.moveTo(x, t); p.curveTo(x + w * 0.95, t, x + w * 0.95, t - sz * 0.42, x, t - sz * 0.42)
    c.drawPath(p, stroke=1, fill=0)
    c.line(x, t - sz * 0.42, x + w * 0.8, y)
    return w + sz * 0.25

BANK_FIELDS = [("BANK_HOLDER", "Bank Holder Name (LR aur bill par)", ""),
               ("BANK_NAME", "Bank ka naam (bill par chhapega, khaali = nahi)", ""),
               ("BANK_AC", "Bank A/c No.", ""),
               ("BANK_BRANCH", "Bank Branch", ""),
               ("BANK_IFSC", "IFSC Code", "")]

def bank_details():
    return [(lab, cfg(k, dflt).strip()) for (k, _l, dflt), lab in zip(BANK_FIELDS, ("A/c Holder", "Bank Name", "A/c No.", "Branch", "IFSC Code"))
            if cfg(k, dflt).strip()]

def stamp_parts():
    """Stamp ko do hisson mein kaato (upar naam, neeche Proprietor) - beech mein sign ki jagah."""
    from PIL import Image
    im = Image.open(STAMP).convert("RGBA")
    al, w_ = im.getchannel("A").tobytes(), im.width
    rows = [max(al[y * w_:(y + 1) * w_]) > 60 for y in range(im.height)]
    ys = [y for y, r in enumerate(rows) if r]
    cut = None
    for p, q in zip(ys, ys[1:]):
        if q - p > im.height * 0.08 and (cut is None or q - p > cut[1] - cut[0]):
            cut = (p, q)
    pieces = [im.crop((0, 0, im.width, cut[0] + 3)), im.crop((0, cut[1] - 3, im.width, im.height))] if cut else [im]
    out = []
    for pc in pieces:
        bio = io.BytesIO(); pc.save(bio, "PNG"); bio.seek(0); out.append((bio, pc.height))
    return out, im.width

def make_bill_pdf(d, b):
    """Bill / Invoice - LR ke gulabi rang mein, A4."""
    from reportlab.lib.utils import simpleSplit, ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth
    W, H = 595.0, 842.0
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Invoice {b.get('inv_no', '')}")
    BLUE, BLUE2, LINE = (0.985, 0.91, 0.955), (0.95, 0.79, 0.89), (0.42, 0.16, 0.34)
    NAVY, ORANGE, BLACK = (0.42, 0.07, 0.34), PINK, (0, 0, 0)
    B, R = "Helvetica-Bold", "Helvetica"
    X0, X1 = 16.0, 579.0
    XR = 352.0   # daayein khane ki shuruat
    Y = lambda y: H - y

    def T(x, y, s, sz=7.5, f=B, al="l", maxw=None, col=BLACK):
        s = str(s or "")
        if not s:
            return
        while maxw and stringWidth(s, f, sz) > maxw and sz > 4:
            sz -= 0.25
        c.setFillColorRGB(*col); c.setFont(f, sz)
        {"l": c.drawString, "c": c.drawCentredString, "r": c.drawRightString}[al](x, Y(y), s)
    def KV(x, y, k, v, maxw=200, sz=7.5):
        """'Label: value' - label neela, value kaala."""
        k = k + ":"
        T(x, y, k, sz, B, col=NAVY)
        T(x + stringWidth(k, B, sz) + 4, y, v, sz, B, maxw=max(20, maxw - stringWidth(k, B, sz) - 4))
    def L(x1, y1, x2, y2, w=0.6):
        c.setStrokeColorRGB(*LINE); c.setLineWidth(w); c.line(x1, Y(y1), x2, Y(y2))
    def BAND(y1, y2, col=BLUE, x1=X0, x2=X1):
        c.setFillColorRGB(*col); c.rect(x1, Y(y2), x2 - x1, y2 - y1, stroke=0, fill=1)
    def wrap(s, f, sz, w):
        out = []
        for part in str(s or "").split("\n"):
            out += simpleSplit(part, f, sz, w) or [""]
        return out

    COMPANY = cfg("COMPANY_NAME", "Your Transport Company")
    cg = str(cfg("GSTIN")).strip().upper()
    ccode, cstate = state_of(cg, HOME_STATE)
    rate, igst, taxable, tax, grand = tax_calc(b)
    mode = tax_mode(b.get("tax"))
    blines = bill_lines(d, b)
    lrs = b.get("lrs") or [str(d.get("lr_no", ""))]
    copies = [x.strip().upper() for x in str(cfg("BILL_COPIES", "ORIGINAL FOR RECIPIENT")).split(",") if x.strip()] or [""]

    for COPY in copies:
        c.setFillColorRGB(1, 1, 1); c.rect(0, 0, W, H, stroke=0, fill=1)
        BAND(10, 14)
        if COPY:
            T(X1, 24, f"({COPY})", 7.5, B, "r")
        T(W / 2, 33, "INVOICE", 10, B, "c", col=NAVY)

        # ---------- company patti ----------
        BAND(38, 106)
        c.setFillColorRGB(1, 1, 1); c.rect(X0, Y(106), X1 - X0, 68, stroke=0, fill=1)   # safed: LR jaisa
        c.drawImage(_jpg(_ART_TRUCK), X0 + 3, Y(103), 92, 63.7)
        if os.path.exists(LOGO):
            try:
                c.drawImage(ImageReader(LOGO), X1 - 72, Y(92), 66, 42, preserveAspectRatio=True, anchor="c", mask="auto")
            except Exception:
                pass
        draw_name(c, W / 2 - 183, Y(43), 384)
        T(W / 2 + 9, 80, cfg("TAGLINE").upper(), 9, FB, "c", maxw=380)
        yy = 90
        for ln in wrap(cfg("COMPANY_ADDRESS").upper().replace("\n", ", "), B, 7.5, 380)[:1]:
            T(W / 2 + 9, yy, ln, 7.5, B, "c", maxw=380); yy += 9.5
        mob = ", ".join(m.strip() for m in str(cfg("MOBILES")).split(",") if m.strip())
        info = "  |  ".join(x for x in (f"Mob: {mob}" if mob else "", cfg("EMAIL")) if x)
        if info:
            T(W / 2 + 9, min(yy, 103), info, 7.5, B, "c", maxw=380)
        BAND(106, 119, BLUE2)
        T(W / 2, 115.5, "      ".join(x for x in (f"GSTIN: {cg}" if cg else "", f"PAN: {cfg('PAN')}" if cfg("PAN") else "", f"State: {cstate}" if cstate else "") if x), 8, B, "c")
        L(X0, 106, X1, 106); L(X0, 119, X1, 119)

        # ---------- Buyer + Invoice ki details ----------
        def party(y0, label, name, addr, gstin, scode, with_gst=True):
            T(X0 + 6, y0, label, 7.5, B, col=NAVY)
            yv = y0 + 10
            T(X0 + 6, yv, str(name or "").upper(), 8, B, maxw=XR - X0 - 16); yv += 9.5
            for ln in wrap(str(addr or "").upper(), B, 7.2, XR - X0 - 16)[:4]:
                T(X0 + 6, yv, ln, 7.2, B); yv += 9
            sname = GST_STATES.get(scode or "", "")
            if sname:
                T(X0 + 6, yv, f"State Name: {sname}   Code: {scode}", 7.2, B); yv += 9
            if gstin and with_gst:
                KV(X0 + 6, yv, "GSTIN", gstin, 300, 7.2); yv += 9
            return yv
        y0 = 129
        ly = party(y0, "Buyer (Bill to)", b.get("buyer"), b.get("buyer_addr"), b.get("buyer_gstin"), b.get("buyer_state"))
        lrs = [x for x in (lr_show(x) for x in lrs) if x]   # bina LR wale bill mein LR No khaali
        lr_txt = ", ".join(lrs) if len(lrs) <= 4 else f"{lrs[0]} ... {lrs[-1]} ({len(lrs)} LR)"
        ry = y0
        for k, v in (("Invoice No.", b.get("inv_no")), ("Dated", fmt_d(b.get("inv_date"))), ("LR No.", lr_txt),
                     ("Buyer's Order No.", b.get("order")), ("Reference No. & Date.", b.get("ref"))):
            KV(XR, ry, k, v, X1 - XR - 6); ry += 10
        y1 = max(ly, ry) + 2
        L(X0, y1, X1, y1); L(XR - 8, 119, XR - 8, y1)

        # ---------- Consignee (neeli patti) ----------
        if b.get("ship_same", True):
            sn, sa, sg, ss_ = b.get("buyer"), b.get("buyer_addr"), b.get("buyer_gstin"), b.get("buyer_state")
        else:
            sn, sa, sg, ss_ = b.get("shipto"), b.get("ship_addr"), b.get("ship_gstin"), b.get("ship_state")
        h2 = 10 + 9.5 + 9 * len(wrap(str(sa or "").upper(), B, 7.2, XR - X0 - 16)[:4]) + (9 if GST_STATES.get(ss_ or "") else 0) + 6
        BAND(y1, y1 + h2)
        party(y1 + 10, "Consignee (Ship to)", sn, sa, sg, ss_, with_gst=False)
        if sg:
            KV(XR, y1 + 10, "GSTIN", sg, X1 - XR - 6)
        y2 = y1 + h2
        L(X0, y2, X1, y2)

        # ---------- Dispatch ----------
        left = (("Delivery Note", b.get("dn")), ("Delivery Note Date", fmt_d(b.get("dn_date"))), ("Dispatch Doc No.", b.get("disp_doc")),
                ("Dispatched through", b.get("through")))
        right = (("Destination", b.get("dest")), ("Motor Vehicle No.", b.get("vehicle")), ("Bill of Lading/LR-RR No.", b.get("lading")),
                 ("Other References", b.get("other")))
        yy = y2 + 10
        for (k1, v1), (k2, v2) in zip(left, right):
            KV(X0 + 6, yy, k1, v1, XR - X0 - 16); KV(XR, yy, k2, v2, X1 - XR - 6); yy += 10
        y3 = yy
        L(X0, y3, X1, y3)

        # ---------- Bill QR ----------
        QS = 92.0 if len(blines) <= 12 else 64.0   # bahut LR hon to QR chhota, items ko jagah
        XB = X0 + 150          # bank details yahan se (QR ke baju mein)
        XQ = X1 - QS - 12      # QR yahan se
        BAND(y3 + 6, y3 + 19, BLUE, X0, X0 + 120)
        T(X0 + 6, y3 + 15.5, "Bill QR", 9, B, col=NAVY)
        for k_, ln in enumerate(wrap("Is QR ko phone se scan karke ye bill dekhein.", R, 7.2, XB - X0 - 14)):
            T(X0 + 6, y3 + 34 + 9 * k_, ln, 7.2, R)
        for k_, ln in enumerate(wrap(f"Scan this QR to view invoice {b.get('inv_no', '')}.", R, 7.2, XB - X0 - 14)):
            T(X0 + 6, y3 + 58 + 9 * k_, ln, 7.2, R)
        bank = bank_details()
        bh = 0
        if bank:
            # bank details alag rang mein highlight: halka peela dabba, orange heading, value gehre laal bold
            HL, HEAD, VAL, BS = (1.0, 0.97, 0.86), PINK, (0.10, 0.10, 0.35), 7.8
            bw = XQ - XB - 18
            rows = []
            for k, v in bank:
                if k == "Branch":
                    rows.append(("Branch:", None))
                    rows += [(None, ln) for ln in wrap(v.upper(), B, BS, bw)[:4]]
                else:
                    rows.append((k, v.upper() if k != "Bank Name" else v))
            bh = 30 + 10 * len(rows)
            BAND(y3 + 1, y3 + bh - 2, HL, XB + 1, XQ - 7)
            BAND(y3 + 4, y3 + 19, HEAD, XB + 1, XQ - 7)
            T(XB + 6, y3 + 15, "COMPANY'S BANK DETAILS", 9, B, col=(1, 1, 1))
            yb = y3 + 31
            for k, v in rows:
                if v is None:
                    T(XB + 6, yb, k, BS, B, col=NAVY)
                elif k is None:
                    T(XB + 6, yb, v, BS, B, col=VAL)
                else:
                    T(XB + 6, yb, k + ":", BS, B, col=NAVY)
                    kw = stringWidth(k + ":", B, BS) + 4
                    T(XB + 6 + kw, yb, v, BS + (0.6 if k in ("A/c No.", "IFSC Code") else 0), B, col=VAL, maxw=bw - kw)
                yb += 10
            L(XB, y3, XB, y3 + max(QS + 8, bh)); L(XQ - 6, y3, XQ - 6, y3 + max(QS + 8, bh))
        try:
            _draw_qr(c, bill_qr_payload(d, b), X1 - QS - 8, y3 + 4, QS, H)
        except Exception:
            pass
        y4 = y3 + max(QS + 8, bh)

        # ---------- neeche se upar: footer, sign, declaration, remarks/bank, tax, words, total ----------
        FOOT = 830.0
        BAND(FOOT - 12, FOOT); T(W / 2, FOOT - 3.5, "This is a Computer Generated Invoice", 8, B, "c", col=NAVY)
        has_stamp = os.path.exists(STAMP)
        s_top = FOOT - 12 - (74 if has_stamp else 60)
        L(X0, s_top, X1, s_top); L(W / 2, s_top, W / 2, FOOT - 12)
        T(X0 + 6, s_top + 11, "Customer's Seal and Signature", 7.5, B, col=NAVY)
        if has_stamp:
            # rubber stamp: upar company ka naam, neeche Proprietor - beech mein jagah banakar sign Proprietor ke upar
            SW_ = 186.0
            try:
                parts, pw = stamp_parts()
                k_ = SW_ / pw
                sx = X1 - SW_ - 8
                (top, th), (bot, bh_) = parts[0], parts[-1]
                c.drawImage(ImageReader(top), sx, Y(s_top + 5 + th * k_), SW_, th * k_, mask="auto")
                c.drawImage(ImageReader(bot), sx, Y(FOOT - 15), SW_, bh_ * k_, mask="auto")
                g_top, g_bot = s_top + 5 + th * k_, FOOT - 15 - bh_ * k_   # sign ki jagah
            except Exception:
                g_top, g_bot = s_top + 20, FOOT - 30
            if b.get("sign", True) and os.path.exists(SIGN):
                try:
                    c.drawImage(ImageReader(SIGN), X1 - 8 - 120, Y(g_bot - 1), 110, g_bot - g_top - 2, preserveAspectRatio=True, anchor="c", mask="auto")
                except Exception:
                    pass
        else:
            T(X1 - 6, s_top + 11, f"for {comp_full().upper()}", 7.5, B, "r", maxw=W / 2 - 20, col=ORANGE)
            if b.get("sign", True) and os.path.exists(SIGN):
                try:
                    c.drawImage(ImageReader(SIGN), X1 - 160, Y(s_top + 49), 140, 34, preserveAspectRatio=True, anchor="c", mask="auto")
                except Exception:
                    pass
            T(X1 - 6, FOOT - 16, "Authorised Signatory", 7.5, B, "r", col=NAVY)
        d_top = s_top - 24
        T(X0 + 6, d_top + 9, "Declaration", 7.5, B, col=NAVY)
        T(X0 + 6, d_top + 19, "We declare that this invoice shows the actual price of the services described and that all particulars are true and correct.", 7, B, maxw=X1 - X0 - 12)
        bank = []   # bank details ab QR ke baju mein
        rem = re.sub(r"\s+", " ", str(b.get("remarks", "") or "")).strip()
        rb_h = 0
        if bank or rem:
            rl = wrap(rem.upper(), B, 7, X1 - X0 - 20)[:3] if rem else []
            rb_h = 14 + 9 * max(len(bank), len(rl), 1) + 4
            rb_top = d_top - rb_h
            L(X0, d_top, X1, d_top)
            if rem:
                T(X0 + 6, rb_top + 10, "Remarks", 7.5, B, col=NAVY)
                for k_, ln in enumerate(rl):
                    T(X0 + 6, rb_top + 20 + 9 * k_, ln, 7, B)
            if bank:
                T(XR, rb_top + 10, "Company's Bank Details", 7.5, B, col=NAVY)
                for k_, (k, v) in enumerate(bank):
                    KV(XR, rb_top + 20 + 9 * k_, k, v, X1 - XR - 6, 7)
            d_top = rb_top
        L(X0, d_top, X1, d_top)
        # tax analysis
        tx_top = d_top
        if mode != "NONE":
            th = 13 + 22 + 12 + 12 + 13 + (11 if mode.startswith("RCM") else 0)
            tx_top = d_top - th
            yt = tx_top
            BAND(yt, yt + 13); T(W / 2, yt + 9.5, "Tax Analysis", 8, B, "c", col=NAVY); L(X0, yt + 13, X1, yt + 13)
            yh = yt + 13
            if igst:
                cols = [X0, 300, 380, 430, 505, X1]
                heads = [("HSN/SAC", 0, 1), ("Taxable Value", 1, 2), ("IGST", 2, 4), ("Total Tax Amount", 4, 5)]
            else:
                cols = [X0, 250, 320, 355, 415, 450, 510, X1]
                heads = [("HSN/SAC", 0, 1), ("Taxable Value", 1, 2), ("CGST", 2, 4), ("SGST/UTGST", 4, 6), ("Total Tax Amount", 6, 7)]
            BAND(yh, yh + 22, (0.99, 0.95, 0.975))
            for lab, a_, b_ in heads:
                mid = (cols[a_] + cols[b_]) / 2
                if b_ - a_ == 2:
                    T(mid, yh + 9, lab, 7.3, B, "c", col=NAVY); L(cols[a_], yh + 11, cols[b_], yh + 11)
                    T((cols[a_] + cols[a_ + 1]) / 2, yh + 19, "Rate", 6.8, B, "c", col=NAVY)
                    T((cols[a_ + 1] + cols[b_]) / 2, yh + 19, "Amount", 6.8, B, "c", col=NAVY)
                else:
                    T(mid, yh + 14, lab, 7.3, B, "c", col=NAVY)
            half = round(tax / 2, 2); other = round(tax - half, 2)
            r1, r2 = yh + 22, yh + 34
            L(X0, r1, X1, r1); L(X0, r2, X1, r2); L(X0, r2 + 12, X1, r2 + 12)
            for xv in cols[1:-1]:
                L(xv, yh + (11 if xv in (cols[3],) or (not igst and xv == cols[5]) else 0), xv, r2 + 12)
            T(X0 + 6, r1 + 9, b.get("hsn"), 7.3, B)
            vals = ([inr(taxable), f"{rate:g}%", inr(tax), inr(tax)] if igst else
                    [inr(taxable), f"{rate / 2:g}%", inr(half), f"{rate / 2:g}%", inr(other), inr(tax)])
            for k_, v in enumerate(vals):
                T(cols[k_ + 2] - 4, r1 + 9, v, 7.3, B, "r")
            T(cols[1] - 6, r2 + 9, "Total", 7.5, B, "r")
            tvals = ([inr(taxable), "", inr(tax), inr(tax)] if igst else [inr(taxable), "", inr(half), "", inr(other), inr(tax)])
            for k_, v in enumerate(tvals):
                T(cols[k_ + 2] - 4, r2 + 9, v, 7.5, B, "r")
            yw = r2 + 12
            BAND(yw, yw + 13); L(X0, yw + 13, X1, yw + 13)
            KV(X0 + 6, yw + 9.5, "Tax Amount (in words)", amount_words(tax), X1 - X0 - 12, 7.5)
            if mode.startswith("RCM"):
                T(X0 + 6, yw + 22, "Amount of tax subject to Reverse Charge: Yes", 7.3, B, col=NAVY)
            L(X0, tx_top, X1, tx_top)
        # amount in words
        aw_top = tx_top - 14
        BAND(aw_top, tx_top); L(X0, aw_top, X1, aw_top)
        KV(X0 + 6, aw_top + 10, "Amount Chargeable (in words)", amount_words(grand), X1 - X0 - 60, 7.5)
        T(X1 - 6, aw_top + 10, "E. & O.E", 7.3, "Helvetica-BoldOblique", "r")
        tot_b, tot_t = aw_top, aw_top - 16

        # ---------- items ----------
        CX = [X0, 38, 84, 336, 384, 436, 500, X1]
        ih = y4 + 22
        BAND(y4, ih); L(X0, y4, X1, y4); L(X0, ih, X1, ih)
        for k_, (lab, a_) in enumerate((("Sl", 0), ("LR No.", 1), ("Description of Services", 2), ("HSN/SAC", 3),
                                         ("Quantity", 4), ("Rate", 5), ("Amount", 6))):
            T((CX[a_] + CX[a_ + 1]) / 2, y4 + 14, lab, 7.5, B, "c", col=NAVY)
        avail = tot_t - ih - 10
        pitch = None
        for fs in (8.5, 8, 7.5, 7, 6.5, 6, 5.5):
            lh = fs + 2.5
            wraps = [wrap(str(x.get("descr", "")).upper(), B, fs, CX[3] - CX[2] - 10)[:4]
                     + ([f"(Freight {inr(num(x.get('amount')) - num(x['hamali']))} + Labour {inr(num(x['hamali']))})"] if num(x.get("hamali")) else []) for x in blines]
            need = sum(max(1, len(w)) * lh + 4 for w in wraps)
            if need <= avail:
                break
        if need > avail:
            wraps = [w[:1] for w in wraps]; pitch = avail / max(1, len(blines))
        ly = ih + 6 + fs
        for i_, (x, w) in enumerate(zip(blines, wraps)):
            y_ = ly
            T((CX[0] + CX[1]) / 2, y_, str(i_ + 1), min(fs, 8), B, "c")
            T(CX[1] + 3, y_, lr_show(x.get("lr_no")), min(fs, 8), B, maxw=CX[2] - CX[1] - 5)
            for ln in (w or [""]):
                T(CX[2] + 5, ly, ln, fs, B); ly += lh
            T((CX[3] + CX[4]) / 2, y_, b.get("hsn"), min(fs, 8), B, "c", maxw=CX[4] - CX[3] - 4)
            T((CX[4] + CX[5]) / 2, y_, x.get("qty"), min(fs, 8), B, "c", maxw=CX[5] - CX[4] - 4)
            T((CX[5] + CX[6]) / 2, y_, rate_txt(x), min(fs, 8), B, "c", maxw=CX[6] - CX[5] - 4)
            T(X1 - 5, y_, inr(num(x.get("amount"))), fs, B, "r", maxw=X1 - CX[6] - 8)
            ly += 4
            if pitch:
                ly = y_ + pitch
        L(X0, tot_t, X1, tot_t)
        for xv in CX[1:-1]:
            L(xv, y4, xv, tot_b)
        T(CX[3] - 6, tot_t + 11, "Total", 8, B, "r", col=NAVY)
        T((CX[4] + CX[5]) / 2, tot_t + 11, qty_total(blines) if len(blines) > 1 else b.get("qty"), 8, B, "c", maxw=CX[5] - CX[4] - 4)
        gs = inr(grand); gsz = 9.5
        while stringWidth(gs, B, gsz) + gsz + 8 > X1 - CX[6] - 6 and gsz > 6:
            gsz -= 0.5
        gw = stringWidth(gs, B, gsz)
        T(X1 - 5, tot_t + 11.5, gs, gsz, B, "r")
        _rupee(c, X1 - 5 - gw - gsz, Y(tot_t + 11.5), gsz - 1)

        # bahar ka border
        c.setStrokeColorRGB(*LINE); c.setLineWidth(1.0); c.rect(X0, Y(FOOT), X1 - X0, FOOT - 38)
        c.showPage()
    c.save()
    return fit_a4(buf.getvalue(), landscape=False)   # A4 page par, kinaron se andar

# ---- Bill ka QR: scan karne par yahi bill khulta hai (LR wale QR jaisa) ----
_BF = ["inv_no", "inv_date", "buyer", "buyer_addr", "buyer_gstin", "buyer_state", "ship_same", "shipto", "ship_addr",
       "ship_gstin", "ship_state", "dn", "dn_date", "disp_doc", "through", "dest", "vehicle", "ref", "order", "other",
       "lading", "descr", "hsn", "qty", "amount", "tax", "sign", "rate", "runit", "hamali"]

def bill_token(d, b, addr_max=None):
    vals = []
    for k in _BF:
        v = b.get(k, "")
        if k in ("ship_same", "sign"):
            v = "1" if v in (True, "1", None) or (k == "ship_same" and v == "") else "0"
        v = _clean(v)
        if addr_max and k in ("buyer_addr", "ship_addr"):
            v = v[:addr_max]
        vals.append(v)
    ls = b.get("lines") or []
    if len(ls) > 1:   # kai LR wala bill: lines bhi (description chhoti)
        vals.append("\x1e".join("\x1d".join(_clean(x.get(k, ""))[:70 if k == "descr" else 40] for k in ("lr_no", "descr", "qty", "amount", "rate", "runit", "hamali")) for x in ls))
    raw = ("\x1f".join([_clean(d.get("lr_no", ""))] + vals)).encode("utf-8")
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(raw) + co.flush()
    sig = hmac.new(_qr_secret() + b"/bill", comp, hashlib.sha256).digest()[:6]
    return base64.urlsafe_b64encode(sig + comp).decode().rstrip("=")

def bill_from_token(tok):
    raw = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
    sig, comp = raw[:6], raw[6:]
    if not hmac.compare_digest(sig, hmac.new(_qr_secret() + b"/bill", comp, hashlib.sha256).digest()[:6]):
        raise ValueError("signature galat")
    p = zlib.decompressobj(-15).decompress(comp, 20000).decode("utf-8").split("\x1f")
    d = {"lr_no": p[0]}
    b = {k: (p[i + 1] if i + 1 < len(p) else "") for i, k in enumerate(_BF)}
    b["ship_same"] = b["ship_same"] != "0"; b["sign"] = b["sign"] != "0"
    if len(p) > len(_BF) + 1 and p[len(_BF) + 1]:
        b["lines"] = [dict(zip(("lr_no", "descr", "qty", "amount", "rate", "runit", "hamali"), x.split("\x1d"))) for x in p[len(_BF) + 1].split("\x1e")]
    return d, b

def bill_qr_payload(d, b):
    """APP_URL ho to bill kholne ka link, warna bill ki details ka text."""
    base = str(cfg("APP_URL")).strip().rstrip("/")
    if len(b.get("lrs") or []) > 12:   # bahut LR: chhota QR, isliye link ki jagah chhota text
        base = ""
    if base:
        if not base.startswith("http"):
            base = "https://" + base
        url = base + "/?bill=" + bill_token(d, b)
        if len(url) > 420:   # QR chhota aur aasaani se scan hone layak rahe
            url = base + "/?bill=" + bill_token(d, b, addr_max=60)
        if len(url) > 560:   # bahut saari LR: link ki jagah details ka text (QR saaf scan ho)
            base = ""
        if base:
            return url
    rate, igst, taxable, tax, grand = tax_calc(b)
    rows = [("Invoice", b.get("inv_no")), ("Date", fmt_d(b.get("inv_date"))), ("Party", b.get("buyer")),
            ("GSTIN", b.get("buyer_gstin")),
            ("LR", (lambda l: ", ".join(l) if len(l) <= 5 else f"{l[0]} ... {l[-1]} ({len(l)} LR)")([x for x in (lr_show(x) for x in (b.get("lrs") or [d.get("lr_no", "")])) if x])),
            ("Truck", b.get("vehicle") if len(b.get("lrs") or []) <= 5 else ""),
            ("Amount", "Rs " + inr(grand)), ("From", cfg("COMPANY_NAME"))]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)

def _draw_qr(c, text, x, ytop, size, H):
    mat = qr_matrix(text); n = len(mat); cq = size / n
    c.setFillColorRGB(1, 1, 1); c.rect(x - 2, H - ytop - size - 2, size + 4, size + 4, stroke=0, fill=1)   # safed patti taaki scan ho
    c.setFillColorRGB(0, 0, 0)
    for r_, row_ in enumerate(mat):
        for k_, v_ in enumerate(row_):
            if v_:
                c.rect(x + k_ * cq, H - (ytop + (r_ + 1) * cq), cq + 0.1, cq + 0.1, stroke=0, fill=1)

def bill_pdf_name(d, b):
    s = re.sub(r"[^A-Za-z0-9 ._-]+", " ", f"Bill {b.get('inv_no', '')} {b.get('buyer', '')}" + (f" LR {d.get('lr_no', '')}" if lr_show(d.get("lr_no")) else ""))
    return re.sub(r"\s+", "_", s.strip())[:120] + ".pdf"

def save_bill_print_cb(d, b):
    if save_bill(d, b):
        st.session_state["do_print_bill"] = True

def save_bill(d, b, auto=False):
    """Bill ko usi LR ke saath save karta hai, aur party ke details yaad rakhta hai."""
    ss = st.session_state
    if not str(b.get("inv_no", "")).strip():
        ss["bmsg"] = ("error", "Invoice No zaroori hai."); return False
    if not str(b.get("buyer", "")).strip():
        ss["bmsg"] = ("error", "Buyer (Bill to) ka naam zaroori hai."); return False
    used = bill_numbers(skip_lr=d["lr_no"])
    if _norm_no(b["inv_no"]) in used:
        ss["bmsg"] = ("error", f"Invoice No {b['inv_no']} pehle se LR {used[_norm_no(b['inv_no'])]} ke bill mein hai. Bill save nahi hua.")
        return False
    try:
        lrs = [x for x in (b.get("lrs") or [d["lr_no"]]) if x]
        prev = ((lr_get(d["lr_no"]) or {}).get("bill") or {}).get("lrs") or []
        for o in lrs[1:]:   # pakka karo ki ye LR kisi aur bill mein na ho
            od = lr_get(o) or {}
            bi = od.get("billed_in") or {}
            if od.get("bill") or (bi and _norm_no(bi.get("lr")) != _norm_no(d["lr_no"])):
                ss["bmsg"] = ("error", f"LR {o} pehle se doosre bill ({(od.get('bill') or bi).get('inv_no')}) mein hai. Bill save nahi hua.")
                return False
        nd = dict(d); nd["bill"] = b; nd["billed_in"] = None
        lr_save(nd)
        for o in lrs[1:]:
            od = lr_get(o)
            if od:
                od = dict(od); od["billed_in"] = {"inv_no": b["inv_no"], "lr": d["lr_no"]}; lr_save(od)
        for o in prev:   # bill se hatai gayi LR ka link hatao
            if o not in lrs and _norm_no(o) != _norm_no(d["lr_no"]):
                od = lr_get(o)
                if od and od.get("billed_in"):
                    od = dict(od); od["billed_in"] = None; lr_save(od)
        bill_party_save(b["buyer"], b.get("buyer_addr", ""), b.get("buyer_gstin", ""), b.get("buyer_state", ""), b.get("tax", "NONE"))
        if not b.get("ship_same", True):
            old = bill_parties().get(_pkey(b.get("shipto", "")), {})
            bill_party_save(b.get("shipto", ""), b.get("ship_addr", ""), b.get("ship_gstin", ""), b.get("ship_state", ""), old.get("tax", "NONE"))
        ss["bmsg"] = ("success", f"Bill {b['inv_no']} " + ("(bina LR)" if is_nolr(d) else f"(LR {', '.join(lrs)})") + " save ho gaya.")
        if is_nolr(d):
            ss["_nolr_next"] = d["lr_no"]; ss.pop("b_nolr_new", None)   # agli baar yahi bill chuna rahe
        return True
    except Exception as e:
        ss["bmsg"] = ("error", f"Bill save nahi hua: {e}")
        return False






def open_bill_cb(lr_no):
    bi = (lr_get(lr_no) or {}).get("billed_in") or {}
    if bi.get("lr"):
        lr_no = bi["lr"]   # ye LR kisi aur LR ke bill mein hai - wahi bill kholo
    st.session_state["bill_lr"] = lr_no
    st.session_state["b_for"] = None
    st.session_state["page"] = "🧾 Bill"

def bill_from_form_cb(d):
    """Naya LR page se: LR save karke uska bill kholo."""
    ss = st.session_state
    if not (_norm_no(d.get("lr_no")) in lr_numbers() and _norm_no(ss.get("edit_lr")) == _norm_no(d.get("lr_no"))):
        if not save_current(d):
            return
    open_bill_cb(d["lr_no"])

def _fill_party(prefix):
    """Party ka naam badla to uske yaad rakhe hue address/GSTIN/tax bhar do."""
    ss = st.session_state
    nm = _pkey(ss.get(f"b_{prefix}", ""))
    p = bill_parties().get(nm)
    if p:
        if p.get("name"):
            ss[f"b_{prefix}" if prefix == "buyer" else "b_shipto"] = p["name"]   # Parties list wala sahi naam
        ss[f"b_{prefix}_addr"] = p.get("addr", ""); ss[f"b_{prefix}_gstin"] = p.get("gstin", "")
        if p.get("state") in GST_STATES:
            ss[f"b_{prefix}_state"] = p["state"]
        if prefix == "buyer" and p.get("tax"):
            ss["b_tax"] = tax_mode(p["tax"])

def _lr_gst_into(prefix, gstin):
    """LR mein bhara GSTIN bill mein lagao (state bhi usi se)."""
    g = str(gstin or "").strip().upper()
    if g:
        ss = st.session_state
        ss[f"b_{prefix}_gstin"] = g
        code = state_of(g)[0]
        if code in GST_STATES:
            ss[f"b_{prefix}_state"] = code

def _bill_to_cb(d):
    ss = st.session_state
    ch = ss.get("b_bill_to")
    if ch == "Consignor":
        ss["b_buyer"] = d.get("consignor", "")
    elif ch == "Consignee":
        ss["b_buyer"] = d.get("consignee", "")
    if ch not in ("Consignor", "Consignee"):   # teesri party: naam khud likhein (ya saved party chunein)
        for k_ in ("b_buyer", "b_buyer_addr", "b_buyer_gstin"):
            ss[k_] = ""
        ss["b_tp_pick"] = None
    _fill_party("buyer")
    if ch in ("Consignor", "Consignee"):
        _lr_gst_into("buyer", d.get(ch.lower() + "_gst"))

def _set_line_state(x):
    ss = st.session_state; k = str(x.get("lr_no", ""))
    ss[f"bl_d_{k}"] = str(x.get("descr", "") or ""); ss[f"bl_q_{k}"] = str(x.get("qty", "") or "")
    ss[f"bl_a_{k}"] = str(x.get("amount", "") or "")
    ss[f"bl_r_{k}"] = str(x.get("rate", "") or ""); ss[f"bl_h_{k}"] = str(x.get("hamali", "") or "")
    u = str(x.get("runit") or "").upper()
    if u not in RATE_UNITS:
        m = re.search(r"(MT|KG)\b", str(x.get("qty", "")).upper())
        u = m.group(1) if m else "FIXED"
    ss[f"bl_u_{k}"] = u

def _rate_cb(k):
    """Rate / unit / quantity badla to Amount apne aap: Quantity x Rate."""
    ss = st.session_state
    a = rate_amount(ss.get(f"bl_q_{k}"), ss.get(f"bl_r_{k}"), ss.get(f"bl_u_{k}"))
    if a is not None:
        ss[f"bl_a_{k}"] = f"{a + num(ss.get(f'bl_h_{k}')):.2f}".rstrip("0").rstrip(".")

def _more_cb(d, byno):
    """Bill mein LR jodi/hatayi: nayi LR ki line bharo, dispatch details sab LR se."""
    ss = st.session_state
    lrs = [d["lr_no"]] + [x for x in ss.get("b_more", []) if x in byno]
    for k in lrs:
        if f"bl_d_{k}" not in ss:
            _set_line_state(lr_line(byno[k]))
    uniq = lambda vals: ", ".join(dict.fromkeys(v for v in vals if v))
    ss["b_dn"] = ss["b_disp_doc"] = ", ".join(lrs)
    ss["b_vehicle"] = uniq(byno[k].get("truck", "") for k in lrs)
    ss["b_dest"] = uniq(byno[k].get("to", "") for k in lrs)

def _load_bill_state(d):
    ss = st.session_state
    for k_ in [k_ for k_ in list(ss.keys()) if str(k_).startswith(("bl_d_", "bl_q_", "bl_a_", "bl_r_", "bl_u_", "bl_h_", "bl_show_"))]:
        del ss[k_]   # pichhle bill ki lines saaf
    b = dict(bill_defaults(d)); b.update(d.get("bill") or {})
    comp = state_of(cfg("GSTIN"), HOME_STATE)[0]
    for k in ("inv_no", "bill_to", "buyer", "shipto", "dn", "disp_doc", "through", "dest", "vehicle",
              "ref", "order", "other", "lading", "descr", "hsn", "qty", "amount", "remarks"):
        ss["b_" + k] = str(b.get(k, "") or "")
    for k, dflt in (("inv_date", dt.date.today()), ("dn_date", None)):
        try:
            ss["b_" + k] = dt.date.fromisoformat(str(b.get(k)))
        except ValueError:
            ss["b_" + k] = dflt or dt.date.today()
    ss["b_ship_same"] = bool(b.get("ship_same", True)); ss["b_sign"] = bool(b.get("sign", True))
    if ss["b_bill_to"] not in ("Consignor", "Consignee", "Doosri party"):
        ss["b_bill_to"] = "Consignor"
    for pre in ("buyer", "ship"):
        src = "buyer" if pre == "buyer" else "ship"
        ss[f"b_{pre}_addr"] = str(b.get(f"{src}_addr", "") or "")
        ss[f"b_{pre}_gstin"] = str(b.get(f"{src}_gstin", "") or "")
        ss[f"b_{pre}_state"] = b.get(f"{src}_state") if b.get(f"{src}_state") in GST_STATES else comp
    ss["b_tax"] = tax_mode(b.get("tax"))
    ls = bill_lines(d, b)
    ss["b_more"] = [str(x.get("lr_no")) for x in ls[1:] if x.get("lr_no")]
    for x in ls:
        _set_line_state(x)
    if not d.get("bill"):   # naya bill: party master se details, GSTIN LR se
        _fill_party("buyer")
        if ss["b_bill_to"] in ("Consignor", "Consignee"):
            _lr_gst_into("buyer", d.get(ss["b_bill_to"].lower() + "_gst"))
        p = bill_parties().get(_pkey(ss["b_shipto"]))
        if p:
            ss["b_ship_addr"] = p.get("addr", ""); ss["b_ship_gstin"] = p.get("gstin", "")
            if p.get("state") in GST_STATES:
                ss["b_ship_state"] = p["state"]
        _lr_gst_into("ship", d.get("consignee_gst"))
    ss["b_for"] = d["lr_no"]

def _gst_state_cb(prefix):
    ss = st.session_state
    g = str(ss.get(f"b_{prefix}_gstin", "")).strip().upper()
    ss[f"b_{prefix}_gstin"] = g
    code = state_of(g)[0]
    if code in GST_STATES:
        ss[f"b_{prefix}_state"] = code

def _tp_pick_cb():
    """Teesri party: saved party chuni to naam/address/GSTIN bhar do."""
    ss = st.session_state
    if ss.get("b_tp_pick"):
        ss["b_buyer"] = ss["b_tp_pick"]; _fill_party("buyer")

def _pn_list():
    try:
        return sorted({(p.get("name") or "").strip() for p in bill_parties().values() if (p.get("name") or "").strip()}, key=str.upper)
    except Exception:
        return []

B_MODE_LR, B_MODE_NOLR = "🚚 LR se bill", "📝 Bina LR ka bill (sirf Invoice)"

def _nolr_new_cb():
    st.session_state["b_nolr_new"] = NOLR_PRE + dt.datetime.now().strftime("%Y%m%d%H%M%S%f")
    st.session_state["b_nolr_pick"] = "__new__"; st.session_state["b_for"] = None

def bill_page():
    ss = st.session_state
    try:
        rows_all = lr_all(True)
    except Exception as e:
        st.error(f"Saved LR nahi mil paye: {e}"); return
    nl = {r["lr_no"]: r for r in rows_all if is_nolr(r)}
    if ss.get("bill_lr") in nl:   # Saved Bills se bina LR wala bill khola
        ss["b_mode"] = B_MODE_NOLR; ss["b_nolr_pick"] = ss["bill_lr"]; ss["bill_lr"] = None; ss["b_for"] = None
    st.radio("Bill kaise banayein?", [B_MODE_LR, B_MODE_NOLR], key="b_mode", horizontal=True,
             help="Kuch party ko LR nahi chahiye, sirf invoice - unke liye 'Bina LR ka bill' chunein.")
    if ss.get("b_mode") == B_MODE_NOLR:
        return _nolr_bill_page(nl)
    rows = [r for r in rows_all if not is_nolr(r)]
    if not rows:
        st.info("Pehle LR save karein, phir uska bill yahan banega. Bina LR ka bill banana ho to upar '📝 Bina LR ka bill' chunein."); return
    last = rows[0]["lr_no"]      # pehli baar wahi LR khule jo abhi-abhi save hua
    rows = lr_serial(rows); nos = [r["lr_no"] for r in rows]
    want = ss.get("bill_lr")
    if want in nos:
        ss["b_pick"] = want; ss["bill_lr"] = None
    if ss.get("b_pick") not in nos:
        ss["b_pick"] = last
    byno = {r["lr_no"]: r for r in rows}
    st.selectbox("Kis LR ka bill?", nos, key="b_pick",
                 format_func=lambda n: f"{n} | {byno[n]['consignor']} → {byno[n]['consignee']} | Rs {lr_money(byno[n])[2]:g}"
                                       + ("  ✅ Bill: " + str(byno[n]['bill'].get('inv_no')) if byno[n].get('bill') else "")
                                       + ("  🔗 Bill: " + str(byno[n]['billed_in'].get('inv_no')) if byno[n].get('billed_in') else ""))
    d = byno[ss["b_pick"]]
    bi = d.get("billed_in") or {}
    if bi.get("lr") in byno:
        st.info(f"LR {d['lr_no']} pehle se bill {bi.get('inv_no')} mein hai (LR {bi['lr']} ke saath).")
        st.button(f"🧾 Bill {bi.get('inv_no')} kholein", type="primary", on_click=open_bill_cb, args=(bi["lr"],))
        return
    _bill_body(d, rows, byno)

def _nolr_bill_page(nl):
    """Bina LR ka bill: party aur lines khud bharein."""
    ss = st.session_state
    opts = ["__new__"] + sorted(nl, key=lambda k: str((nl[k].get("bill") or {}).get("inv_date", "")), reverse=True)
    if ss.get("_nolr_next") in opts:   # abhi save hua bill hi chuna rahe
        ss["b_nolr_pick"] = ss.pop("_nolr_next")
    if ss.get("b_nolr_pick") not in opts:
        ss["b_nolr_pick"] = "__new__"
    if ss["b_nolr_pick"] == "__new__" and not ss.get("b_nolr_new"):
        ss["b_nolr_new"] = NOLR_PRE + dt.datetime.now().strftime("%Y%m%d%H%M%S%f")
    def _lab(k):
        if k == "__new__":
            return "➕ Naya bill (bina LR)"
        b_ = nl[k].get("bill") or {}
        return f"{b_.get('inv_no', '')} | {b_.get('buyer', '')} | {b_.get('inv_date', '')}"
    c1, c2 = st.columns([3, 1])
    c1.selectbox("Kaunsa bill?", opts, key="b_nolr_pick", format_func=_lab)
    c2.button("➕ Naya", use_container_width=True, on_click=_nolr_new_cb, key="b_nolr_newbtn")
    k = ss["b_nolr_pick"]
    if k == "__new__":
        d = {kk: "" for kk in KEYS}
        d.update({"lr_no": ss["b_nolr_new"], "no_lr": True, "items": [], "date": str(dt.date.today()), "sign": True})
    else:
        d = nl[k]
    _bill_body(d, [], {d["lr_no"]: d})

def _bill_body(d, rows, byno):
    ss = st.session_state
    nolr = is_nolr(d)
    if ss.get("b_for") != d["lr_no"] or "b_inv_no" not in ss:   # doosre page se laute to bhi bill dobara bharo
        _load_bill_state(d)
    if d.get("bill"):
        st.caption(f"Is LR ka bill {d['bill'].get('inv_no')} pehle se bana hai - badlaav karke dobara save/download kar sakte hain.")
    # kai LR ka ek bill: wahi LR jinka apna bill nahi hai aur jo kisi aur bill mein nahi judi
    def _free(r):
        if r["lr_no"] == d["lr_no"] or r.get("bill"):
            return False
        bi_ = r.get("billed_in") or {}
        return not bi_ or _norm_no(bi_.get("lr")) == _norm_no(d["lr_no"])
    free = [] if nolr else [r["lr_no"] for r in rows if _free(r)]
    ss["b_more"] = [x for x in ss.get("b_more", []) if x in free]
    st.multiselect("➕ Is bill mein aur LR jodein (ek se zyada LR ka ek bill)", free, key="b_more", on_change=_more_cb, args=(d, byno),
                   format_func=lambda n: f"{n} | {fmt_d(byno[n]['date'])} | {byno[n]['consignor']} → {byno[n]['consignee']} | Rs {lr_money(byno[n])[2]:g}")
    lrs = [d["lr_no"]] + list(ss.get("b_more", []))
    for k in lrs:
        if f"bl_d_{k}" not in ss:
            _set_line_state(lr_line(byno[k]))

    c1, c2 = st.columns(2)
    c1.text_input("Invoice No.", key="b_inv_no")
    c2.date_input("Bill Date", key="b_inv_date", format="DD-MM-YYYY")
    used = bill_numbers(skip_lr=d["lr_no"], rows=rows)
    if _norm_no(ss["b_inv_no"]) in used:
        st.warning(f"⚠️ Invoice No {ss['b_inv_no']} pehle se LR {used[_norm_no(ss['b_inv_no'])]} ke bill mein hai! Doosra number daalein.")

    st.markdown("**Buyer (Bill to)**")
    if nolr:
        ss["b_bill_to"] = 'Doosri party'
    else:
        st.radio("Bill kiske naam?", ["Consignor", "Consignee", "Doosri party"], key="b_bill_to", format_func=lambda o: "Teesri party (naam likhein)" if o in ("Doosri party", "Third Party") else o, horizontal=True,
                 on_change=_bill_to_cb, args=(d,))
    if st.session_state.get("b_bill_to") in ("Doosri party", "Third Party") and _pn_list():
        st.selectbox("📋 Saved party chunein (ya neeche naya naam likhein)", _pn_list(), index=None, key="b_tp_pick",
                     placeholder="Naam type karke dhoondhein", on_change=_tp_pick_cb)
    st.text_input("Party ka naam", key="b_buyer", on_change=_fill_party, args=("buyer",))
    st.text_area("Address", key="b_buyer_addr", height=80, placeholder="Address (har line alag)")
    g1, g2 = st.columns(2)
    g1.text_input("GSTIN", key="b_buyer_gstin", on_change=_gst_state_cb, args=("buyer",))
    g2.selectbox("State", list(GST_STATES), key="b_buyer_state", format_func=lambda k: f"{GST_STATES[k]} ({k})")

    st.checkbox("Consignee (Ship to) bhi yahi party hai", key="b_ship_same")
    if not ss["b_ship_same"]:
        st.markdown("**Consignee (Ship to)**")
        st.text_input("Ship to - naam", key="b_shipto", on_change=_fill_party, args=("ship",))
        st.text_area("Ship to - address", key="b_ship_addr", height=80)
        s1, s2 = st.columns(2)
        s1.text_input("Ship to - GSTIN", key="b_ship_gstin", on_change=_gst_state_cb, args=("ship",))
        s2.selectbox("Ship to - State", list(GST_STATES), key="b_ship_state", format_func=lambda k: f"{GST_STATES[k]} ({k})")

    st.markdown(f"**Bill ki lines** ({len(lrs)} LR)")
    for i, k in enumerate(lrs):
        if f"bl_u_{k}" not in ss:
            ss[f"bl_u_{k}"] = "FIXED"
        l0, l2, l4, l5, l6, l3 = st.columns([1.1, 1.2, 1, 1.1, 1, 1.3])
        l0.text_input("LR No." if not nolr else "Line", value=k if not nolr else str(i + 1), disabled=True, key=f"bl_show_{k}")
        l2.text_input("Quantity", key=f"bl_q_{k}", on_change=_rate_cb, args=(k,))
        l4.text_input("Rate Rs.", key=f"bl_r_{k}", on_change=_rate_cb, args=(k,), placeholder="jaise 850",
                      help="Rate daalte hi Amount apne aap ban jaata hai (Quantity x Rate). Amount haath se bhi badal sakte hain.")
        l5.selectbox("Rate kis par", list(RATE_UNITS), key=f"bl_u_{k}", format_func=RATE_UNITS.get, on_change=_rate_cb, args=(k,))
        l6.text_input("Labour Rs.", key=f"bl_h_{k}", on_change=_rate_cb, args=(k,), help="Amount mein jud jaata hai. Rate khaali ho to Amount haath se theek karein.")
        l3.text_input("Amount Rs.", key=f"bl_a_{k}")
        st.text_area(f"Description (LR {k})" if not nolr else "Description (kya kaam / saamaan, kahan se kahan)", key=f"bl_d_{k}", height=72)
    st.text_input("HSN/SAC", key="b_hsn")
    st.text_input("Remarks (bill par chhapega, na ho to khaali)", key="b_remarks")
    st.radio("GST", list(TAX_OPTS), key="b_tax", format_func=lambda k: TAX_OPTS[k], horizontal=True,
             help="GST: bill par RCM 5% ki tax table chhapegi (total mein nahi judta). Non GST: tax ka kuch nahi chhapega.")

    with st.expander("Dispatch details (LR se apne aap bhare hain)"):
        e1, e2 = st.columns(2)
        e1.text_input("Delivery Note", key="b_dn"); e2.date_input("Delivery Note Date", key="b_dn_date", format="DD-MM-YYYY")
        e1.text_input("Dispatch Doc No.", key="b_disp_doc"); e2.text_input("Dispatched through", key="b_through")
        e1.text_input("Destination", key="b_dest"); e2.text_input("Motor Vehicle No.", key="b_vehicle")
        e1.text_input("Reference No. & Date", key="b_ref"); e2.text_input("Other References", key="b_other")
        e1.text_input("Buyer's Order No.", key="b_order"); e2.text_input("Bill of Lading/LR-RR No.", key="b_lading")
    st.checkbox("✍️ Digital signature lagayein", key="b_sign")

    b = {k: ss["b_" + k] for k in ("inv_no", "bill_to", "buyer", "buyer_addr", "buyer_gstin", "buyer_state", "ship_same",
                                    "shipto", "ship_addr", "ship_gstin", "ship_state", "dn", "disp_doc", "through", "dest",
                                    "vehicle", "ref", "order", "other", "lading", "hsn", "tax", "sign", "remarks")}
    b["lines"] = [{"lr_no": k, "descr": re.sub(r"\s*\n\s*", " ", str(ss.get(f"bl_d_{k}", ""))).strip(), "qty": str(ss.get(f"bl_q_{k}", "")).strip(),
                   "rate": str(ss.get(f"bl_r_{k}", "")).strip(), "runit": ss.get(f"bl_u_{k}", "FIXED"),
                   "hamali": str(ss.get(f"bl_h_{k}", "")).strip(),
                   "amount": str(ss.get(f"bl_a_{k}", "")).strip()} for k in lrs]
    b["rate"], b["runit"], b["hamali"] = b["lines"][0]["rate"], b["lines"][0]["runit"], b["lines"][0]["hamali"]
    b["lrs"] = lrs
    b["descr"] = b["lines"][0]["descr"]
    b["qty"] = b["lines"][0]["qty"] if len(lrs) == 1 else qty_total(b["lines"])
    tot_ = round(sum(num(x["amount"]) for x in b["lines"]), 2)
    b["amount"] = f"{tot_:g}" if tot_ else ""
    b["inv_no"] = str(b["inv_no"]).strip()
    b["inv_date"] = str(ss["b_inv_date"]); b["dn_date"] = str(ss["b_dn_date"])
    rate, igst, taxable, tax, grand = tax_calc(b)
    msg = f"**Taxable: Rs {inr(taxable)}**"
    if b["tax"] != "NONE":
        msg += f"  |  {'IGST' if igst else 'CGST+SGST'} {rate:g}%: Rs {inr(tax)}" + ("  (RCM - total mein nahi juda)" if b["tax"].startswith("RCM") else "")
    st.write(msg + f"  |  **Bill Total: Rs {inr(grand)}**")

    pdf = make_bill_pdf(d, b)
    k1, k2 = st.columns(2)
    k1.button("💾 Save + 🧾 Bill PDF", use_container_width=True, type="primary", key="go_billpdf", on_click=_defer_cb, args=("go_billpdf",))
    _run_defer("go_billpdf", save_bill, (d, b, True), dl=(pdf, bill_pdf_name(d, b)))
    k2.button("💾 Save + 🖨️ Print", use_container_width=True, key="go_billprint", on_click=_defer_cb, args=("go_billprint",))
    _run_defer("go_billprint", save_bill_print_cb, (d, b))
    if ss.pop("do_print_bill", False):
        st.caption("Bill save ho gaya. Print window na khule (mobile par) to ye button dabayein:")
        print_button(pdf, "🖨️ Bill Print karein", "pbill", auto=True)
    if "bmsg" in ss:
        kind, txt = ss.pop("bmsg")
        getattr(st, kind)(txt)
    with st.expander("👁️ Bill ka preview"):
        try:
            st.image(pdf_to_png(pdf), use_container_width=True)
        except Exception as e:
            st.caption(f"Preview nahi bana: {e}")


# ---------- PARTIES: naam, GSTIN, address ek baar - LR aur Bill dono mein apne aap ----------
def _pt_load_cb():
    ss = st.session_state
    k = ss.get("pt_pick")
    p = bill_parties().get(k) if k and k != "__new__" else None
    ss["pt_name"] = (p or {}).get("name", ""); ss["pt_gstin"] = (p or {}).get("gstin", "")
    ss["pt_mob"] = (p or {}).get("mob", "")
    ss["pt_addr"] = (p or {}).get("addr", ""); ss["pt_tax"] = tax_mode((p or {}).get("tax"))

def _pt_save_cb():
    ss = st.session_state
    nm = str(ss.get("pt_name", "")).strip()
    g = re.sub(r"\s+", "", str(ss.get("pt_gstin", ""))).upper()
    if not nm:
        ss["ptmsg"] = ("error", "Party ka naam zaroori hai."); return
    if g and not GSTIN_RE.match(g):
        ss["ptmsg"] = ("error", f"GSTIN {g} sahi nahi lag raha (15 akshar, jaise 09AECPY1239F1ZE)."); return
    old = ss.get("pt_pick")
    try:
        if old and old not in ("__new__", _pkey(nm)):   # naam badla
            bill_party_delete(old)
        code = state_of(g)[0]
        prev = bill_parties().get(_pkey(nm), {})
        bill_party_save(nm, str(ss.get("pt_addr", "")).strip(), g, code if code in GST_STATES else prev.get("state", ""), ss.get("pt_tax", "NONE"))
        party_mob_save(nm, str(ss.get("pt_mob", "")).strip())
        ss["ptmsg"] = ("success", f"Party '{nm}' save ho gayi. Ab LR aur Bill mein iska GSTIN/address apne aap aayega.")
        ss["pt_pick"] = _pkey(nm)
    except Exception as e:
        ss["ptmsg"] = ("error", f"Save nahi hua: {e}")


def parties_page():
    import pandas as pd
    ss = st.session_state
    st.subheader("🏢 Parties (Consignor / Consignee / Bill wali party)")
    st.caption("Party ka naam, GSTIN aur address yahan ek baar daalein. LR form mein naam likhte hi GSTIN, aur Bill mein address + GSTIN apne aap aa jaayega. "
               "LR ya Bill save karne par bhi party yahan apne aap jud jaati hai.")
    try:
        parties = bill_parties()
    except Exception as e:
        st.error(f"Parties nahi mil payi: {e}"); return
    keys = sorted(parties, key=lambda k: parties[k].get("name", k))
    q = st.text_input("🔍 Party dhoondhein", key="pt_q").strip().lower()
    shown = [k for k in keys if not q or q in (parties[k].get("name", "") + " " + parties[k].get("gstin", "")).lower()]
    if shown:
        pick_table(pd.DataFrame([{"Party": parties[k].get("name", k), "GSTIN": parties[k].get("gstin", ""), "Mobile": parties[k].get("mob", ""),
                                    "State": GST_STATES.get(parties[k].get("state", ""), ""),
                                    "Address": str(parties[k].get("addr", "")).replace("\n", ", "),
                                    "Bill GST": TAX_OPTS.get(tax_mode(parties[k].get("tax")), "")} for k in shown]), [A_party(k) for k in shown], "tb1")
        st.caption(CLICK)
    st.write(f"**{len(keys)} party**")
    opts = ["__new__"] + keys
    if ss.get("pt_pick") not in opts:
        ss["pt_pick"] = "__new__"; _pt_load_cb()
    for k_ in ("pt_name", "pt_gstin", "pt_addr", "pt_mob"):
        ss.setdefault(k_, "")
    ss.setdefault("pt_tax", "NONE")
    st.selectbox("Nayi party jodein ya purani badlein", opts, key="pt_pick", on_change=_pt_load_cb,
                 format_func=lambda k: "➕ Nayi party" if k == "__new__" else f"✏️ {parties[k].get('name', k)}")
    with st.form("pt_form"):
        a, b = st.columns(2)
        a.text_input("Party ka naam", key="pt_name")
        b.text_input("GSTIN", key="pt_gstin", placeholder="na ho to khaali")
        st.text_input("Mobile (WhatsApp) - ledger bhejne ke liye", key="pt_mob")
        st.text_area("Address (bill par chhapega)", key="pt_addr", height=80)
        st.radio("Bill mein GST", list(TAX_OPTS), key="pt_tax", format_func=lambda k: TAX_OPTS[k], horizontal=True)
        st.form_submit_button("💾 Party save karein", type="primary", use_container_width=True, on_click=_pt_save_cb)
    if ss.get("pt_pick") not in (None, "__new__"):
        delete_ui("party", ss["pt_pick"], f"Party {parties[ss['pt_pick']].get('name', '')}")
    if "ptmsg" in ss:
        kind, txt = ss.pop("ptmsg"); getattr(st, kind)(txt)

# ---------- LR REGISTER (form se entry + software ki LR -> professional Excel) ----------
REG_KEY = "__LR_REGISTER__"

def reg_manual():
    try:
        return json.loads(kv_get(REG_KEY) or "[]")
    except Exception:
        return []

def reg_manual_save(rows):
    kv_set(REG_KEY, json.dumps(rows, ensure_ascii=False))

def reg_rows(include_saved=True):
    """Register ki saari lines: haath se jodi hui + software mein bani LR (ek LR do baar nahi)."""
    out, seen = [], set()
    if include_saved:
        try:
            for x in lr_all():
                out.append({"date": str(x.get("date", "")), "lr_no": x["lr_no"], "consignor": x.get("consignor", ""),
                            "consignee": x.get("consignee", ""), "frm": x.get("frm", ""), "to": x.get("to", ""),
                            "truck": x.get("truck", ""), "src": "Software"})
                seen.add(_norm_no(x["lr_no"]))
        except Exception:
            pass
    for i, m in enumerate(reg_manual()):
        if _norm_no(m.get("lr_no")) in seen:
            continue
        out.append(dict(m, src="Form", idx=i)); seen.add(_norm_no(m.get("lr_no")))
    def k(r):
        try:
            return (dt.date.fromisoformat(r["date"]), r["lr_no"])
        except ValueError:
            return (dt.date.max, r["lr_no"])
    return sorted(out, key=k)

def _xl_wrap_row(ws, r, cols_widths, base=18):
    """Lambe naam (jaise ek se zyada Consignor) agli line mein aa jaayein: wrap + row ki oonchai badhao."""
    import textwrap
    from openpyxl.styles import Alignment
    lines = 1
    for col, w in cols_widths:
        c = ws.cell(r, col)
        txt = str(c.value or "")
        if not txt:
            continue
        c.alignment = Alignment(horizontal=c.alignment.horizontal, vertical="center", wrap_text=True, indent=c.alignment.indent)
        cpl = max(4, int(w * 1.05) - 2)   # Arial 10 mein lagbhag itne akshar ek line mein
        n = sum(max(1, len(textwrap.wrap(part, cpl))) for part in txt.split("\n"))
        lines = max(lines, n)
    ws.row_dimensions[r].height = max(base, 13.5 * lines + 4)

def reg_xlsx(rows, period=""):
    """LR Register ki professional Excel (company naam, address, GSTIN ke saath)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    ORANGE, BLUE, BAND = "D6138B", "0D47A1", "F7F9FC"
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    wb = Workbook(); ws = wb.active; ws.title = "LR Register"
    HEADS = ["SN", "Date", "LR Number", "Name of Consignor", "Name of Consignee", "From", "To", "Truck Number"]
    KEYS_ = [None, "date", "lr_no", "consignor", "consignee", "frm", "to", "truck"]
    COLS = "ABCDEFGH"; LC = COLS[len(HEADS) - 1]; CENTER = (1, 2, 3, 8)
    for col, w in zip(COLS, (6, 12, 12, 32, 32, 16, 16, 15)):
        ws.column_dimensions[col].width = w
    def band(row, text, size, color, bold=True, fill=None, h=None):
        ws.merge_cells(f"A{row}:{LC}{row}"); c = ws[f"A{row}"]; c.value = text
        c.font = F(size=size, bold=bold, color=color); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if fill:
            for col in COLS:
                ws[f"{col}{row}"].fill = PatternFill("solid", fgColor=fill)
        if h:
            ws.row_dimensions[row].height = h
    band(1, comp_full().upper(), 18, ORANGE, h=30)
    band(2, cfg("COMPANY_ADDRESS").replace("\n", ", "), 10, "333333", bold=False, h=16)
    info = [x for x in (f"GSTIN: {cfg('GSTIN')}" if cfg("GSTIN") else "", f"Mob: {cfg('MOBILES')}" if cfg("MOBILES") else "", cfg("EMAIL")) if x]
    band(3, "     |     ".join(info), 9.5, "333333", bold=False, h=16)
    band(4, "LR REGISTER" + (f"   ({period})" if period else ""), 13, "FFFFFF", fill=BLUE, h=24)
    ws.row_dimensions[5].height = 6
    HDR, FIRST = 6, 7
    for i, h in enumerate(HEADS):
        c = ws.cell(HDR, i + 1, h)
        c.font = F(size=10.5, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=ORANGE)
        c.alignment = Alignment(horizontal="center", vertical="center"); c.border = box
    ws.row_dimensions[HDR].height = 22
    extra = 50   # aage haath se likhne ke liye khaali lines
    LAST = FIRST + len(rows) + extra - 1
    for n in range(len(rows) + extra):
        r = FIRST + n
        if n < len(rows):
            x = rows[n]
            ws.cell(r, 1, n + 1)
            try:
                ws.cell(r, 2, dt.date.fromisoformat(str(x.get("date"))))
            except ValueError:
                ws.cell(r, 2, str(x.get("date") or ""))
            for col in range(3, len(HEADS) + 1):
                ws.cell(r, col, str(x.get(KEYS_[col - 1]) or ""))
        else:
            ws.cell(r, 1, f'=IF(C{r}="","",MAX($A${FIRST}:A{r - 1})+1)')
        for col in range(1, len(HEADS) + 1):
            c = ws.cell(r, col); c.border = box; c.font = F(size=10)
            c.alignment = Alignment(horizontal="center" if col in CENTER else "left", vertical="center", indent=0 if col in CENTER else 1)
            if n % 2:
                c.fill = PatternFill("solid", fgColor=BAND)
            if col >= 3:
                c.number_format = "@"
        ws.cell(r, 2).number_format = "dd-mm-yyyy"
        ws.row_dimensions[r].height = 18
        if n < len(rows):
            _xl_wrap_row(ws, r, [(4, 32), (5, 32), (6, 16), (7, 16), (8, 15)])
    dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=True, showErrorMessage=True,
                        errorTitle="Date galat hai", error="Date dd-mm-yyyy mein likhein, jaise 10-12-2026")
    ws.add_data_validation(dv); dv.add(f"B{FIRST}:B{LAST}")
    ws.freeze_panes = f"A{FIRST}"; ws.auto_filter.ref = f"A{HDR}:{LC}{LAST}"
    ws.print_title_rows = f"{HDR}:{HDR}"; ws.print_area = f"A1:{LC}{LAST}"
    ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4; ws.page_margins.top = 0.5; ws.page_margins.bottom = 0.6
    ws.oddFooter.center.text = "Page &P of &N"; ws.oddFooter.right.text = cfg("COMPANY_NAME"); ws.oddFooter.right.size = 8
    ws.sheet_view.showGridLines = False
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def _reg_add_cb():
    ss = st.session_state
    no = str(ss.get("rg_lr", "")).strip()
    if not no:
        ss["rgmsg"] = ("error", "LR Number zaroori hai."); return
    if not (str(ss.get("rg_cnor", "")).strip() or str(ss.get("rg_cnee", "")).strip()):
        ss["rgmsg"] = ("error", "Consignor ya Consignee ka naam daalein."); return
    if any(_norm_no(r["lr_no"]) == _norm_no(no) and (ss.get("rg_edit") is None or r.get("idx") != ss["rg_edit"]) for r in reg_rows(True)):
        ss["rgmsg"] = ("error", f"LR {no} pehle se register mein hai. Dobara nahi joda."); return
    rows = reg_manual()
    _reg_put(rows, {"date": str(ss["rg_date"]), "lr_no": no, "consignor": str(ss.get("rg_cnor", "")).strip(),
                 "consignee": str(ss.get("rg_cnee", "")).strip(), "frm": str(ss.get("rg_frm", "")).strip(),
                 "to": str(ss.get("rg_place_to", "")).strip(), "truck": str(ss.get("rg_truck", "")).strip().upper()})
    try:
        reg_manual_save(rows)
        ss["rgmsg"] = ("success", f"LR {no} " + ("badal di gayi." if ss.get("rg_edit") is not None else "register mein jud gayi."))
        ss["rg_edit"] = None
        for k in ("rg_lr", "rg_cnor", "rg_cnee", "rg_frm", "rg_place_to", "rg_truck"):
            ss[k] = ""
    except Exception as e:
        ss["rgmsg"] = ("error", f"Save nahi hua: {e}")


def register_page():
    ss = st.session_state
    st.subheader("📒 LR Register")
    st.caption("Software mein bani LR apne aap register mein aati hain. Bahar (haath se) bani LR neeche form se jodein.")
    ss.setdefault("rg_date", dt.date.today())
    with st.form("rg_form"):
        a, b = st.columns(2)
        a.date_input("Date", key="rg_date", format="DD-MM-YYYY")
        b.text_input("LR Number", key="rg_lr")
        a.text_input("Name of Consignor", key="rg_cnor")
        b.text_input("Name of Consignee", key="rg_cnee")
        a.text_input("From", key="rg_frm")
        b.text_input("To", key="rg_place_to")
        a.text_input("Truck Number", key="rg_truck")
        st.form_submit_button("💾 Badlav save karein" if ss.get("rg_edit") is not None else "➕ Register mein jodein", type="primary", use_container_width=True, on_click=_reg_add_cb)
    if "rgmsg" in ss:
        kind, txt = ss.pop("rgmsg"); getattr(st, kind)(txt)

    rows_all = reg_rows(st.checkbox("Software mein bani LR bhi register mein dikhayein", value=True, key="rg_inc"))
    dates = []
    for r in rows_all:
        try:
            dates.append(dt.date.fromisoformat(r["date"]))
        except ValueError:
            pass
    f1, f2 = st.columns(2)
    d_from = f1.date_input("Kab se", value=min(dates) if dates else dt.date.today(), format="DD-MM-YYYY", key="rg_from")
    d_to = f2.date_input("Kab tak", value=max(dates + [dt.date.today()]), format="DD-MM-YYYY", key="rg_to")
    def inrange(r):
        try:
            return d_from <= dt.date.fromisoformat(r["date"]) <= d_to
        except ValueError:
            return True
    rows = [r for r in rows_all if inrange(r)]
    st.write(f"**{len(rows)} LR**  ({d_from.strftime('%d-%m-%Y')} se {d_to.strftime('%d-%m-%Y')})")
    if rows:
        import pandas as pd
        pick_table(pd.DataFrame([{"SN": i + 1, "Date": fmt_d(r["date"]), "LR Number": r["lr_no"], "Name of Consignor": r["consignor"],
                                    "Name of Consignee": r["consignee"], "From": r.get("frm", ""), "To": r.get("to", ""),
                                    "Truck Number": r["truck"], "Kahan se": r["src"]}
                                   for i, r in enumerate(rows)]), A_regs(rows), "tb2")
        st.caption(CLICK)
    period = f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}" if rows else ""
    st.download_button("📥 Excel Register download karein", reg_xlsx(rows, period),
                       file_name=f"LR_Register_{d_from.strftime('%d-%m-%Y')}_to_{d_to.strftime('%d-%m-%Y')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       type="primary", use_container_width=True)
    rk_reg_pdf(rows, period)

def _bill_table(df, acts):
    """List: line par click karke bill chunein; aakhri mein Edit / Delete."""
    st.caption("👇 List mein kisi bhi bill ki line par click karein, neeche uske Edit / PDF / Print button aa jayenge.")
    return sel_table(df, acts, "sb_table")


def _bill_pick_ui(shown, sel):
    """List click ya Bill number se ek bill chunein; kuch na chuna ho to None."""
    _click_wins(sel, "sb_jump", "_sb_last")
    j1, _j2 = st.columns([3, 1])
    jn = j1.text_input("Ya Bill number likhein", key="sb_jump", placeholder="Bill number").strip().upper()
    if jn:
        hit = [i for i, r in enumerate(shown) if str((r.get("bill") or {}).get("inv_no", "")).strip().upper() == jn]
        if not hit:
            j1.caption("Ye Bill number list mein nahi mila.")
            return None
        pick = hit[0]
    elif sel and sel[0] < len(shown):
        pick = sel[0]
    else:
        st.info("Upar list mein bill par click karein (ya Bill number likhein).")
        return None
    r_ = shown[pick]; b_ = r_.get("bill") or {}
    st.markdown(f"**Chuna gaya Bill: {b_.get('inv_no', '')}** | {b_.get('buyer', '')} | LR {r_.get('lr_no', '')}")
    return pick


def saved_bills_page():
    ss = st.session_state
    st.subheader("🗂️ Saved Bills")
    try:
        rows = [r for r in lr_all(True) if (r.get("bill") or {}).get("inv_no")]
    except Exception as e:
        st.error(f"Bills nahi mil paye: {e}"); return
    if not rows:
        st.info("Abhi koi bill save nahi hua. LR ka bill '🧾 Bill' section se banayein."); return
    def bdate(r):
        try:
            return dt.date.fromisoformat(str(r["bill"].get("inv_date")))
        except ValueError:
            return None
    q = st.text_input("🔍 Dhoondhein (Invoice No / Party / GSTIN / LR No / Truck)", key="sb_q").strip().lower()
    ds = [x for x in (bdate(r) for r in rows) if x]
    f1, f2 = st.columns(2)
    d_from = f1.date_input("Kab se", value=min(ds) if ds else dt.date.today(), format="DD-MM-YYYY", key="sb_from")
    d_to = f2.date_input("Kab tak", value=max(ds + [dt.date.today()]), format="DD-MM-YYYY", key="sb_to")
    def keep(r):
        b = r["bill"]; dd = bdate(r)
        if dd and not (d_from <= dd <= d_to):
            return False
        hay = " ".join(str(x) for x in (b.get("inv_no"), b.get("buyer"), b.get("buyer_gstin"), r["lr_no"], " ".join(b.get("lrs") or []), b.get("vehicle"), r.get("truck"))).lower()
        return q in hay if q else True
    shown = sorted([r for r in rows if keep(r)], key=lambda r: (bdate(r) or dt.date.min, str(r["bill"].get("inv_no"))), reverse=True)
    tot_t = tot_g = 0.0
    table = []
    for r in shown:
        b = r["bill"]; rate, igst, taxable, tax, grand = tax_calc(b)
        tot_t += taxable; tot_g += grand
        table.append({"Invoice No": b.get("inv_no"), "Date": fmt_d(b.get("inv_date")), "LR No": "Bina LR" if is_nolr(r) else ", ".join(b.get("lrs") or [r["lr_no"]]),
                      "Party (Bill to)": b.get("buyer"), "GSTIN": b.get("buyer_gstin", ""),
                      "GST": TAX_OPTS.get(tax_mode(b.get("tax")), ""), "Amount": inr(taxable),
                      "Tax (RCM)": inr(tax) if tax else "", "Bill Total": inr(grand)})
    st.write(f"**{len(shown)} bill**  |  Amount: Rs {inr(tot_t)}  |  Bill Total: Rs {inr(tot_g)}")
    if not shown:
        st.info("In filters mein koi bill nahi mila."); return
    import pandas as pd
    idx = _bill_pick_ui(shown, _bill_table(pd.DataFrame(table), [A_bill(r) for r in shown]))
    if idx is None:
        return
    r = shown[idx]; b = r["bill"]
    try:
        pdf = make_bill_pdf(r, b)
    except Exception as e:
        st.error(f"Bill PDF nahi bani: {e}"); return
    c1, c2 = st.columns(2)
    c1.button("✏️ Bill kholein / badlein", type="primary", use_container_width=True, on_click=open_bill_cb, args=(r["lr_no"],))
    c2.download_button("📄 Bill PDF download", pdf, file_name=bill_pdf_name(r, b), mime="application/pdf", use_container_width=True)
    p1, p2 = st.columns(2)
    with p1:
        print_button(pdf, f"🖨️ Bill {b.get('inv_no', '')} Print", "sbp")
    with p2:
        try:
            print_button(make_pdf(r), f"🖨️ LR {r['lr_no']} Print", "sbl")
        except Exception:
            pass
    with st.expander("👁️ Bill ka preview"):
        try:
            st.image(pdf_to_png(pdf), use_container_width=True)
        except Exception as e:
            st.caption(f"Preview nahi bana: {e}")
    delete_ui("bill", r["lr_no"], f"Bill {b.get('inv_no', '')}", f"Sirf bill hatega. LR {', '.join(b.get('lrs') or [r['lr_no']])} saved rahenge.")

# ---------- REPORTS: din-wise / mahine-wise LR report (screen + Excel) ----------
def _lr_date(r):
    try:
        return dt.date.fromisoformat(str(r.get("date")))
    except ValueError:
        return None

def report_data(d_from, d_to):
    rows = []
    for r in lr_all():
        dd = _lr_date(r)
        if dd and d_from <= dd <= d_to:
            rows.append(r)
    return sorted(rows, key=lambda r: (_lr_date(r), str(r["lr_no"])))

def _months(d_from, d_to):
    out, y, m = [], d_from.year, d_from.month
    while (y, m) <= (d_to.year, d_to.month):
        out.append(dt.date(y, m, 1)); m += 1
        if m == 13:
            y, m = y + 1, 1
    return out

def report_xlsx(rows, d_from, d_to):
    """3 sheet: Day-wise, Month-wise (dono formulas se LR Details par), aur LR Details."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    ORANGE, BLUE, BAND, TOT = "D6138B", "0D47A1", "F7F9FC", "FCE9F3"
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    MONEY = '#,##0.00;-#,##0.00;"-"'; CNT = '0;-0;"-"'
    period = f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}"
    wb = Workbook()

    def header(ws, title, ncol, widths):
        cols = [chr(65 + i) for i in range(ncol)]; lc = cols[-1]
        for col, w in zip(cols, widths):
            ws.column_dimensions[col].width = w
        def band(row, text, size, color, bold=True, fill=None, h=None):
            ws.merge_cells(f"A{row}:{lc}{row}"); c = ws[f"A{row}"]; c.value = text
            c.font = F(size=size, bold=bold, color=color); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if fill:
                for col in cols:
                    ws[f"{col}{row}"].fill = PatternFill("solid", fgColor=fill)
            if h:
                ws.row_dimensions[row].height = h
        band(1, comp_full().upper(), 16, ORANGE, h=26)
        band(2, cfg("COMPANY_ADDRESS").replace("\n", ", "), 9.5, "333333", bold=False, h=15)
        info = [x for x in (f"GSTIN: {cfg('GSTIN')}" if cfg("GSTIN") else "", f"Mob: {cfg('MOBILES')}" if cfg("MOBILES") else "") if x]
        band(3, "     |     ".join(info), 9, "333333", bold=False, h=15)
        band(4, f"{title}   ({period})", 12.5, "FFFFFF", fill=BLUE, h=22)
        ws.row_dimensions[5].height = 6
        ws.sheet_view.showGridLines = False
        ws.page_setup.paperSize = ws.PAPERSIZE_A4; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True; ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.oddFooter.center.text = "Page &P of &N"; ws.oddFooter.right.text = cfg("COMPANY_NAME"); ws.oddFooter.right.size = 8
        return cols

    def head_row(ws, heads, r=6):
        for i, h in enumerate(heads):
            c = ws.cell(r, i + 1, h); c.font = F(size=10, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=ORANGE); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = box
        ws.row_dimensions[r].height = 30

    def style_row(ws, r, n, ncol, center=(), fmt=None, total=False):
        for col in range(1, ncol + 1):
            c = ws.cell(r, col); c.border = box; c.font = F(size=10, bold=total)
            c.alignment = Alignment(horizontal="center" if col in center else ("right" if fmt and col in fmt else "left"), vertical="center", indent=0 if (col in center or (fmt and col in fmt)) else 1)
            if total:
                c.fill = PatternFill("solid", fgColor=TOT)
            elif n % 2:
                c.fill = PatternFill("solid", fgColor=BAND)
            if fmt and col in fmt:
                c.number_format = fmt[col]

    # ---- LR Details (pehle bana lete hain, baaki sheet isse formulas lete hain) ----
    det = wb.active; det.title = "LR Details"
    wd = header(det, "LR DETAILS", 15, (6, 11, 11, 26, 26, 13, 13, 13, 11, 10, 13, 12, 13, 13, 13))
    head_row(det, ["SN", "Date", "LR Number", "Consignor", "Consignee", "From", "To", "Truck No.", "Weight", "Freight Type",
                   "Freight (Rs)", "Labour (Rs)", "Freight + Labour (Rs)", "Advance (Rs)", "Balance (Rs)"])
    FIRST = 7
    for n, r in enumerate(rows):
        i = FIRST + n
        vals = [n + 1, _lr_date(r), str(r["lr_no"]), r.get("consignor", ""), r.get("consignee", ""), r.get("frm", ""), r.get("to", ""),
                r.get("truck", ""), wtxt(r), r.get("ftype", ""), num(r.get("freight")), num(r.get("hamali")), f"=K{i}+L{i}", num(r.get("advance"))]
        for col, v in enumerate(vals, 1):
            det.cell(i, col, v)
        det.cell(i, 15, f'=IF(J{i}="Paid",0,M{i}-N{i})')
        style_row(det, i, n, 15, center=(1, 2, 3, 8, 10), fmt={k: MONEY for k in range(11, 16)})
        det.cell(i, 2).number_format = "dd-mm-yyyy"
        _xl_wrap_row(det, i, [(4, 26), (5, 26), (6, 13), (7, 13), (8, 13), (9, 11)])
    last = FIRST + max(len(rows), 1) - 1
    tr = last + 1
    det.cell(tr, 1, "Total"); det.merge_cells(f"A{tr}:J{tr}")
    for col, L in ((11, "K"), (12, "L"), (13, "M"), (14, "N"), (15, "O")):
        det.cell(tr, col, f"=SUM({L}{FIRST}:{L}{last})")
    style_row(det, tr, 0, 15, center=(1,), fmt={k: MONEY for k in range(11, 16)}, total=True)
    det.freeze_panes = f"A{FIRST}"; det.auto_filter.ref = f"A6:O{last}"; det.print_title_rows = "6:6"
    det.page_setup.orientation = "landscape"
    RNG = lambda col: f"'LR Details'!${col}${FIRST}:${col}${last}"

    MH = [("Freight (Rs)", "K"), ("Labour (Rs)", "L"), ("Freight + Labour (Rs)", "M"), ("Advance (Rs)", "N"), ("Balance (Rs)", "O")]

    # ---- Day-wise ----
    dw = wb.create_sheet("Day-wise", 0)
    header(dw, "DAY-WISE LR REPORT", 9, (6, 13, 12, 10, 14, 13, 14, 14, 14))
    head_row(dw, ["SN", "Date", "Day", "No. of LR"] + [h for h, _ in MH])
    fm = {4: CNT, **{k: MONEY for k in range(5, 10)}}
    days = [d_from + dt.timedelta(days=k) for k in range((d_to - d_from).days + 1)]
    for n, day in enumerate(days):
        i = FIRST + n
        dw.cell(i, 1, n + 1); dw.cell(i, 2, day); dw.cell(i, 3, day.strftime("%A"))
        dw.cell(i, 4, f"=COUNTIFS({RNG('B')},B{i})")
        for k, (_, src) in enumerate(MH):
            dw.cell(i, 5 + k, f"=SUMIFS({RNG(src)},{RNG('B')},B{i})")
        style_row(dw, i, n, 9, center=(1, 2, 3, 4), fmt=fm)
        dw.cell(i, 2).number_format = "dd-mm-yyyy"
    dl = FIRST + len(days) - 1; t = dl + 1
    dw.cell(t, 1, "Total"); dw.merge_cells(f"A{t}:C{t}")
    for col in range(4, 10):
        dw.cell(t, col, f"=SUM({chr(64 + col)}{FIRST}:{chr(64 + col)}{dl})")
    style_row(dw, t, 0, 9, center=(1, 4), fmt=fm, total=True)
    dw.freeze_panes = f"A{FIRST}"; dw.print_title_rows = "6:6"; dw.page_setup.orientation = "portrait"

    # ---- Month-wise ----
    mw = wb.create_sheet("Month-wise", 1)
    header(mw, "MONTH-WISE LR REPORT", 8, (6, 17, 10, 14, 13, 14, 14, 14))
    head_row(mw, ["SN", "Month", "No. of LR"] + [h for h, _ in MH])
    fm = {3: CNT, **{k: MONEY for k in range(4, 9)}}
    months = _months(d_from, d_to)
    for n, m1 in enumerate(months):
        i = FIRST + n
        nxt = dt.date(m1.year + (m1.month == 12), m1.month % 12 + 1, 1)
        lo, hi = max(m1, d_from), min(nxt - dt.timedelta(days=1), d_to)
        mw.cell(i, 1, n + 1); mw.cell(i, 2, m1.strftime("%B %Y"))
        cond = f'{RNG("B")},">="&DATE({lo.year},{lo.month},{lo.day}),{RNG("B")},"<="&DATE({hi.year},{hi.month},{hi.day})'
        mw.cell(i, 3, f"=COUNTIFS({cond})")
        for k, (_, src) in enumerate(MH):
            mw.cell(i, 4 + k, f"=SUMIFS({RNG(src)},{cond})")
        style_row(mw, i, n, 8, center=(1, 2, 3), fmt=fm)
    ml = FIRST + len(months) - 1; t = ml + 1
    mw.cell(t, 1, "Total"); mw.merge_cells(f"A{t}:B{t}")
    for col in range(3, 9):
        mw.cell(t, col, f"=SUM({chr(64 + col)}{FIRST}:{chr(64 + col)}{ml})")
    style_row(mw, t, 0, 8, center=(1, 3), fmt=fm, total=True)
    mw.freeze_panes = f"A{FIRST}"; mw.page_setup.orientation = "portrait"
    wb.active = 0
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def reports_page():
    import pandas as pd
    st.subheader("📊 LR Reports")
    today = dt.date.today()
    fy0 = today.year if today.month >= 4 else today.year - 1
    mode = st.radio("Kis samay ki report?", ["Is mahina", "Mahina chunein", "Financial year", "Apni dates"], horizontal=True, key="rp_mode")
    if mode == "Is mahina":
        d_from, d_to = today.replace(day=1), today
    elif mode == "Mahina chunein":
        opts = []
        y, m = today.year, today.month
        for _ in range(24):
            opts.append(dt.date(y, m, 1)); m -= 1
            if m == 0:
                y, m = y - 1, 12
        m1 = st.selectbox("Mahina", opts, format_func=lambda x: x.strftime("%B %Y"), key="rp_month")
        nxt = dt.date(m1.year + (m1.month == 12), m1.month % 12 + 1, 1)
        d_from, d_to = m1, min(nxt - dt.timedelta(days=1), today) if m1 <= today else nxt - dt.timedelta(days=1)
    elif mode == "Financial year":
        fy = st.selectbox("Financial year", [fy0 - k for k in range(5)], format_func=lambda y: f"{y}-{str(y + 1)[2:]} (Apr {y} - Mar {y + 1})", key="rp_fy")
        d_from, d_to = dt.date(fy, 4, 1), min(dt.date(fy + 1, 3, 31), today)
    else:
        c1, c2 = st.columns(2)
        d_from = c1.date_input("Kab se", value=today.replace(day=1), format="DD-MM-YYYY", key="rp_from")
        d_to = c2.date_input("Kab tak", value=today, format="DD-MM-YYYY", key="rp_to")
        if d_to < d_from:
            st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return
    try:
        rows = report_data(d_from, d_to)
    except Exception as e:
        st.error(f"LR nahi mil paye: {e}"); return
    mm = [lr_money(r) for r in rows]
    fr, adv, bal = (sum(x[k] for x in mm) for k in (2, 3, 4))
    st.caption(f"{d_from.strftime('%d-%m-%Y')} se {d_to.strftime('%d-%m-%Y')}")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Kul LR", len(rows)); k2.metric("Freight + Labour", f"₹ {inr(fr)}"); k3.metric("Advance", f"₹ {inr(adv)}"); k4.metric("Balance", f"₹ {inr(bal)}")
    if not rows:
        st.info("Is samay mein koi LR nahi bani.")
    t1, t2, t3 = st.tabs(["📅 Day-wise", "🗓️ Month-wise", "📄 LR list"])
    def group(kf):
        g = {}
        for r, x in zip(rows, mm):
            v = g.setdefault(kf(_lr_date(r)), [0, 0.0, 0.0, 0.0, 0.0, 0.0]); v[0] += 1
            for k in range(5):
                v[k + 1] += x[k]
        return sorted(g.items())
    mny = lambda v: dict(zip(("Freight", "Labour", "Freight + Labour", "Advance", "Balance"), map(inr, v[1:])))
    with t1:
        st.dataframe(pd.DataFrame([{"Date": dd.strftime("%d-%m-%Y"), "Day": dd.strftime("%A"), "No. of LR": v[0], **mny(v)}
                                   for dd, v in group(lambda x: x)]), hide_index=True, use_container_width=True)
        st.caption("Screen par sirf LR wale din. Excel mein poore samay ka har din aata hai.")
    with t2:
        st.dataframe(pd.DataFrame([{"Month": k.strftime("%B %Y"), "No. of LR": v[0], **mny(v)}
                                   for k, v in group(lambda x: x.replace(day=1))]), hide_index=True, use_container_width=True)
    with t3:
        pick_table(pd.DataFrame([{"Date": _lr_date(r).strftime("%d-%m-%Y"), "LR No": r["lr_no"], "Consignor": r.get("consignor", ""),
                                    "Consignee": r.get("consignee", ""), "From": r.get("frm", ""), "To": r.get("to", ""),
                                    "Truck": r.get("truck", ""), "Freight + Labour": inr(lr_money(r)[2])} for r in rows]), [A_lr(r) for r in rows], "tb3")
        st.caption(CLICK)
    st.download_button("📥 Excel Report download karein (Day-wise + Month-wise + LR Details)", report_xlsx(rows, d_from, d_to),
                       file_name=f"LR_Report_{d_from.strftime('%d-%m-%Y')}_to_{d_to.strftime('%d-%m-%Y')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", use_container_width=True)
    rk_lr_pdf(rows, d_from, d_to)

# ---------- TRUCK REPORT: gaadi number daalo -> us gaadi mein lade saare LR ----------
def truck_rows(tk, d_from=None, d_to=None):
    """Ek gaadi ke LR, purani date pehle. UP-93 A 1234 aur up93a1234 ek hi gaadi hai."""
    out = []
    for r in lr_all():
        if tk and truck_key(r.get("truck")) == tk:
            dd = _lr_date(r)
            if d_from and (not dd or not (d_from <= dd <= d_to)):
                continue
            out.append(r)
    return sorted(out, key=lambda r: (_lr_date(r) or dt.date.min, str(r["lr_no"]).zfill(12)))

def lr_goods(r):
    return "; ".join(" ".join(x for x in (it.get("packages"), it.get("packing"), it.get("descr")) if x) for it in (r.get("items") or []))

def truck_totals(rows):
    m = [lr_money(r) for r in rows]
    return {"n": len(rows), "pk": sum(num(items_summary(r.get("items") or [])[0]) for r in rows), "kg": sum(lr_kg(r) for r in rows),
            "tot": sum(x[2] for x in m), "adv": sum(x[3] for x in m),
            "topay": sum(x[4] for r, x in zip(rows, m) if r.get("ftype") == "To Pay")}

def truck_pdf(truck, rows, period, amounts=True):
    """Gaadi ka loading report, A4 aadi."""
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image as RLImage
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib import colors
    from xml.sax.saxutils import escape
    st_ = lambda sz, f=FB, col=colors.black, al=0: ParagraphStyle("x", fontName=f, fontSize=sz, leading=sz * 1.25, textColor=col, alignment=al)
    p = lambda s, sz=8, f=FR, col=colors.black, al=0: Paragraph(escape(str(s if s is not None else "")).replace("\n", "<br/>"), st_(sz, f, col, al))
    OR, NV = colors.Color(*PINK), colors.Color(.30, .06, .26)
    W = 802
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=18, bottomMargin=28,
                            title=f"Truck Report {truck}", author=comp_full())
    head = [Spacer(1, 32), p(cfg("TAGLINE"), 9.5, FB, al=1), p(cfg("COMPANY_ADDRESS"), 8.5, al=1), p("Mob.: " + cfg("MOBILES"), 8.5, FB, al=1)]
    lg = RLImage(LOGO, 70, 44, kind="proportional") if os.path.exists(LOGO) else ""
    ht = Table([[RLImage(io.BytesIO(base64.b64decode(_ART_TRUCK)), 98, 68), head, lg]], colWidths=[110, W - 220, 110])
    ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (2, 0), (2, 0), "RIGHT")]))
    tt = truck_totals(rows)
    band = Table([[p(f"TRUCK LOADING REPORT  -  {truck}", 13, FB, colors.white), p(period, 9.5, FB, colors.white, 2)]], colWidths=[W * .6, W * .4])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NV), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    heads = ["SN", "LR No.", "Date", "Consignor", "Consignee", "From", "To", "Material (Maal)", "Pkgs", "Weight (Kg)", "Type"]
    wid = [22, 44, 50, 104, 104, 62, 62, 118, 42, 52, 40]
    if amounts:
        heads += ["Bhada + Labour", "Advance Rs.", "To Pay Rs."]; wid += [52, 50, 52]
    k = W / sum(wid); wid = [w * k for w in wid]
    kgt = lambda v: f"{v:,.3f}".rstrip("0").rstrip(".") if v else ""
    data = [[p(h, 8, FB, colors.white, 1) for h in heads]]
    for i, r in enumerate(rows):
        _, _, tot, adv, bal = lr_money(r)
        dd = _lr_date(r)
        row = [p(i + 1, al=1), p(r["lr_no"], f=FB, al=1), p(dd.strftime("%d-%m-%Y") if dd else "", al=1), p(r.get("consignor")), p(r.get("consignee")),
               p(r.get("frm")), p(r.get("to")), p(lr_goods(r)), p(items_summary(r.get("items") or [])[0], al=1),
               p(kgt(lr_kg(r)) or wtxt(r), al=2), p(r.get("ftype"), al=1)]
        if amounts:
            row += [p(inr(tot), al=2), p(inr(adv) if adv else "-", al=2), p(inr(bal) if r.get("ftype") == "To Pay" else "-", al=2)]
        data.append(row)
    tr = [p(f"TOTAL  ({tt['n']} LR)", 9, FB)] + [""] * 7 + [p(f"{tt['pk']:g}" if tt["pk"] else "", 8.5, FB, al=1), p(kgt(tt["kg"]), 8.5, FB, al=2), ""]
    if amounts:
        tr += [p(inr(tt[x]), 8.5, FB, al=2) for x in ("tot", "adv", "topay")]
    data.append(tr)
    t = Table(data, colWidths=wid, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, colors.Color(.6, .6, .6)), ("BACKGROUND", (0, 0), (-1, 0), OR),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.Color(.96, .97, .99)]),
                           ("SPAN", (0, -1), (7, -1)), ("BACKGROUND", (0, -1), (-1, -1), colors.Color(.99, .92, .96))]))
    def foot(c, _):
        c.setFont(FR, 8); c.drawString(22, 14, f"{comp_full()}  |  Truck {truck}"); c.drawRightString(820, 14, f"Page {c.getPageNumber()}")
    def first(c, d_):
        draw_name(c, 421 - 210, 577, 420); foot(c, d_)
    doc.build([ht, Spacer(1, 4), band, Spacer(1, 5), t], onFirstPage=first, onLaterPages=foot)
    return buf.getvalue()

def truck_xlsx(truck, rows, period, amounts=True):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    thin = Side(style="thin", color="9E9E9E"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    wb = Workbook(); ws = wb.active; ws.title = "Truck Report"
    heads = [("SN", 6), ("LR No.", 11), ("Date", 12), ("Consignor", 26), ("Consignee", 26), ("From", 15), ("To", 15), ("Material (Maal)", 32),
             ("Packages", 10), ("Weight (Kg)", 13), ("Type", 10)]
    if amounts:
        heads += [("Freight (Rs)", 13), ("Labour (Rs)", 12), ("Freight + Labour (Rs)", 14), ("Advance (Rs)", 13), ("To Pay (Rs)", 13)]
    N = len(heads); lc = chr(64 + N)
    for r, (txt, sz, col, fill, h) in enumerate(((comp_full().upper(), 16, "D6138B", None, 26), (cfg("COMPANY_ADDRESS"), 9.5, "333333", None, 15),
                                                 ("Mob: " + cfg("MOBILES"), 9, "333333", None, 15),
                                                 (f"TRUCK LOADING REPORT - {truck}   ({period})", 12.5, "FFFFFF", "0D47A1", 22)), 1):
        ws.merge_cells(f"A{r}:{lc}{r}"); c = ws.cell(r, 1, txt); c.font = F(size=sz, bold=r in (1, 4), color=col)
        c.alignment = Alignment(horizontal="center", vertical="center"); ws.row_dimensions[r].height = h
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
    for i, (h, w) in enumerate(heads, 1):
        ws.column_dimensions[chr(64 + i)].width = w
        c = ws.cell(6, i, h); c.font = F(size=10, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="D6138B"); c.border = box
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[6].height = 28
    for n, r in enumerate(rows):
        i = 7 + n; fr, ham, tot, adv, bal = lr_money(r)
        pk = items_summary(r.get("items") or [])[0]
        vals = [n + 1, str(r["lr_no"]), _lr_date(r) or str(r.get("date", "")), r.get("consignor", ""), r.get("consignee", ""), r.get("frm", ""), r.get("to", ""),
                lr_goods(r), (num(pk) or pk) if pk else "", lr_kg(r) or wtxt(r), r.get("ftype", "")]
        if amounts:
            vals += [fr, ham, f"=L{i}+M{i}", adv, f'=IF(K{i}="To Pay",N{i}-O{i},0)']
        for col, v in enumerate(vals, 1):
            c = ws.cell(i, col, v); c.border = box; c.font = F(size=10)
            if isinstance(v, str) and v[:1] in "=+-@" and col <= 11:
                c.data_type = "s"      # naam '=' se shuru ho to bhi formula na bane
            c.alignment = Alignment(horizontal="center" if col in (1, 2, 3, 9, 11) else "right" if col >= 10 else "left", vertical="center")
            if col >= 12:
                c.number_format = '#,##0.00;-#,##0.00;"-"'
        ws.cell(i, 3).number_format = "dd-mm-yyyy"; ws.cell(i, 10).number_format = "#,##0.###"
        _xl_wrap_row(ws, i, [(4, 26), (5, 26), (6, 15), (7, 15), (8, 32)])
    last = 6 + max(1, len(rows)); t = last + 1
    ws.cell(t, 1, "Total"); ws.merge_cells(f"A{t}:H{t}")
    for col in [9, 10] + list(range(12, N + 1)):
        L_ = chr(64 + col); ws.cell(t, col, f"=SUM({L_}7:{L_}{last})")
        ws.cell(t, col).number_format = "#,##0.###" if col < 11 else "#,##0.00"
    for col in range(1, N + 1):
        c = ws.cell(t, col); c.font = F(size=10, bold=True); c.fill = PatternFill("solid", fgColor="FCE9F3"); c.border = box
        c.alignment = Alignment(horizontal="center" if col in (1, 9) else "right")
    ws.freeze_panes = "A7"; ws.print_title_rows = "6:6"; ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def truck_page():
    ss = st.session_state
    st.subheader("🚛 Truck Report")
    st.caption("Gaadi number chunein - us gaadi mein jitne bhi LR ka maal lada hai, sab ek saath dikhega.")
    names = truck_names()
    if not names:
        st.info("Abhi kisi LR mein Truck No. nahi bhara hai. LR save karte hi gaadi yahan aa jaayegi."); return
    pick = st.selectbox("Truck No. (type karke dhoondhein)", names, key="tr_pick")
    tk = truck_key(pick)
    allr = truck_rows(tk)
    ds = [x for x in (_lr_date(r) for r in allr) if x]
    mode = st.radio("Kaunsi loading?", ["Aakhri loading", "Dates chunein", "Ab tak ki sab"], horizontal=True, key="tr_mode",
                    help="Aakhri loading = is gaadi ki sabse nayi LR date ke saare LR")
    fd = lambda x: x.strftime("%d-%m-%Y")
    if mode == "Aakhri loading" and ds:
        a = b = max(ds)
    elif mode == "Dates chunein":
        c1, c2 = st.columns(2)
        a = c1.date_input("Kab se", value=min(ds) if ds else dt.date.today(), format="DD-MM-YYYY", key=f"tr_from_{tk}")
        b = c2.date_input("Kab tak", value=max(ds + [dt.date.today()]), format="DD-MM-YYYY", key=f"tr_to_{tk}")
        if b < a:
            st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return
    else:
        a = b = None
    rows = truck_rows(tk, a, b) if a else allr
    period = ("Sab dates" if not a else fd(a) if a == b else f"{fd(a)} to {fd(b)}")
    if not a and ds:
        period = f"{fd(min(ds))} to {fd(max(ds))}"
    if not rows:
        st.info("In dates mein is gaadi ka koi LR nahi mila."); return
    amounts = st.checkbox("Bhada / amount bhi dikhayein (driver ko deni ho to hata dein)", value=True, key="tr_amt")
    t = truck_totals(rows)
    st.markdown(f"**{pick}**  |  {period}")
    k = st.columns(4 if amounts else 3)
    k[0].metric("Kul LR", t["n"]); k[1].metric("Weight", f"{t['kg'] / 1000:,.3f} MT"); k[2].metric("Packages", f"{t['pk']:g}")
    if amounts:
        k[3].metric("Total bhada", f"₹ {inr(t['tot'])}")
        st.caption(f"Advance: Rs {inr(t['adv'])}  |  To Pay (delivery par lena hai): Rs {inr(t['topay'])}")
    nw = sum(1 for r in rows if not lr_kg(r))
    if nw:
        st.caption(f"⚠️ {nw} LR mein weight number mein nahi hai (Fixed ya khaali), wo total weight mein nahi juda.")
    tab = []
    for r in rows:
        _, _, tot, adv, bal = lr_money(r)
        x = {"LR No.": r["lr_no"], "Date": fmt_d(r["date"]), "Consignor": r["consignor"], "Consignee": r["consignee"], "From": r["frm"], "To": r["to"],
             "Material": lr_goods(r), "Weight": wtxt(r), "Type": r.get("ftype", "")}
        if amounts:
            x.update({"Bhada + Labour": inr(tot), "Advance": inr(adv), "To Pay": inr(bal) if r.get("ftype") == "To Pay" else "-"})
        tab.append(x)
    pick_table(pd.DataFrame(tab), [A_lr(r) for r in rows], "tb4")
    st.caption(CLICK)
    pdf = truck_pdf(pick, rows, period, amounts)
    fn = f"Truck_{tk}_{period.replace(' ', '_')}"
    c1, c2, c3 = st.columns(3)
    c1.download_button("📄 PDF", pdf, file_name=fn + ".pdf", mime="application/pdf", type="primary", use_container_width=True)
    c2.download_button("📥 Excel", truck_xlsx(pick, rows, period, amounts), file_name=fn + ".xlsx", use_container_width=True,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    with c3:
        print_button(pdf, "🖨️ Print", "ptr")
    with st.expander("👁️ Report ka preview"):
        st.image(pdf_to_png(pdf), use_container_width=True)

# ---------- 💰 HISAB: gaadi ka kharcha, party payment, driver advance, EMI, profit ----------
import uuid
FIN_PRE = "__FIN__"      # har entry apni alag row mein: do log ek saath bharein to bhi kisi ki entry nahi mitti
FLEET_KEY = "__FLEET__"  # apni gaadiyan aur unki EMI
EXP_CATS = ["Diesel", "Toll Tax / FASTag", "Driver Salary", "Driver Kharcha", "Repairing & Maintenance", "Tyre", "Insurance", "EMI", "Other"]
PAY_MODES = ["Cash", "UPI", "Bank", "Cheque"]
FIN_KINDS = {"exp": "Gaadi ka kharcha", "pay": "Party se payment aaya", "due": "Party ka purana bakaya", "dadv": "Driver ko advance diya", "dret": "Driver ne paisa lautaya"}
NO_TRUCK = "(gaadi no. nahi)"
OFFICE = "Office / bina gaadi"

def _fin_put(rows):
    """[(key, text)] ek saath save. 'updated' aaj ka jaata hai, tabhi doosre mobile par bhi badlaav turant dikhta hai."""
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        now = dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"
        _chk(requests.post(sb[0] + "/rest/v1/" + TABLE + "?on_conflict=lr_no", headers=h, timeout=30,
                           json=[{"lr_no": k, "data": v, "updated": now} for k, v in rows]))
        _lr_cache().clear()
        return
    with db() as c:
        c.executemany("insert or replace into settings values(?,?)", rows)

def fin_save(*entries):
    at = dt.datetime.now().isoformat(timespec="microseconds")
    out = []
    for e in entries:
        e = dict(e); e["id"] = e.get("id") or uuid.uuid4().hex[:16]; e["at"] = e.get("at") or at
        out.append((FIN_PRE + e["id"], json.dumps(e, ensure_ascii=False)))
    _fin_put(out)

def fin_delete(eid):
    key = FIN_PRE + str(eid); sb = _sb()
    if sb:
        import requests
        _chk(requests.delete(sb[0] + "/rest/v1/" + TABLE + f"?lr_no=eq.{key}", headers=sb[1], timeout=20))
        _lr_cache().clear()
        return
    with db() as c:
        c.execute("delete from settings where k=?", (key,))

def _fin_parse(pairs):
    """[(key, text)] -> entries, purani pehle"""
    out = []
    for k, v in pairs:
        if str(k).startswith(FIN_PRE):
            try:
                e = json.loads(v)
            except (ValueError, TypeError):
                continue
            if isinstance(e, dict) and e.get("kind") in FIN_KINDS:
                e["id"] = str(k)[len(FIN_PRE):]; out.append(e)
    return sorted(out, key=lambda e: (str(e.get("date")), str(e.get("at"))))

def fin_all():
    sb = _sb()
    if sb:
        return _fin_parse((x["lr_no"], x["data"]) for x in _sb_rows(sb))
    with db() as c:
        return _fin_parse(c.execute("select k, v from settings where substr(k,1,?)=?", (len(FIN_PRE), FIN_PRE)).fetchall())

def fleet_get():
    """{truck_key: {name, driver, bank, loan, emi, kist, first, pehle}}"""
    try:
        f = json.loads(kv_get(FLEET_KEY) or "{}")
    except ValueError:
        return {}
    return f if isinstance(f, dict) else {}

def _fin_load():
    try:
        return lr_all(), fin_all(), fleet_get()
    except Exception as e:
        st.error(f"Hisab nahi mil paya: {e}")
        return None

def _edate(e):
    try:
        return dt.date.fromisoformat(str(e.get("date")))
    except ValueError:
        return None

def _amt(e):
    return round(num(e.get("amount")), 2)

def _nm(x):
    return re.sub(r"\s+", " ", str(x or "")).strip()

def _dmy(d):
    return d.strftime("%d-%m-%Y") if d else ""

def lr_party(r, bill=None):
    """Is LR ka paisa kisse lena hai: bill bana ho to bill wali party, To Pay mein consignee, warna consignor."""
    if bill and _nm(bill.get("buyer")):
        return _nm(bill["buyer"])
    a, b = _nm(r.get("consignee")), _nm(r.get("consignor"))
    return (a or b if r.get("ftype") == "To Pay" else b or a) or "(party nahi likhi)"

def fin_book(rows, fins, skip=None):
    """Saare LR + entries ka hisab.
    Trip = ek gaadi ki ek din ki saari LR. Bill bana ho to bill ki rakam, warna LR ka Freight + Labour.
    Payment: LR ka advance -> chuna hua LR / bill -> bacha paisa usi party ke sabse purane baaki LR mein."""
    fins = [e for e in fins if e.get("id") != skip]
    lrs, bills = {}, {}
    for r in rows:
        tot = lr_money(r)[2]
        lrs[_norm_no(r["lr_no"])] = {"r": r, "no": str(r["lr_no"]), "date": _lr_date(r), "party": lr_party(r), "income": tot, "due": tot, "bill": ""}
    for r in rows:
        b = r.get("bill")
        if not b:
            continue
        taxable, grand = tax_calc(b)[2], tax_calc(b)[4]
        inv = str(b.get("inv_no") or "")
        for x in bill_lines(r, b):
            k = _norm_no(x.get("lr_no")) or _norm_no(r["lr_no"])
            if k not in lrs:
                continue
            a = num(x.get("amount"))
            if a:
                lrs[k]["income"] = round(a, 2); lrs[k]["due"] = round(a * (grand / taxable if taxable else 1), 2)
            lrs[k]["party"] = lr_party(lrs[k]["r"], b); lrs[k]["bill"] = inv
            bills.setdefault(inv, []).append(k)
    pool, names, credits, old = {}, {}, [], {}
    def jama(party, a):
        if a > 0:
            names.setdefault(_pkey(party), party); pool[_pkey(party)] = round(pool.get(_pkey(party), 0) + a, 2)
    for v in lrs.values():
        names.setdefault(_pkey(v["party"]), v["party"])
        adv = num(v["r"].get("advance"))
        v["got"] = v["due"] if v["r"].get("ftype") == "Paid" else min(adv, v["due"])
        if v["r"].get("ftype") != "Paid":
            jama(v["party"], round(adv - v["got"], 2))
    olds = [e for e in fins if e["kind"] == "due" and _pkey(e.get("party"))]
    for e in olds:   # software se pehle ka baaki
        names.setdefault(_pkey(e["party"]), _nm(e["party"]))
        g = old.setdefault(_pkey(e["party"]), {"due": 0.0, "got": 0.0}); g["due"] = round(g["due"] + _amt(e), 2)
    for e in fins:
        if e["kind"] != "pay":
            continue
        left, party = _amt(e), _nm(e.get("party"))
        for k in (_norm_no(x) for x in e.get("lrs") or []):
            if k in lrs and left > 0:
                a = min(left, round(lrs[k]["due"] - lrs[k]["got"], 2)); party = lrs[k]["party"]
                if a > 0:
                    lrs[k]["got"] = round(lrs[k]["got"] + a, 2); left = round(left - a, 2)
                    credits.append((_pkey(party), e, a))
        jama(party or "(party nahi likhi)", left)
        if left > 0:
            credits.append((_pkey(party or "(party nahi likhi)"), e, left))
    for p, g in old.items():   # khula payment pehle purane bakaye mein
        g["got"] = min(pool.get(p, 0), g["due"]); pool[p] = round(pool.get(p, 0) - g["got"], 2)
    for v in sorted(lrs.values(), key=lambda v: (v["date"] or dt.date.min, v["no"])):
        p = _pkey(v["party"]); a = min(pool.get(p, 0), round(v["due"] - v["got"], 2))
        if a > 0:
            v["got"] = round(v["got"] + a, 2); pool[p] = round(pool[p] - a, 2)
    trips = {}
    for k, v in lrs.items():
        v["baki"] = round(v["due"] - v["got"], 2)
        t = trips.setdefault((truck_key(v["r"].get("truck")), v["date"]),
                             {"truck": truck_key(v["r"].get("truck")), "name": _nm(v["r"].get("truck")).upper() or NO_TRUCK, "date": v["date"], "lrs": [], "exp": []})
        t["lrs"].append(v); v["trip"] = t
    loose = []
    for e in fins:
        if e["kind"] == "exp":
            v = lrs.get(_norm_no(e.get("trip_lr"))) if e.get("trip_lr") else None
            # LR ki gaadi baad mein badal gayi ho to kharcha apni asli gaadi par hi rehta hai
            (v["trip"]["exp"] if v and v["trip"]["date"] and v["trip"]["truck"] == truck_key(e.get("truck")) else loose).append(e)
    for t in trips.values():
        t["lrs"].sort(key=lambda v: v["no"])
        t["route"] = ", ".join(dict.fromkeys(f"{_nm(v['r'].get('frm')) or '?'} - {_nm(v['r'].get('to')) or '?'}" for v in t["lrs"]))
        t["nos"] = ", ".join(v["no"] for v in t["lrs"]); t["driver"] = next((_nm(v["r"].get("driver")) for v in t["lrs"] if _nm(v["r"].get("driver"))), "")
        for f in ("income", "due", "got", "baki"):
            t[f] = round(sum(v[f] for v in t["lrs"]), 2)
        t["cost"] = round(sum(_amt(e) for e in t["exp"]), 2); t["profit"] = round(t["income"] - t["cost"], 2)
    return {"lrs": lrs, "bills": bills, "trips": sorted(trips.values(), key=lambda t: (t["date"] or dt.date.min, t["truck"])),
            "loose": loose, "extra": {p: a for p, a in pool.items() if a > 0}, "names": names, "old": old, "olds": olds, "credits": credits}

def fin_slice(book, a=None, z=None, truck=None):
    """Samay (aur gaadi) ka hisab. Trip ka kharcha trip ki date mein, baaki kharcha apni date mein."""
    ok = lambda d: (a is None and z is None) or (d is not None and a <= d <= z)
    trips = [t for t in book["trips"] if ok(t["date"]) and (truck is None or t["truck"] == truck)]
    loose = [e for e in book["loose"] if ok(_edate(e)) and (truck is None or truck_key(e.get("truck")) == truck)]
    s = {k: round(sum(t[k] for t in trips), 2) for k in ("income", "due", "got", "baki", "cost")}
    s["loose"] = round(sum(_amt(e) for e in loose), 2)
    s["exp"] = round(s["cost"] + s["loose"], 2); s["profit"] = round(s["income"] - s["exp"], 2)
    return {"trips": trips, "loose": loose, "sum": s, "exps": sorted([(e, t) for t in trips for e in t["exp"]] + [(e, None) for e in loose], key=lambda x: str(x[0].get("date")))}

def cat_sum(sl):
    out = {c: 0.0 for c in EXP_CATS}
    for e, _ in sl["exps"]:
        c = e.get("cat") if e.get("cat") in out else "Other"
        out[c] = round(out[c] + _amt(e), 2)
    return out

def all_trucks(rows, fins, fleet):
    """{key: number} - pehle apni gaadiyan, phir jo LR ya kharche mein aayi"""
    out = {k: v.get("name") or k for k, v in sorted(fleet.items())}
    for x in [r.get("truck") for r in rows] + [e.get("truck") for e in fins]:
        if truck_key(x):
            out.setdefault(truck_key(x), _nm(x).upper())
    return out

def all_drivers(rows, fins, fleet):
    seen = {}
    for x in [f.get("driver") for f in fleet.values()] + [e.get("driver") for e in fins] + [r.get("driver") for r in rows]:
        if _pkey(x):
            seen.setdefault(_pkey(x), _nm(x))
    return [seen[k] for k in sorted(seen)]

def truck_wise(book, a, z, trucks):
    """Har gaadi ki kamai / kharcha. Aakhir mein bina gaadi wala kharcha."""
    keys = list(trucks)
    if any(not t["truck"] for t in fin_slice(book, a, z)["trips"]) or any(not truck_key(e.get("truck")) for e in fin_slice(book, a, z)["loose"]):
        keys.append("")
    out = []
    for k in keys:
        sl = fin_slice(book, a, z, k)
        out.append({"key": k, "name": trucks.get(k, OFFICE), "trips": len(sl["trips"]), "cats": cat_sum(sl), **sl["sum"]})
    return out

def _madd(d, n):
    import calendar
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))

def emi_rows(fleet, fins, today=None):
    """Har gaadi ka loan. Jama = pehle bhari kist + software mein likhi EMI."""
    today = today or dt.date.today(); out = []
    for k, f in sorted(fleet.items()):
        emi, n = num(f.get("emi")), int(num(f.get("kist")))
        if emi <= 0 or n <= 0:
            continue
        here = round(sum(_amt(e) for e in fins if e["kind"] == "exp" and e.get("cat") == "EMI" and truck_key(e.get("truck")) == k), 2)
        total = round(emi * n, 2); paid = round(emi * int(num(f.get("pehle"))) + here, 2)
        left = max(round(total - paid, 2), 0); done = min(int((paid + .5) // emi), n)
        first = _edate({"date": f.get("first")})
        due_n = sum(1 for i in range(n) if _madd(first, i) <= today) if first else 0
        out.append({"name": f.get("name") or k, "bank": f.get("bank", ""), "loan": num(f.get("loan")), "emi": emi, "n": n, "total": total, "paid": paid, "left": left,
                    "done": done, "left_n": n - done, "next": _madd(first, done) if first and left else None, "last": _madd(first, n - 1) if first else None,
                    "late": max(round(min(due_n * emi, total) - paid, 2), 0)})
    return out

def driver_rows(fins):
    """Baaki = diya hua advance - advance se kiya kharcha - advance mein kati salary - lautaya paisa"""
    out = {}
    for e in fins:
        k = _pkey(e.get("driver"))
        if not k or not (e["kind"] in ("dadv", "dret") or (e["kind"] == "exp" and e.get("by") == "driver")):
            continue
        g = out.setdefault(k, {"name": _nm(e["driver"]), "adv": 0.0, "exp": 0.0, "sal": 0.0, "ret": 0.0, "led": []})
        f = {"dadv": "adv", "dret": "ret"}.get(e["kind"]) or ("sal" if e.get("cat") == "Driver Salary" else "exp")
        g[f] = round(g[f] + _amt(e), 2); g["led"].append(e)
    for g in out.values():
        g["baki"] = round(g["adv"] - g["exp"] - g["sal"] - g["ret"], 2)
    return [out[k] for k in sorted(out)]

def party_rows(book):
    out = {}
    for v in book["lrs"].values():
        g = out.setdefault(_pkey(v["party"]), {"name": book["names"][_pkey(v["party"])], "n": 0, "due": 0.0, "got": 0.0, "baki": 0.0, "extra": 0.0, "lrs": []})
        g["n"] += 1; g["lrs"].append(v)
        for f in ("due", "got", "baki"):
            g[f] = round(g[f] + v[f], 2)
    for p, o in book["old"].items():
        g = out.setdefault(p, {"name": book["names"][p], "n": 0, "due": 0.0, "got": 0.0, "baki": 0.0, "extra": 0.0, "lrs": []})
        g["old"] = o; g["due"] = round(g["due"] + o["due"], 2); g["got"] = round(g["got"] + o["got"], 2); g["baki"] = round(g["baki"] + o["due"] - o["got"], 2)
    for p, a in book["extra"].items():
        g = out.setdefault(p, {"name": book["names"][p], "n": 0, "due": 0.0, "got": 0.0, "baki": 0.0, "extra": 0.0, "lrs": []})
        g["extra"] = a; g["got"] = round(g["got"] + a, 2)
    return sorted(out.values(), key=lambda g: (-g["baki"], g["name"]))

def month_rows(book, a, z):
    out, m = [], a.replace(day=1)
    while m <= z:
        e = _madd(m, 1) - dt.timedelta(days=1)
        sl = fin_slice(book, max(m, a), min(e, z))
        out.append({"m": m, "trips": len(sl["trips"]), "cats": cat_sum(sl), **sl["sum"]})
        m = _madd(m, 1)
    return out

# --- table ek hi baar banti hai, wahi screen, PDF aur Excel teeno mein jaati hai ---
# table = {"title", "heads": [(naam, chaudai, kism)], "rows": [[...]], "total": True}; kism: t = text, d = date, n = ginti, r = rupaye
def _cell(v, kind):
    if v is None or v == "":
        return ""
    if kind == "d":
        return _dmy(v) if isinstance(v, dt.date) else str(v)
    return inr(v) if kind == "r" else f"{v:g}" if kind == "n" else str(v)

def _tot(t):
    out = []
    for i, (h, w, k) in enumerate(t["heads"]):
        out.append("TOTAL" if i == 0 else round(sum(num(r[i]) for r in t["rows"]), 2) if k in "rn" and h not in t.get("nosum", ()) else None)
    return out

def show_table(t, key=None, acts=None):
    rows = t["rows"] + ([_tot(t)] if t.get("total") and len(t["rows"]) > 1 else [])
    hs = t["heads"]
    acts = acts or t.get("acts"); df = pd.DataFrame([[("TOTAL" if i == 0 and v == "TOTAL" else _cell(v, hs[i][2])) for i, v in enumerate(r)] for r in rows], columns=[h[0] for h in hs])
    if acts and any(acts):      # TOTAL wali line par button nahi
        pick_table(df, list(acts) + [None] * (len(rows) - len(acts)), key or t["title"]); st.caption(CLICK)
        return
    st.dataframe(df,
                 hide_index=True, use_container_width=True, key=key)

def tables_pdf(title, period, tables, metrics=()):
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib import colors
    from xml.sax.saxutils import escape
    p = lambda s, sz=8, f=FR, col=colors.black, al=0: Paragraph(escape(str(s if s is not None else "")), ParagraphStyle("x", fontName=f, fontSize=sz, leading=sz * 1.25, textColor=col, alignment=al))
    W, NV = 802, colors.Color(.30, .06, .26)
    band = Table([[p(title, 13, FB, colors.white), p(period, 9.5, FB, colors.white, 2)]], colWidths=[W * .62, W * .38],
                 style=[("BACKGROUND", (0, 0), (-1, -1), NV), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)])
    el = [Spacer(1, 30), p(cfg("COMPANY_ADDRESS"), 8.5, al=1), p("Mob.: " + cfg("MOBILES"), 8.5, FB, al=1), Spacer(1, 4), band, Spacer(1, 6)]
    if metrics:
        el += [Table([[p(a, 8.5, al=1) for a, _ in metrics], [p("Rs " + inr(b), 12, FB, colors.Color(.75, .1, .1) if b < 0 else colors.black, 1) for _, b in metrics]],
                     colWidths=[W / len(metrics)] * len(metrics), style=[("BOX", (0, 0), (-1, -1), .7, colors.grey), ("LINEBEFORE", (1, 0), (-1, -1), .4, colors.grey), ("BOTTOMPADDING", (0, 1), (-1, 1), 7)]), Spacer(1, 8)]
    for t in tables:
        hs = t["heads"]; ws = sum(h[1] for h in hs); sz = 7 if len(hs) > 12 else 8
        al = lambda k: {"r": 2, "n": 1, "d": 1}.get(k, 0)
        data = [[p(h[0], sz, FB, colors.white, 1) for h in hs]] + [[p(_cell(v, hs[i][2]), sz, al=al(hs[i][2])) for i, v in enumerate(r)] for r in t["rows"]]
        if t.get("total"):
            data.append([p("TOTAL" if i == 0 else _cell(v, hs[i][2]), sz, FB, al=al(hs[i][2]) if i else 0) for i, v in enumerate(_tot(t))])
        if not t["rows"]:
            data.append([p("Koi entry nahi", sz)] + [""] * (len(hs) - 1))
        x = Table(data, colWidths=[h[1] * W / ws for h in hs], repeatRows=1)
        x.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, colors.Color(.6, .6, .6)), ("BACKGROUND", (0, 0), (-1, 0), colors.Color(*PINK)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)] + ([("BACKGROUND", (0, -1), (-1, -1), colors.Color(.99, .92, .96))] if t.get("total") else [])))
        el += ([Paragraph(escape(t["title"]), ParagraphStyle("h", fontName=FB, fontSize=10.5, leading=16, keepWithNext=1))] if t.get("title") else []) + [x, Spacer(1, 10)]
    def foot(c, _):
        c.setFont(FR, 8); c.drawString(22, 14, f"{comp_full()}  |  {title}"); c.drawRightString(820, 14, f"Page {c.getPageNumber()}")
    def first(c, d_):
        draw_name(c, 421 - 210, 577, 420); foot(c, d_)
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=18, bottomMargin=28, title=title, author=comp_full()).build(el, onFirstPage=first, onLaterPages=foot)
    return buf.getvalue()

def tables_to_wb(wb, tables, period=""):
    """Har table apni sheet mein, total formula se."""
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter as GL
    s_ = Side(style="thin", color="9E9E9E"); box = Border(left=s_, right=s_, top=s_, bottom=s_)
    F = lambda **k: Font(name="Arial", **k)
    for t in tables:
        name = re.sub(r"[\[\]:*?/\\]", " ", t.get("sheet") or t["title"])[:28].strip() or "Report"
        base, i = name, 2
        while name in wb.sheetnames:
            name, i = f"{base} {i}", i + 1
        ws = wb.create_sheet(name); hs = t["heads"]; nc = len(hs)
        for r, (txt, z) in enumerate(((comp_full().upper(), 14), (f"{t['title']}   {period}".strip(), 11)), 1):
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=nc)
            c = ws.cell(r, 1, txt); c.data_type = "s"; c.font = F(bold=True, size=z); c.alignment = Alignment(horizontal="center")
        for i, (h, w, k) in enumerate(hs, 1):
            ws.column_dimensions[GL(i)].width = max(8, w / 5.2 + 3)
            c = ws.cell(4, i, h); c.font = F(bold=True, color="FFFFFF", size=10); c.fill = PatternFill("solid", fgColor="D6138B"); c.border = box
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[4].height = 30; n = 5
        for row in t["rows"]:
            for i, v in enumerate(row, 1):
                c = ws.cell(n, i, None if v == "" else v); c.border = box; c.font = F(size=10); k = hs[i - 1][2]
                if isinstance(v, str):
                    c.data_type = "s"
                c.number_format = {"d": "dd-mm-yyyy", "r": "#,##0.00"}.get(k, "General"); c.alignment = Alignment(vertical="center", wrap_text=k == "t")
            n += 1
        if t.get("total"):
            for i, (h, w, k) in enumerate(hs, 1):
                c = ws.cell(n, i, "Total" if i == 1 else (f"=SUM({GL(i)}5:{GL(i)}{n - 1})" if t["rows"] else 0) if k in "rn" and h not in t.get("nosum", ()) else None)
                c.font = F(bold=True, size=10); c.border = box; c.fill = PatternFill("solid", fgColor="FCE9F3"); c.number_format = "#,##0.00" if k == "r" else "General"
        ws.freeze_panes = "A5"; ws.print_title_rows = "4:4"; ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr.fitToPage = True

def tables_xlsx(tables, period=""):
    from openpyxl import Workbook
    wb = Workbook(); wb.remove(wb.active); tables_to_wb(wb, tables, period)
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def fin_out(title, period, tables, metrics=(), key="fo"):
    """PDF / Excel / Print teeno button"""
    fn = re.sub(r"[^A-Za-z0-9]+", "_", f"{title} {period}").strip("_")
    c1, c2, c3 = st.columns(3)
    try:
        pdf = tables_pdf(title.upper(), period, tables, metrics)
        c1.download_button("📄 PDF", pdf, file_name=fn + ".pdf", mime="application/pdf", type="primary", use_container_width=True, key=key + "_pdf")
        with c3:
            print_button(pdf, "🖨️ Print", key)
    except Exception as e:
        c1.caption(f"PDF nahi bani: {e}")
    c2.download_button("📥 Excel", tables_xlsx(tables, period), file_name=fn + ".xlsx", use_container_width=True, key=key + "_xl",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

T_TRUCK = [("Gaadi", 84, "t"), ("Trip", 34, "n"), ("Kamai", 70, "r")]
T_CATS = [(c, 58, "r") for c in ("Diesel", "Toll", "Driver Salary", "Driver Kharcha", "Repairing", "Tyre", "Insurance", "EMI", "Other")]
T_END = [("Kul Kharcha", 70, "r"), ("Net Profit", 70, "r")]

def tbl_trucks(tw):
    return {"title": "Truck Wise Report", "total": True, "heads": T_TRUCK + T_CATS + T_END,
            "rows": [[g["name"], g["trips"], g["income"]] + list(g["cats"].values()) + [g["exp"], g["profit"]] for g in tw]}

def tbl_months(mr):
    return {"title": "Monthly Profit and Loss", "total": True, "heads": [("Mahina", 84, "t")] + T_TRUCK[1:] + T_CATS + T_END,
            "rows": [[g["m"].strftime("%b %Y"), g["trips"], g["income"]] + list(g["cats"].values()) + [g["exp"], g["profit"]] for g in mr]}

def tbl_trips(trips):
    return {"title": "Trip Wise Report", "total": True, "heads": [("Date", 56, "d"), ("Gaadi", 74, "t"), ("Kahan se - kahan", 150, "t"), ("LR No.", 80, "t"), ("Driver", 76, "t"),
            ("Kamai", 66, "r"), ("Kharcha", 66, "r"), ("Net Profit", 66, "r"), ("Paisa mila", 66, "r"), ("Baaki", 66, "r")],
            "rows": [[t["date"] or "", t["name"], t["route"], t["nos"], t["driver"], t["income"], t["cost"], t["profit"], t["got"], t["baki"]] for t in trips],
            "acts": [A_lr(t["lrs"][0]["r"]) if len(t["lrs"]) == 1 else None for t in trips]}

def exp_note(e):
    return " | ".join(x for x in (("Driver ke advance se: " + _nm(e.get("driver"))) if e.get("by") == "driver" else _nm(e.get("driver")), _nm(e.get("note"))) if x)

def exp_cat(e):
    return f"Other: {_nm(e['cat2'])}" if e.get("cat") == "Other" and _nm(e.get("cat2")) else str(e.get("cat") or "Other")

def tbl_exps(exps):
    return {"title": "Kharcha", "total": True, "heads": [("Date", 56, "d"), ("Gaadi", 76, "t"), ("Kharcha", 110, "t"), ("Trip", 190, "t"), ("Detail", 170, "t"), ("Kaise", 50, "t"), ("Amount", 70, "r")],
            "rows": [[_edate(e) or "", _nm(e.get("truck")).upper() or "Office", exp_cat(e), f"{_dmy(t['date'])}  {t['route']}  (LR {t['nos']})" if t else "", exp_note(e), "Driver" if e.get("by") == "driver" else e.get("mode", ""), _amt(e)] for e, t in exps], "acts": [A_fin(e) for e, _ in exps]}

def tbl_parties(pr):
    return {"title": "Party Payment Report", "total": True, "heads": [("Party", 210, "t"), ("Kul LR", 44, "n"), ("Kul rakam", 90, "r"), ("Mil chuka", 90, "r"), ("Baaki", 90, "r"), ("Zyada jama", 80, "r")],
            "rows": [[g["name"], g["n"], g["due"], g["got"], g["baki"], g["extra"]] for g in pr]}

def tbl_party_lrs(g):
    return {"title": f"{g['name']} - LR wise", "sheet": "LR wise", "total": True, "heads": [("LR No.", 56, "t"), ("Date", 60, "d"), ("Bill No.", 64, "t"), ("Gaadi", 80, "t"), ("Kahan se - kahan", 170, "t"),
            ("Rakam", 78, "r"), ("Mila", 78, "r"), ("Baaki", 78, "r")],
            "rows": ([["", "", "", "", "Purana bakaya", g["old"]["due"], g["old"]["got"], round(g["old"]["due"] - g["old"]["got"], 2)]] if g.get("old") else []) +
                    [[v["no"], v["date"] or "", v["bill"], _nm(v["r"].get("truck")).upper(), f"{_nm(v['r'].get('frm'))} - {_nm(v['r'].get('to'))}", v["due"], v["got"], v["baki"]]
                     for v in sorted(g["lrs"], key=lambda v: (v["date"] or dt.date.min, v["no"]))],
            "acts": ([None] if g.get("old") else []) + [A_lr(v["r"]) for v in sorted(g["lrs"], key=lambda v: (v["date"] or dt.date.min, v["no"]))]}

def tbl_pays(fins):
    return {"title": "Party Payment Entries", "total": True, "heads": [("Date", 60, "d"), ("Party", 180, "t"), ("Kiska", 130, "t"), ("Kaise", 56, "t"), ("Note", 150, "t"), ("Amount", 80, "r")],
            "rows": [[_edate(e) or "", _nm(e.get("party")), fin_what(e), e.get("mode", ""), _nm(e.get("note")), _amt(e)] for e in fins if e["kind"] == "pay"], "acts": [A_fin(e) for e in fins if e["kind"] == "pay"]}

def tbl_drivers(dr):
    return {"title": "Driver Advance Report", "total": True, "heads": [("Driver", 170, "t"), ("Advance diya", 90, "r"), ("Kharcha (advance se)", 100, "r"), ("Salary (advance se)", 100, "r"), ("Lautaya", 80, "r"), ("Baaki", 90, "r")],
            "rows": [[g["name"], g["adv"], g["exp"], g["sal"], g["ret"], g["baki"]] for g in dr]}

def tbl_driver_led(g):
    rows, bal = [], 0.0
    for e in g["led"]:
        a = _amt(e); up = e["kind"] == "dadv"; bal = round(bal + (a if up else -a), 2)
        rows.append([_edate(e) or "", "Advance diya" if up else "Paisa lautaya" if e["kind"] == "dret" else exp_cat(e), _nm(e.get("truck")).upper(), _nm(e.get("note")), a if up else 0, 0 if up else a, bal])
    return {"acts": [A_fin(e) for e in g["led"]], "title": f"{g['name']} - poora hisab", "sheet": "Driver hisab", "total": True, "nosum": ("Bacha",), "heads": [("Date", 60, "d"), ("Kya", 150, "t"), ("Gaadi", 80, "t"), ("Note", 170, "t"), ("Diya", 80, "r"), ("Kata", 80, "r"), ("Bacha", 80, "r")], "rows": rows}

def tbl_emi(er):
    return {"title": "EMI aur Loan Report", "total": True, "nosum": ("Kul kist", "Bhari", "Bachi"), "heads": [("Gaadi", 80, "t"), ("Bank / Finance", 96, "t"), ("Loan rakam", 78, "r"), ("EMI", 64, "r"), ("Kul kist", 40, "n"), ("Bhari", 38, "n"), ("Bachi", 38, "n"),
            ("Kul dena", 80, "r"), ("De chuke", 80, "r"), ("Baaki loan", 80, "r"), ("Agli EMI", 60, "d"), ("Aakhri EMI", 60, "d"), ("Late rakam", 70, "r")],
            "rows": [[g["name"], g["bank"], g["loan"], g["emi"], g["n"], g["done"], g["left_n"], g["total"], g["paid"], g["left"], g["next"] or "", g["last"] or "", g["late"]] for g in er]}

def fin_what(e):
    if e["kind"] == "exp":
        return exp_cat(e)
    if e["kind"] == "pay":
        return f"Bill {e['bill']}" if e.get("bill") else "LR " + ", ".join(e["lrs"]) if e.get("lrs") else "Purani baaki se"
    return FIN_KINDS[e["kind"]]

def period_pick(p, first=0):
    """Samay chunein -> (kab se, kab tak) ya None"""
    today = dt.date.today(); fy0 = today.year if today.month >= 4 else today.year - 1
    mode = st.radio("Kis samay ka?", ["Is mahina", "Mahina chunein", "Financial year", "Apni dates"], index=first, horizontal=True, key=p + "mode")
    if mode in ("Is mahina", "Mahina chunein"):
        a = today.replace(day=1)
        if mode == "Mahina chunein":
            a = st.selectbox("Mahina", [_madd(a, -i) for i in range(36)], format_func=lambda x: x.strftime("%B %Y"), key=p + "month")
        return a, _madd(a, 1) - dt.timedelta(days=1)
    if mode == "Financial year":
        y = st.selectbox("Financial year", [fy0 - k for k in range(5)], format_func=lambda y: f"{y}-{str(y + 1)[2:]}", key=p + "fy")
        return dt.date(y, 4, 1), dt.date(y + 1, 3, 31)
    c1, c2 = st.columns(2)
    a = c1.date_input("Kab se", value=today.replace(day=1), format="DD-MM-YYYY", key=p + "from")
    z = c2.date_input("Kab tak", value=today, format="DD-MM-YYYY", key=p + "to")
    if z < a:
        st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return None
    return a, z

# --- Page: Kharcha / Payment bharna ---
def _trip_pick(book, tk, cur, key):
    """Gaadi ki kaunsi trip: LR no. lautata hai ('' = kisi ek trip ka nahi)"""
    trs = sorted([t for t in book["trips"] if t["truck"] == tk and t["date"]], key=lambda t: t["date"], reverse=True)
    lab = {t["lrs"][0]["no"]: f"{_dmy(t['date'])}  {t['route']}  (LR {t['nos']})" for t in trs}
    now = next((t["lrs"][0]["no"] for t in trs if cur and _norm_no(cur) in [_norm_no(v["no"]) for v in t["lrs"]]), "")
    opts = [""] + list(lab)
    dflt = opts.index(now) if cur is not None else min(1, len(opts) - 1)
    return st.selectbox("Kis trip ka", opts, index=dflt, key=key, format_func=lambda k: lab.get(k, "Kisi ek trip ka nahi (gaadi ka aam kharcha)"))

def _name_pick(box, label, names, cur, key, new_label):
    """List se chunein ya naya likhein"""
    names = list(names); hit = next((i for i, n in enumerate(names) if _pkey(n) == _pkey(cur)), None) if cur else None
    v = box.selectbox(label, names + ["➕ Naya"], index=hit if hit is not None else (None if names else 0), placeholder="Chunein", key=key)
    return _nm(box.text_input(new_label, key=key + "_new")) if v == "➕ Naya" else _nm(v)

def _truck_pick(trucks, cur, key, office=True):
    opts = ([""] if office else []) + list(trucks) + ["+"]
    v = st.selectbox("Gaadi", opts, index=opts.index(cur) if cur in opts else None, placeholder="Gaadi chunein", key=key,
                     format_func=lambda k: OFFICE if k == "" else "➕ Nayi gaadi ka number" if k == "+" else trucks.get(k, k))
    if v == "+":
        n = _nm(st.text_input("Gaadi number", key=key + "_new", placeholder="jaise UP93AT1234")).upper()
        return (truck_key(n), n) if truck_key(n) else (None, "")
    return (v, trucks.get(v, "")) if v is not None else (None, "")

def _fin_done(msg):
    ss = st.session_state
    ss["fin_msg"] = msg; ss["fin_edit"] = None; ss["fin_gen"] = ss.get("fin_gen", 0) + 1
    st.rerun()

def entry_page():
    ss = st.session_state
    st.subheader("💸 Kharcha / Payment")
    if ss.get("fin_msg"):
        st.success(ss.pop("fin_msg"))
    got_ = _fin_load()
    if not got_:
        return
    rows, fins, fleet = got_
    trucks, drivers = all_trucks(rows, fins, fleet), all_drivers(rows, fins, fleet)
    ed = next((e for e in fins if e["id"] == ss.get("fin_edit")), None)
    g = f"fx{ss.get('fin_gen', 0)}_"
    if ed:
        kind = ed["kind"]
        st.info(f"✏️ Entry badal rahe hain: {fmt_d(ed.get('date'))} | {FIN_KINDS[kind]} | ₹ {inr(_amt(ed))}")
    else:
        kind = st.radio("Kya likhna hai?", list(FIN_KINDS), horizontal=True, key="fin_kind", format_func=FIN_KINDS.get)
    e0 = ed or {}
    book = fin_book(rows, fins, skip=e0.get("id"))
    c1, c2 = st.columns(2)
    day = c1.date_input("Date", value=_edate(e0) or ss.get("fin_day") or dt.date.today(), format="DD-MM-YYYY", key=g + "date")
    mode = c2.selectbox("Kaise", PAY_MODES, index=PAY_MODES.index(e0["mode"]) if e0.get("mode") in PAY_MODES else 0, key=g + "mode")
    base = {"kind": kind, "date": str(day), "mode": mode}
    if ed:
        base.update(id=ed["id"], at=ed.get("at"))
    new, err = [], ""
    if kind == "exp":
        tk, truck = _truck_pick(trucks, truck_key(e0.get("truck")) if ed else ss.get("fin_truck"), g + "truck")
        if tk is None:
            err = "Gaadi chunein."
        trip = _trip_pick(book, tk, e0.get("trip_lr", "") if ed else None, g + f"trip_{tk}") if tk else ""
        tdrv = next((t["driver"] for t in book["trips"] if trip and trip in [v["no"] for v in t["lrs"]]), "") or (fleet.get(tk) or {}).get("driver", "")
        by = st.radio("Paisa kisne diya?", ["office", "driver"], index=1 if e0.get("by") == "driver" else 0, horizontal=True, key=g + "by",
                      format_func={"office": "Office / malik ne", "driver": "Driver ne, apne advance se"}.get)
        drv = _name_pick(st, "Driver", drivers, e0.get("driver") if ed else tdrv, g + f"drv_{tk}_{trip}", "Driver ka naam") if by == "driver" or (ed and ed.get("cat") == "Driver Salary") else (e0.get("driver") or tdrv)
        if by == "driver" and not drv:
            err = err or "Driver ka naam chunein."
        base.update({"truck": truck, "trip_lr": trip, "by": by, "driver": drv})
        if ed:
            cat = st.selectbox("Kharcha", EXP_CATS, index=EXP_CATS.index(ed["cat"]) if ed.get("cat") in EXP_CATS else len(EXP_CATS) - 1, key=g + "cat")
            c2n = st.text_input("Other kis cheez ka", value=ed.get("cat2", ""), key=g + "cat2") if cat == "Other" else ""
            new.append({**base, "cat": cat, "cat2": _nm(c2n), "amount": st.number_input("Amount Rs.", min_value=0.0, value=_amt(ed), step=100.0, key=g + "amt")})
            if by == "driver" and cat == "EMI":
                err = err or "EMI driver ke advance se nahi jaati. 'Office / malik ne' chunein."
        else:
            st.caption("Jo kharcha hua sirf wahi bharein, baaki 0 rehne dein. Sab ek saath save hoga.")
            vals = {}
            for i, cat in enumerate(EXP_CATS):
                if i % 2 == 0:
                    cols = st.columns(2)   # har jodi alag line: mobile par bhi kram wahi rehta hai
                vals[cat] = cols[i % 2].number_input(cat + " Rs.", min_value=0.0, value=None, step=100.0, key=g + "a_" + str(i), placeholder="0") or 0.0
            c2n = st.text_input("Other kis cheez ka", key=g + "cat2", placeholder="jaise Parking, RTO") if vals["Other"] else ""
            ej = next((x for x in emi_rows(fleet, fins, day) if truck_key(x["name"]) == tk), None)
            if ej and ej["left"]:
                st.caption(f"Is gaadi ki EMI ₹ {inr(ej['emi'])} hai, agli {_dmy(ej['next']) or '-'}, baaki loan ₹ {inr(ej['left'])}.")
            for cat, a in vals.items():
                if a > 0:
                    x = {**base, "cat": cat, "amount": round(a, 2)}
                    if cat == "Other":
                        x["cat2"] = _nm(c2n)
                    if cat == "EMI":      # EMI hamesha office se, kisi ek trip ki nahi
                        x.update(by="office", trip_lr="")
                    new.append(x)
            tot = sum(x["amount"] for x in new)
            if tot:
                st.markdown(f"**Kul kharcha: ₹ {inr(tot)}**")
            if vals["EMI"] and by == "driver":
                st.caption("EMI office ke kharche mein jaayegi, driver ke advance se nahi kategi.")
            if vals["EMI"] and tk == "":
                err = err or "EMI ke liye gaadi chunein."
        ph = "jaise pump ka naam, slip number"
    elif kind == "pay":
        pr = party_rows(book)
        baki = {_pkey(x["name"]): x for x in pr}
        names = [x["name"] for x in pr if not x["name"].startswith("(")]
        opts = names + ["➕ Naya"]
        cur = next((i for i, n in enumerate(names) if _pkey(n) == _pkey(e0.get("party"))), None) if ed else None
        sel = st.selectbox("Kis party se", opts, index=cur, placeholder="Party chunein", key=g + "party",
                           format_func=lambda n: n if n == "➕ Naya" else f"{n}  |  Baaki ₹ {inr(baki[_pkey(n)]['baki'])}")
        party = _nm(st.text_input("Party ka naam", value=e0.get("party", ""), key=g + "party2")) if sel == "➕ Naya" else _nm(sel)
        if not party:
            err = "Party chunein."
        pg = baki.get(_pkey(party)); full, lrs, bill = (pg or {}).get("baki", 0.0), [], ""
        if pg:
            by_no = {v["no"]: v for v in pg["lrs"]}
            old = [str(x) for x in e0.get("lrs") or []]
            o2 = [("", "")]
            for inv in dict.fromkeys(v["bill"] for v in pg["lrs"] if v["bill"]):
                if sum(book["lrs"][k]["baki"] for k in book["bills"][inv]) > 0 or e0.get("bill") == inv:
                    o2.append(("bill", inv))
            o2 += [("lr", v["no"]) for v in pg["lrs"] if v["baki"] > 0 or (v["no"] in old and not e0.get("bill"))]
            was = ("bill", e0["bill"]) if e0.get("bill") else ("lr", old[0]) if old else ("", "")
            bb = lambda x: full if not x[0] else sum(book["lrs"][k]["baki"] for k in book["bills"][x[1]]) if x[0] == "bill" else by_no[x[1]]["baki"]
            on = st.selectbox("Kiska payment", o2, index=o2.index(was) if was in o2 else 0, key=g + "on_" + _pkey(party),
                              format_func=lambda x: (f"Kisi ek ka nahi (sabse purani baaki pehle kategi)" if not x[0] else f"Bill {x[1]}" if x[0] == "bill" else f"LR {x[1]}  |  {_dmy(by_no[x[1]]['date'])}") + f"  |  Baaki ₹ {inr(bb(x))}")
            full = round(bb(on), 2)
            if on[0] == "bill":
                bill, lrs = on[1], [book["lrs"][k]["no"] for k in book["bills"][on[1]]]
            elif on[0] == "lr":
                lrs = [on[1]]
        amt = st.number_input("Kitna aaya Rs.", min_value=0.0, value=_amt(ed) if ed else None, step=100.0, placeholder="0", key=g + "amt") or 0.0
        if pg and amt > full + .5:
            st.warning(f"Baaki ₹ {inr(full)} hai, aap ₹ {inr(amt)} likh rahe hain. Zyada paisa is party ke doosre baaki LR mein, ya uske khaate mein jama rahega.")
        new.append({**base, "party": party, "lrs": lrs, "bill": bill, "amount": round(amt, 2)})
        ph = "jaise cheque number, UTR"
    elif kind == "due":
        party = _name_pick(st, "Kis party ka", [x["name"] for x in party_rows(book) if not x["name"].startswith("(")], e0.get("party"), g + "party", "Party ka naam")
        if not party:
            err = "Party chunein."
        st.caption("Software shuru karne se pehle jo paisa party se lena baaki tha, wo ek baar yahan likhein. Date wahi rakhein jis din tak ka baaki hai.")
        amt = st.number_input("Kitna baaki tha Rs.", min_value=0.0, value=_amt(ed) if ed else None, step=100.0, placeholder="0", key=g + "amt") or 0.0
        base["mode"] = ""
        new.append({**base, "party": party, "amount": round(amt, 2)})
        ph = "jaise purani book ka page"
    else:
        drv = _name_pick(st, "Driver", drivers, e0.get("driver"), g + "drv", "Driver ka naam")
        if not drv:
            err = "Driver ka naam chunein."
        db_ = next((x for x in driver_rows([e for e in fins if e["id"] != e0.get("id")]) if _pkey(x["name"]) == _pkey(drv)), None)
        if db_:
            st.caption(f"{db_['name']} ke paas abhi ₹ {inr(db_['baki'])} baaki hai." if db_["baki"] >= 0 else f"{db_['name']} ko abhi ₹ {inr(-db_['baki'])} dena hai.")
        tk, truck = _truck_pick(trucks, truck_key(e0.get("truck")) if ed else "", g + "dtruck")
        amt = st.number_input("Amount Rs.", min_value=0.0, value=_amt(ed) if ed else None, step=100.0, placeholder="0", key=g + "amt") or 0.0
        if kind == "dadv":
            st.caption("Advance khud kharcha nahi hai. Driver jab diesel, toll waghera ka hisab de to 'Gaadi ka kharcha' mein 'Driver ne, apne advance se' chunkar likhein.")
        new.append({**base, "driver": drv, "truck": truck, "amount": round(amt, 2)})
        ph = ""
    note = _nm(st.text_input("Note", value=e0.get("note", ""), key=g + "note", placeholder=ph))
    b1, b2 = st.columns(2)
    if b1.button("💾 Entry badlein" if ed else "💾 Save karein", type="primary", use_container_width=True, key="fin_save_btn"):
        new = [{**x, "note": note} for x in new if x["amount"] > 0]
        if err or not new:
            st.error(err or "Amount bharein.")
        else:
            try:
                fin_save(*new)
            except Exception as e:
                st.error(f"Save nahi hua: {e}")
            else:
                ss["fin_day"] = day
                if kind == "exp":
                    ss["fin_truck"] = tk
                _fin_done(f"{FIN_KINDS[kind]}: ₹ {inr(sum(x['amount'] for x in new))} save ho gaya.")
    if ed and b2.button("✖️ Badalna chhodein", use_container_width=True, key="fin_cancel"):
        _fin_done("")

    st.divider()
    st.markdown("**Likhi hui entries**")
    if not fins:
        st.caption("Abhi koi entry nahi hai."); return
    f1, f2 = st.columns(2)
    mo = f1.selectbox("Mahina", ["Sab"] + sorted({str(e.get("date"))[:7] for e in fins}, reverse=True), index=1, key="fin_lm",
                      format_func=lambda m: m if m == "Sab" else dt.date.fromisoformat(m + "-01").strftime("%B %Y"))
    ty = f2.selectbox("Kya", ["Sab"] + list(FIN_KINDS), key="fin_lt", format_func=lambda k: FIN_KINDS.get(k, k))
    show = [e for e in reversed(fins) if (mo == "Sab" or str(e.get("date")).startswith(mo)) and ty in ("Sab", e["kind"])]
    who = lambda e: _nm(e.get("party")) if e["kind"] in ("pay", "due") else _nm(e.get("driver")) if e["kind"] != "exp" else _nm(e.get("truck")).upper() or "Office"
    pick_table(pd.DataFrame([{"Date": fmt_d(e.get("date")), "Kya": fin_what(e), "Gaadi / Party / Driver": who(e), "Amount": inr(_amt(e)), "Kaise": "Driver" if e.get("by") == "driver" else e.get("mode", ""), "Note": _nm(e.get("note"))} for e in show],
                              columns=["Date", "Kya", "Gaadi / Party / Driver", "Amount", "Kaise", "Note"]), [A_fin(e) for e in show], "fin_tbl"); st.caption(CLICK)

# --- Page: apni gaadiyan aur EMI ---
def fleet_page():
    ss = st.session_state
    st.subheader("🚚 Meri Gaadiyan / EMI")
    if ss.get("fl_msg"):
        st.success(ss.pop("fl_msg"))
    got_ = _fin_load()
    if not got_:
        return
    rows, fins, fleet = got_
    def save(f, msg):
        try:
            kv_set(FLEET_KEY, json.dumps(f, ensure_ascii=False))
        except Exception as e:
            st.error(f"Save nahi hua: {e}"); return
        ss["fl_msg"] = msg; ss["fl_gen"] = ss.get("fl_gen", 0) + 1; st.rerun()
    g = f"fl{ss.get('fl_gen', 0)}_"
    with st.expander("➕ Gaadiyan jodein (sab ek saath bhi)", expanded=not fleet):
        extra = [n for k, n in all_trucks(rows, fins, {}).items() if k not in fleet]
        frm = st.multiselect("LR mein aayi gaadiyan", extra, key=g + "from", placeholder="Apni gaadiyan chunein") if extra else []
        txt = st.text_area("Ya gaadi number likhein, har line mein ek", key=g + "txt", placeholder="UP93AT1234\nGJ01AB5678")
        if st.button("Jodein", type="primary", key="fl_add"):
            f = dict(fleet); n0 = len(f)
            for x in list(frm) + re.split(r"[\n,;]+", txt):
                if truck_key(x) and truck_key(x) not in f:
                    f[truck_key(x)] = {"name": _nm(x).upper()}
            if len(f) == n0:
                st.error("Koi nayi gaadi nahi mili. Number likhein ya chunein.")
            else:
                save(f, f"{len(f) - n0} gaadi jud gayi. Kul {len(f)}.")
    if not fleet:
        st.info("Apni gaadiyan jodein. Dashboard par sab ek saath dikhengi, jinki abhi koi LR na ho wo bhi."); return
    st.markdown(f"**Kul {len(fleet)} gaadi**")
    pick_table(pd.DataFrame([{"Gaadi": v.get("name", x), "Driver": v.get("driver", ""), "Bank / Finance": v.get("bank", ""), "EMI": inr(num(v.get("emi"))) if num(v.get("emi")) else "", "LR": sum(1 for r in rows if truck_key(r.get("truck")) == x)} for x, v in sorted(fleet.items())]),
               [{"e": (_fl_edit_cb, (x,)), "d": ("fleet", x)} for x in sorted(fleet)], "fl_list"); st.caption(CLICK)
    k = st.selectbox("Gaadi ki detail / EMI bharein", sorted(fleet), key="fl_pick", format_func=lambda k: fleet.get(k, {}).get("name", k))
    f = fleet[k]; p = g + k + "_"
    a, b = st.columns(2)
    drv = a.text_input("Driver", value=f.get("driver", ""), key=p + "drv")
    bank = b.text_input("Bank / Finance company", value=f.get("bank", ""), key=p + "bank")
    loan = a.number_input("Loan ki rakam Rs.", min_value=0.0, value=num(f.get("loan")), step=10000.0, key=p + "loan")
    emi = b.number_input("EMI Rs. (loan na ho to 0)", min_value=0.0, value=num(f.get("emi")), step=500.0, key=p + "emi")
    kist = a.number_input("Kul kitni kist", min_value=0, max_value=360, value=int(num(f.get("kist"))), key=p + "kist")
    pehle = b.number_input("Kitni kist pehle bhar chuke", min_value=0, max_value=360, value=int(num(f.get("pehle"))), key=p + "pehle",
                           help="Sirf wo kist jo is software mein 'EMI' kharche ke roop mein nahi likhi hai.")
    first = a.date_input("Pehli EMI ki date", value=_edate({"date": f.get("first")}), min_value=dt.date(2010, 1, 1), max_value=dt.date(2045, 12, 31), format="DD-MM-YYYY", key=p + "first")
    if st.button("💾 Save", type="primary", use_container_width=True, key="fl_save"):
        if emi and (not kist or not first):
            st.error("EMI ke saath kul kist aur pehli EMI ki date bhi bharein.")
        elif pehle > kist:
            st.error("Bhari hui kist, kul kist se zyada nahi ho sakti.")
        else:
            save({**fleet, k: {**f, "driver": _nm(drv), "bank": _nm(bank), "loan": loan, "emi": emi, "kist": kist, "pehle": pehle, "first": str(first or "")}}, f"{f.get('name', k)} save ho gayi.")
    er = emi_rows(fleet, fins)
    if er:
        st.markdown("**Sabhi gaadiyon ki EMI**"); show_table(tbl_emi(er), key="fl_tbl")

# --- Page: Dashboard ---
def _bars(tw):
    """Net profit ki bar: fayda neela, nuksaan laal"""
    import altair as alt
    df = pd.DataFrame([{"Gaadi": g["name"], "Net Profit": g["profit"], "Kamai": g["income"], "Kharcha": g["exp"], "x": "Nuksaan" if g["profit"] < 0 else "Fayda"} for g in tw])
    st.altair_chart(alt.Chart(df).mark_bar(cornerRadiusEnd=3, height=16).encode(
        x=alt.X("Net Profit:Q", title="Net Profit (Rs)", axis=alt.Axis(format="~s")), y=alt.Y("Gaadi:N", sort="-x", title=None, axis=alt.Axis(labelLimit=150)),
        color=alt.Color("x:N", scale=alt.Scale(domain=["Fayda", "Nuksaan"], range=["#2a78d6", "#d03b3b"]), legend=alt.Legend(title=None, orient="top")),
        tooltip=["Gaadi", alt.Tooltip("Kamai:Q", format=",.2f"), alt.Tooltip("Kharcha:Q", format=",.2f"), alt.Tooltip("Net Profit:Q", format=",.2f")]).properties(height=max(90, 28 * len(df) + 60)), use_container_width=True)

NOTE_CALC = "Kamai = LR ka Freight + Labour (bill bana ho to bill ki rakam). Net Profit = Kamai - Kharcha. Trip ka kharcha us trip ki date mein gina jaata hai."

def dashboard_page():
    st.subheader("📈 Dashboard")
    p = period_pick("ds_")
    got_ = _fin_load() if p else None
    if not got_:
        return
    (a, z), (rows, fins, fleet) = p, got_
    book = fin_book(rows, fins); tw = truck_wise(book, a, z, all_trucks(rows, fins, fleet))
    # apni gaadi hamesha; baaki tabhi jab is samay mein kuch hua ho
    tw = [g for g in tw if g["key"] in fleet or g["trips"] or g["exp"]]
    s = fin_slice(book, a, z)["sum"]; period = f"{_dmy(a)} to {_dmy(z)}"
    m = st.columns(3)
    m[0].metric("Kul Kamai", f"₹ {inr(s['income'])}"); m[1].metric("Kul Kharcha", f"₹ {inr(s['exp'])}")
    m[2].metric("Net Profit" if s["profit"] >= 0 else "Nuksaan", f"₹ {inr(abs(s['profit']))}")
    st.caption(f"{period}  |  {NOTE_CALC}")
    er = emi_rows(fleet, fins); late = [x for x in er if x["late"] > 0]
    if late:
        st.warning("EMI baaki hai: " + ", ".join(f"{x['name']} (₹ {inr(x['late'])})" for x in late))
    pr, dr = party_rows(book), driver_rows(fins)
    n = st.columns(3)
    n[0].metric("Party se lena (aaj tak)", f"₹ {inr(sum(x['baki'] for x in pr))}"); n[1].metric("Drivers ke paas", f"₹ {inr(sum(x['baki'] for x in dr))}")
    n[2].metric("Baaki loan", f"₹ {inr(sum(x['left'] for x in er))}")
    if not tw:
        st.info("Is samay mein koi LR ya kharcha nahi hai. '🚚 Meri Gaadiyan / EMI' mein apni gaadiyan jod lein."); return
    if not fleet:
        st.caption("Apni saari gaadiyan yahan hamesha dekhne ke liye '🚚 Meri Gaadiyan / EMI' mein unke number jodein.")
    real = [g for g in tw if g["key"] and (g["trips"] or g["exp"])]
    if real:
        best, worst = max(real, key=lambda g: g["profit"]), min(real, key=lambda g: g["profit"])
        st.markdown(f"**Sabse zyada kamane wali:** {best['name']} (₹ {inr(best['profit'])})" + (f"  \n**Sabse zyada nuksaan:** {worst['name']} (₹ {inr(-worst['profit'])})" if worst["profit"] < 0 else ""))
        _bars([g for g in tw if g["trips"] or g["exp"]])
    t = {"title": "Sabhi gaadiyon ki report", "total": True, "heads": [("Gaadi", 120, "t"), ("Trip", 40, "n"), ("Kul Kamai", 90, "r"), ("Kul Kharcha", 90, "r"), ("Net Profit", 90, "r"), ("Loss", 80, "r"), ("Party se baaki", 90, "r")],
         "rows": [[g["name"], g["trips"], g["income"], g["exp"], max(g["profit"], 0), max(-g["profit"], 0), g["baki"]] for g in sorted(tw, key=lambda g: (g["key"] == "", -g["profit"]))]}
    show_table(t, key="ds_tbl")
    fin_out("Dashboard - Sabhi gaadiyan", period, [t, {**tbl_trucks(tw), "title": "Kharcha kis cheez mein"}], (("Kul Kamai", s["income"]), ("Kul Kharcha", s["exp"]), ("Net Profit / Loss", s["profit"])), "ds")

# --- Page: 6 report ---
def hisab_page():
    st.subheader("💰 Hisab Reports")
    R = ["Truck Wise", "Monthly Profit & Loss", "Trip Wise", "Party Payment", "Driver Advance", "EMI / Loan"]
    w = st.selectbox("Kaunsi report?", R, key="hs_which")
    p = period_pick("hs_", 0) if w in ("Truck Wise", "Trip Wise") else None
    if w in ("Truck Wise", "Trip Wise") and not p:
        return
    got_ = _fin_load()
    if not got_:
        return
    rows, fins, fleet = got_
    book = fin_book(rows, fins); trucks = all_trucks(rows, fins, fleet); today = "Aaj tak (" + _dmy(dt.date.today()) + ")"
    mets = lambda s: (("Kul Kamai", s["income"]), ("Kul Kharcha", s["exp"]), ("Net Profit" if s["profit"] >= 0 else "Nuksaan", s["profit"]))
    def cards(ms):
        for c, (n, v) in zip(st.columns(len(ms)), ms):
            c.metric(n, f"₹ {inr(v)}")
    if w in ("Truck Wise", "Trip Wise"):
        a, z = p; period = f"{_dmy(a)} to {_dmy(z)}"
        tk = st.selectbox("Gaadi", ["*"] + list(trucks), key="hs_truck", format_func=lambda k: "Sabhi gaadiyan" if k == "*" else trucks.get(k, k))
        sl = fin_slice(book, a, z, None if tk == "*" else tk); ms = mets(sl["sum"]); cards(ms); st.caption(NOTE_CALC)
        name = "" if tk == "*" else " - " + trucks[tk]
        if w == "Truck Wise" and tk == "*":
            ts = [tbl_trucks([g for g in truck_wise(book, a, z, trucks) if g["key"] in fleet or g["trips"] or g["exp"]])]
        elif w == "Truck Wise":
            ts = [{"title": "Kharcha kis cheez mein", "total": True, "heads": [("Kharcha", 200, "t"), ("Amount", 90, "r")], "rows": [[c, v] for c, v in cat_sum(sl).items() if v]}, tbl_trips(sl["trips"]), tbl_exps(sl["exps"])]
        else:
            ts = [tbl_trips(sl["trips"])]
            if sl["loose"]:
                st.caption(f"Isme ₹ {inr(sl['sum']['loose'])} ka kharcha kisi ek trip ka nahi hai (jaise EMI, insurance), wo neeche alag dikhega.")
                ts.append({**tbl_exps([(e, None) for e in sl["loose"]]), "title": "Trip ke alawa kharcha"})
        for i, t in enumerate(ts):
            st.markdown(f"**{t['title']}**"); show_table(t, key=f"hs_t{i}")
        if w == "Trip Wise" and any(t["exp"] for t in sl["trips"]):
            trs = [t for t in sl["trips"] if t["exp"]]
            i = st.selectbox("Kisi trip ka kharcha khol kar dekhein", range(len(trs)), index=None, placeholder="Trip chunein", key="hs_trip",
                             format_func=lambda i: f"{_dmy(trs[i]['date'])} | {trs[i]['name']} | {trs[i]['route']}" if i < len(trs) else "")
            if i is not None and i < len(trs):
                show_table(tbl_exps([(e, None) for e in trs[i]["exp"]]), key="hs_tx")
        fin_out(w + " Report" + name, period, ts, ms, "hs"); return
    if w == "Monthly Profit & Loss":
        today_ = dt.date.today(); fy0 = today_.year if today_.month >= 4 else today_.year - 1
        y = st.selectbox("Financial year", [fy0 - k for k in range(5)], format_func=lambda y: f"{y}-{str(y + 1)[2:]}", key="hs_fy")
        a, z = dt.date(y, 4, 1), dt.date(y + 1, 3, 31)
        mr = [g for g in month_rows(book, a, z) if g["m"] <= today_ or g["income"] or g["exp"]]
        s = fin_slice(book, a, z)["sum"]; ms = mets(s); cards(ms); st.caption(NOTE_CALC)
        t = tbl_months(mr); show_table(t, key="hs_m"); fin_out("Monthly Profit and Loss", f"{y}-{str(y + 1)[2:]}", [t], ms, "hs"); return
    if w == "Party Payment":
        pr = party_rows(book)
        if not pr:
            st.info("Abhi koi LR nahi hai."); return
        only = st.checkbox("Sirf jinse paisa baaki hai", value=True, key="hs_only")
        sh = [g for g in pr if g["baki"] > 0] if only else pr
        cards((("Kul rakam", sum(g["due"] for g in pr)), ("Mil chuka", sum(g["got"] for g in pr)), ("Baaki", sum(g["baki"] for g in pr))))
        st.caption("Party: bill bana ho to bill wali party, To Pay LR mein consignee, baaki mein consignor. LR ka advance aur 'Paid' LR mila hua gina jaata hai.")
        ts = [tbl_parties(sh)]; show_table(ts[0], key="hs_p")
        i = st.selectbox("Ek party ka poora hisab", [g["name"] for g in pr], index=None, placeholder="Party chunein", key="hs_party")
        g = next((g for g in pr if g["name"] == i), None)
        if g:
            ts = [tbl_party_lrs(g), {**tbl_pays([e for e in fins if e["kind"] == "pay" and (_pkey(e.get("party")) == _pkey(i))]), "title": "Aaye hue payment"}]
            for j, t in enumerate(ts):
                st.markdown(f"**{t['title']}**"); show_table(t, key=f"hs_pp{j}")
            if g["extra"]:
                st.caption(f"₹ {inr(g['extra'])} zyada jama hai, agle LR mein apne aap katega.")
        fin_out("Party Payment" + (f" - {i}" if g else ""), today, ts, (("Kul rakam", g["due"]), ("Mil chuka", g["got"]), ("Baaki", g["baki"])) if g else (), "hs"); return
    if w == "Driver Advance":
        dr = driver_rows(fins)
        if not dr:
            st.info("Abhi kisi driver ko advance nahi likha. '💸 Kharcha / Payment' > 'Driver ko advance diya' se likhein."); return
        ts = [tbl_drivers(dr)]; show_table(ts[0], key="hs_d")
        st.caption("Baaki = advance - advance se kiya kharcha - advance mein kati salary - lautaya paisa. Minus (-) ka matlab driver ko itna dena hai.")
        i = st.selectbox("Ek driver ka poora hisab", [g["name"] for g in dr], index=None, placeholder="Driver chunein", key="hs_drv")
        g = next((g for g in dr if g["name"] == i), None)
        if g:
            ts = [tbl_driver_led(g)]; show_table(ts[0], key="hs_dl")
        fin_out("Driver Advance" + (f" - {i}" if g else ""), today, ts, (("Advance diya", g["adv"]), ("Kata / lautaya", round(g["exp"] + g["sal"] + g["ret"], 2)), ("Baaki", g["baki"])) if g else (), "hs"); return
    er = emi_rows(fleet, fins)
    if not er:
        st.info("Kisi gaadi ki EMI nahi bhari. '🚚 Meri Gaadiyan / EMI' mein bharein."); return
    ms = (("De chuke", sum(g["paid"] for g in er)), ("Baaki loan", sum(g["left"] for g in er)), ("Late rakam", sum(g["late"] for g in er)))
    cards(ms); show_table(tbl_emi(er), key="hs_e")
    st.caption("Baaki loan = bachi hui kist x EMI (byaj sahit), bank ka foreclosure amount alag ho sakta hai. EMI bharne par '💸 Kharcha / Payment' mein us gaadi ki EMI likhein, yahan apne aap ghat jaayegi.")
    fin_out("EMI aur Loan Report", today, [tbl_emi(er)], ms, "hs")

# ---------- 📗 PARTY LEDGER: Consignor / Consignee ka khaata - daily, weekly, monthly; PDF, Excel, WhatsApp Web ----------
# Rakam aur payment wahi hain jo Hisab Reports > Party Payment mein (fin_book), isliye dono jagah baaki ek hi aata hai.
from urllib.parse import quote
LIVE_URL = "https://jhansi-ahmedabad-road-lines.streamlit.app"   # Company Details mein app ka link na ho to ledger link ke liye
LINK_DAYS = 90

def ist_today():
    """India ki aaj ki date (online server ki ghadi UTC mein hoti hai)."""
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)).date()

def party_rec(name):
    return bill_parties().get(_pkey(name)) or {}

def party_mob_save(name, mob):
    """Party ka WhatsApp number yaad rakho."""
    p = bill_parties(); rec = dict(p.get(_pkey(name)) or {"name": _nm(name), "addr": "", "tax": "NONE"})
    if rec.get("mob", "") != mob:
        rec["mob"] = mob; p[_pkey(name)] = rec
        kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False)); party_names.clear()

def ledger_make(party, d1, d2, every=False, book=None):
    """Party ka khaata. every=True: jin LR ka bhada doosri party degi wo bhi isi khaate mein."""
    book = book or fin_book(lr_all(), fin_all())
    me = _pkey(party); ent, other = [], 0
    for v in book["lrs"].values():
        r, day = v["r"], v["date"] or dt.date.min
        roles = [t for t, k in (("Consignor", "consignor"), ("Consignee", "consignee")) if _pkey(r.get(k)) == me]
        mine = _pkey(v["party"]) == me
        if not mine and not roles:
            continue
        cr_, ce_ = _nm(r.get("consignor")), _nm(r.get("consignee"))
        opp = f"To: {ce_}" if "Consignor" in roles and ce_ else f"From: {cr_}" if "Consignee" in roles and cr_ else "" if roles else f"{cr_} / {ce_}".strip(" /")
        txt = " | ".join(x for x in (f"{_nm(r.get('frm'))} - {_nm(r.get('to'))}".strip(" -"), _nm(r.get("truck")).upper(), lr_goods(r), opp, f"Bill {v['bill']}" if v["bill"] else "") if x)
        paid = r.get("ftype") == "Paid"
        e = {"date": day, "o": 0, "no": v["no"], "txt": txt, "type": r.get("ftype", ""), "dr": 0.0, "cr": 0.0}
        if mine or every:
            got = v["due"] if paid else round(num(r.get("advance")), 2)
            ent.append(dict(e, dr=v["due"]))
            if got:
                ent.append(dict(e, o=1, txt="Bhada mila (Paid)" if paid else "Advance mila", type="", cr=got))
        else:
            if d1 <= day <= d2:
                other += 1
            ent.append(dict(e, txt=txt + f" | Bhada {v['party']} dega"))
    for e in book["olds"]:
        if _pkey(e.get("party")) == me:
            ent.append({"date": _edate(e) or dt.date.min, "o": -1, "no": "", "txt": " | ".join(x for x in ("Purana bakaya", _nm(e.get("note"))) if x), "type": "", "dr": _amt(e), "cr": 0.0})
    for who, e, a in book["credits"]:
        if who == me:
            what = fin_what(e) if e.get("bill") or e.get("lrs") else ""
            ent.append({"date": _edate(e) or dt.date.min, "o": 2, "no": "", "txt": " | ".join(x for x in ("Payment mila", what, e.get("mode"), _nm(e.get("note"))) if x), "type": "", "dr": 0.0, "cr": a})
    ent.sort(key=lambda e: (e["date"], e["o"] if e["o"] in (-1, 2) else 0, e["no"], e["o"]))
    opening = round(sum(e["dr"] - e["cr"] for e in ent if e["date"] < d1), 2)
    cur = [e for e in ent if d1 <= e["date"] <= d2]; bal = opening
    for e in cur:
        bal = round(bal + e["dr"] - e["cr"], 2); e["bal"] = bal
    return {"party": party, "from": d1, "to": d2, "rows": cur, "opening": opening, "closing": bal, "other": other,
            "dr": round(sum(e["dr"] for e in cur), 2), "cr": round(sum(e["cr"] for e in cur), 2)}

def drcr(x):
    """+ = party se lena (Dr), - = party ka jama (Cr)."""
    return f"{inr(abs(x))} {'Dr' if x > 0 else 'Cr'}" if round(x, 2) else "0.00"

def led_period(L):
    a, b = L["from"].strftime("%d-%m-%Y"), L["to"].strftime("%d-%m-%Y")
    return a if a == b else f"{a} se {b}"

def led_name(L):
    who = re.sub(r"[^\w\- ]", "", L["party"]).strip() or "Party"
    return f"Ledger_{who}_{led_period(L).replace(' ', '_')}".replace(" ", "_")

def led_who(L):
    r = party_rec(L["party"])
    return " | ".join(x for x in (_nm(str(r.get("addr") or "").replace("\n", ", ")), f"Mob: {r['mob']}" if r.get("mob") else "", f"GSTIN: {r['gstin']}" if r.get("gstin") else "") if x)

def ledger_pdf(L):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    NV, SOFT, TOT = colors.Color(.30, .06, .26), colors.Color(.98, .95, .97), colors.Color(.99, .92, .96)
    def P(s, sz=8, al=0, col=colors.black, bold=False):
        return Paragraph(escape(str(s if s is not None else "")), ParagraphStyle("p", fontName=FB if bold else FR, fontSize=sz, leading=sz * 1.25, alignment=al, textColor=col, splitLongWords=1))
    W = 555
    el = [Spacer(1, 30), P(cfg("TAGLINE"), 9, 1, bold=True), P(cfg("COMPANY_ADDRESS"), 8, 1),
          P(f"Mob: {cfg('MOBILES')}  |  GSTIN: {cfg('GSTIN')}", 8, 1), Spacer(1, 5),
          Table([[P("PARTY LEDGER", 11, 1, colors.white, True)]], colWidths=[W], style=[("BACKGROUND", (0, 0), (-1, -1), NV), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])]
    who = led_who(L)
    el.append(Table([[[P(L["party"], 10.5, 0, bold=True)] + ([P(who, 8)] if who else []), P("Period: " + led_period(L), 9, 2, bold=True)]], colWidths=[W * .62, W * .38],
                    style=[("BOX", (0, 0), (-1, -1), .6, colors.grey), ("BACKGROUND", (0, 0), (-1, -1), SOFT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    el.append(Spacer(1, 5))
    body = [[P(x, 8, 1, colors.white, True) for x in ("Date", "LR No.", "Particulars", "Type", "Debit (Rs)", "Credit (Rs)", "Balance (Rs)")]]
    body.append([P("")] * 2 + [P("Opening Balance", bold=True)] + [P("")] * 3 + [P(drcr(L["opening"]), al=2, bold=True)])
    for e in L["rows"]:
        body.append([P(e["date"].strftime("%d-%m-%Y"), al=1), P(e["no"], al=1), P(e["txt"]), P(e["type"], al=1),
                     P(inr(e["dr"]) if e["dr"] else "", al=2), P(inr(e["cr"]) if e["cr"] else "", al=2), P(drcr(e["bal"]), al=2)])
    body.append([P("")] * 2 + [P("Total", bold=True), P(""), P(inr(L["dr"]), al=2, bold=True), P(inr(L["cr"]), al=2, bold=True), P("")])
    body.append([P("")] * 2 + [P("Closing Balance", 9, bold=True)] + [P("")] * 3 + [P(drcr(L["closing"]), 9, 2, bold=True)])
    el.append(Table(body, colWidths=[56, 52, 191, 38, 68, 68, 82], repeatRows=1, style=TableStyle([
        ("GRID", (0, 0), (-1, -1), .5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), NV), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 1), (-1, 1), SOFT), ("BACKGROUND", (0, -2), (-1, -1), TOT),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)])))
    el += [Spacer(1, 6), P("Dr = party se lena hai, Cr = party ka jama hai.", 7.5)]
    bank = [f"{k}: {v}" for k, v in (("Bank", cfg("BANK_NAME")), ("A/c", cfg("BANK_AC")), ("IFSC", cfg("BANK_IFSC"))) if v]
    if bank and L["closing"] > 0:
        el += [Spacer(1, 4), P("Payment ke liye - " + ", ".join(bank), 9, bold=True)]
    el += [Spacer(1, 30), P("For " + cfg("COMPANY_NAME"), 9, 2, bold=True)]
    buf = io.BytesIO()
    def foot(c, doc):
        c.setFont(FR, 7.5); c.drawString(20, 14, comp_full()); c.drawRightString(575, 14, f"Page {doc.page}")
    def first(c, doc):
        draw_name(c, 298 - 200, 822, 400); foot(c, doc)
    SimpleDocTemplate(buf, pagesize=(595, 842), leftMargin=14, rightMargin=14, topMargin=20, bottomMargin=28, title="Party Ledger", author=comp_full()).build(el, onFirstPage=first, onLaterPages=foot)
    return buf.getvalue()

def ledger_xlsx(L):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    thin = Side(style="thin", color="9E9E9E"); bx = Border(left=thin, right=thin, top=thin, bottom=thin)
    F = lambda **k: Font(name="Arial", **k)
    fill = lambda c: PatternFill("solid", fgColor=c)
    wb = Workbook(); ws = wb.active; ws.title = "Party Ledger"
    for r, (t, sz, col, bg, h) in enumerate(((comp_full(), 16, "D6138B", None, 26), (cfg("COMPANY_ADDRESS"), 9.5, "333333", None, 18), ("PARTY LEDGER", 12.5, "FFFFFF", "4D0F42", 22),
                                             (f"{L['party']}     |     Period: {led_period(L)}", 11, "000000", "FAF2F7", 22), (led_who(L), 9.5, "333333", None, 18)), 1):
        ws.merge_cells(f"A{r}:G{r}"); x = ws.cell(r, 1, t); x.data_type = "s"; x.font = F(size=sz, bold=r not in (2, 5), color=col)
        x.alignment = Alignment(horizontal="center", vertical="center"); ws.row_dimensions[r].height = h
        if bg:
            x.fill = fill(bg)
    for i, (t, w) in enumerate((("Date", 13), ("LR No.", 13), ("Particulars", 58), ("Type", 10), ("Debit (Rs)", 15), ("Credit (Rs)", 15), ("Balance (Rs)", 17)), 1):
        x = ws.cell(7, i, t); x.font = F(size=10, bold=True, color="FFFFFF"); x.fill = fill("D6138B"); x.border = bx
        x.alignment = Alignment(horizontal="center", vertical="center"); ws.column_dimensions["ABCDEFG"[i - 1]].width = w
    out = [(None, "", "Opening Balance", "", None, None, L["opening"])]
    for k, e in enumerate(L["rows"]):
        r = 9 + k
        out.append((e["date"], e["no"], e["txt"], e["type"], e["dr"] or None, e["cr"] or None, f"=G{r - 1}+N(E{r})-N(F{r})"))
    last = 8 + len(L["rows"])
    out.append((None, "", "Total", "", f"=SUM(E8:E{last})", f"=SUM(F8:F{last})", None))
    out.append((None, "", "Closing Balance", "", None, None, f"=G{last}"))
    for k, vals in enumerate(out):
        r = 8 + k; bold = k == 0 or k >= len(out) - 2
        for i, v in enumerate(vals, 1):
            x = ws.cell(r, i, v); x.font = F(size=10, bold=bold); x.border = bx
            if i in (2, 3, 4) and v:
                x.data_type = "s"
            x.alignment = Alignment(vertical="center", wrap_text=i == 3, horizontal="center" if i in (1, 2, 4) else None)
            if i == 1:
                x.number_format = "dd-mm-yyyy"
            if i in (5, 6):
                x.number_format = "#,##0.00"
            if i == 7:
                x.number_format = '#,##0.00" Dr";#,##0.00" Cr";0.00'
            if bold:
                x.fill = fill("FAF2F7" if k == 0 else "FCE9F3")
        _xl_wrap_row(ws, r, [(3, 58)])
    ws.cell(9 + len(out), 1, "Dr = party se lena hai, Cr = party ka jama hai.").font = F(size=9, color="666666")
    ws.freeze_panes = "A8"; ws.sheet_view.showGridLines = False
    ws.page_setup.paperSize = ws.PAPERSIZE_A4; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True; ws.print_title_rows = "7:7"
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

# ---- ledger ka signed link (party bina password sirf apna yahi khaata dekh sakti hai) ----
def _led_secret():
    k = str(S.get("QR_SECRET") or "") or str(S.get("SUPABASE_KEY") or "")
    if not k:
        raise RuntimeError("secret nahi hai")
    return k.encode()

def _led_sig(tok):
    return base64.urlsafe_b64encode(hmac.new(_led_secret() + b"/ledger/" + TABLE.encode() + b"/", tok.encode(), hashlib.sha256).digest()[:15]).decode()

def ledger_link(L, every):
    if not _sb():
        return ""   # laptop ka data internet par nahi hota
    base = str(cfg("APP_URL")).strip().rstrip("/") or LIVE_URL
    base = base if base.startswith("http") else "https://" + base
    exp = ist_today() + dt.timedelta(days=LINK_DAYS)
    tok = base64.urlsafe_b64encode(json.dumps([L["party"], str(L["from"]), str(L["to"]), int(every), str(exp)], ensure_ascii=False).encode()).decode().rstrip("=")
    return f"{base}/?lg={tok}&s={_led_sig(tok)}"

def ledger_from_link(tok, sig):
    """Sahi aur chalu link ho to ledger, warna None."""
    if not hmac.compare_digest(str(sig).encode(), _led_sig(str(tok)).encode()):
        return None
    party, a, b, every, exp = json.loads(base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)))
    if ist_today() > dt.date.fromisoformat(exp):
        return None
    return ledger_make(party, dt.date.fromisoformat(a), dt.date.fromisoformat(b), bool(every))

def ledger_table(L):
    t = [{"Date": "", "LR No.": "", "Particulars": "Opening Balance", "Type": "", "Debit": "", "Credit": "", "Balance": drcr(L["opening"])}]
    t += [{"Date": e["date"].strftime("%d-%m-%Y"), "LR No.": e["no"], "Particulars": e["txt"], "Type": e["type"], "Debit": inr(e["dr"]) if e["dr"] else "",
           "Credit": inr(e["cr"]) if e["cr"] else "", "Balance": drcr(e["bal"])} for e in L["rows"]]
    t.append({"Date": "", "LR No.": "", "Particulars": "Closing Balance", "Type": "", "Debit": inr(L["dr"]), "Credit": inr(L["cr"]), "Balance": drcr(L["closing"])})
    st.dataframe(pd.DataFrame(t), hide_index=True, use_container_width=True)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

def wa_phone(raw):
    """'98765 43210 / 91...' mein se pehla sahi number, 91 ke saath; na mile to khaali."""
    for part in re.split(r"[,/;]| {2,}", str(raw or "")):
        n = re.sub(r"\D", "", part).lstrip("0")
        if len(n) == 10:
            return "91" + n
        if 11 <= len(n) <= 15:
            return n
    return ""

def wa_file_button(pdf, xls, name, url):
    """Ek click: PDF + Excel download, aur party ki WhatsApp Web chat khulti hai (file 📎 se lagani hoti hai)."""
    import streamlit.components.v1 as components
    j = lambda x: json.dumps(x).replace("<", "\\u003c")
    files = [[name + ".pdf", "application/pdf", base64.b64encode(pdf).decode()], [name + ".xlsx", XLSX_MIME, base64.b64encode(xls).decode()]]
    components.html(f"""<style>body{{margin:0;font-family:"Source Sans Pro",sans-serif}}
button{{width:100%;height:42px;border-radius:8px;border:1px solid #4D0F42;background:#fff;font-size:15px;cursor:pointer;color:#4D0F42}}</style>
<button id="b">📎 PDF + Excel download karke WhatsApp Web kholein</button>
<script>const F = {j(files)}, U = {j(url)};
document.getElementById("b").onclick = function () {{
  window.open(U, "_blank");
  F.forEach(function (f, n) {{ setTimeout(function () {{
    const s = atob(f[2]), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
    const l = document.createElement("a"); l.href = URL.createObjectURL(new Blob([a], {{type: f[1]}})); l.download = f[0];
    document.body.appendChild(l); l.click(); l.remove(); }}, n * 700); }});
}};</script>""", height=46)

def _led_mob_cb(party):
    ph = wa_phone(st.session_state.get("ld_mob"))
    if ph:
        try:
            party_mob_save(party, ph[2:] if ph.startswith("91") and len(ph) == 12 else ph)
        except Exception:
            pass   # yaad na rahe to bhi bhejna chalta rahe

def _led_pay_cb(party, kind):
    """Kharcha / Payment page isi party ke saath kholo."""
    ss = st.session_state
    ss["fin_edit"] = None; ss["fin_gen"] = ss.get("fin_gen", 0) + 1
    ss["fin_kind"] = kind; ss["page"] = "💸 Kharcha / Payment"
    ss[f"fx{ss['fin_gen']}_party"] = party

def ledger_page():
    ss = st.session_state
    st.subheader("📗 Party Ledger")
    got_ = _fin_load()
    if not got_:
        return
    book = fin_book(got_[0], got_[1])
    role = st.radio("Kiska ledger?", ["Consignor", "Consignee", "Bill wali party", "Sabhi"], horizontal=True, key="ld_role")
    names = {}
    if role in ("Consignor", "Consignee"):
        for v in book["lrs"].values():
            nm = _nm(v["r"].get(role.lower()))
            if nm:
                names.setdefault(_pkey(nm), book["names"].get(_pkey(nm), nm))
    elif role == "Bill wali party":
        names = {_pkey(v["party"]): v["party"] for v in book["lrs"].values() if v["bill"]}
    else:
        names = dict(book["names"])
    names = {k: n for k, n in names.items() if not n.startswith("(")}
    if not names:
        st.info("Abhi is tarah ki koi party kisi saved LR mein nahi hai."); return
    if ss.get("ld_party") not in [None] + list(names):
        ss["ld_party"] = None
    pk = st.selectbox("Party chunein", sorted(names, key=lambda x: names[x].lower()), index=None, key="ld_party", format_func=names.get, placeholder="Naam type karke dhoondhein")
    today = ist_today()
    mode = st.radio("Kis samay ka?", ["Daily", "Weekly", "Monthly", "Apni dates"], index=2, horizontal=True, key="ld_mode")
    if mode == "Daily":
        d1 = d2 = st.date_input("Date", value=today, format="DD-MM-YYYY", key="ld_day")
    elif mode == "Weekly":
        mon = today - dt.timedelta(days=today.weekday())
        d1 = st.selectbox("Hafta (Somvaar se Ravivaar)", [mon - dt.timedelta(weeks=i) for i in range(53)], key="ld_week",
                          format_func=lambda x: f"{x.strftime('%d-%m-%Y')} se {(x + dt.timedelta(days=6)).strftime('%d-%m-%Y')}")
        d2 = d1 + dt.timedelta(days=6)
    elif mode == "Monthly":
        ms = _months(dt.date(today.year - 2, today.month, 1), today)[::-1]
        d1 = st.selectbox("Mahina", ms, key="ld_month", format_func=lambda x: x.strftime("%B %Y"))
        d2 = (d1 + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    else:
        a, b = st.columns(2)
        d1 = a.date_input("Kab se", value=today.replace(day=1), format="DD-MM-YYYY", key="ld_from")
        d2 = b.date_input("Kab tak", value=today, format="DD-MM-YYYY", key="ld_to")
        if d2 < d1:
            st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return
    if not pk:
        return
    party = names[pk]
    every = st.checkbox("Jin LR ka bhada doosri party degi, wo bhi isi party ke khaate mein jodein", key="ld_every",
                        help="Bill bana ho to bhada bill wali party ka. Warna To Pay = Consignee, Paid aur TBB = Consignor.")
    L = ledger_make(party, d1, d2, every, book)
    m = st.columns(4)
    for col_, t, v in zip(m, ("Opening", "Debit", "Credit", "Closing"), (drcr(L["opening"]), inr(L["dr"]), inr(L["cr"]), drcr(L["closing"]))):
        col_.caption(t); col_.markdown(f"**₹ {v}**")
    if L["other"]:
        st.info(f"{L['other']} LR ka bhada doosri party degi - wo list mein hain par is khaate ki rakam mein nahi judi.")
    ledger_table(L)
    pdf, xls, name = ledger_pdf(L), ledger_xlsx(L), led_name(L)
    a, b, c = st.columns(3)
    a.download_button("📄 PDF", pdf, file_name=name + ".pdf", mime="application/pdf", type="primary", use_container_width=True)
    b.download_button("📥 Excel", xls, file_name=name + ".xlsx", mime=XLSX_MIME, use_container_width=True)
    with c:
        print_button(pdf, "🖨️ Print", "pledger")

    st.markdown("#### 📲 WhatsApp par bhejein")
    mob = party_rec(party).get("mob") or ""
    if ss.get("ld_mob_for") != pk or "ld_mob" not in ss:
        ss["ld_mob"], ss["ld_mob_for"] = mob, pk
    ph = wa_phone(st.text_input("Party ka WhatsApp number", key="ld_mob", placeholder="9876543210", on_change=_led_mob_cb, args=(party,),
                                help="Ek baar daalne par is party ke liye yaad rehta hai."))
    if not ph:
        st.warning("Sahi WhatsApp number daalein (10 ank).")
    else:
        msg = "\n".join([f"Namaste {party},", "", f"{cfg('COMPANY_NAME')} - aapka ledger", f"Period: {led_period(L)}", f"Opening: Rs {drcr(L['opening'])}",
                         f"Debit: Rs {inr(L['dr'])}", f"Credit: Rs {inr(L['cr'])}", f"*Closing Balance: Rs {drcr(L['closing'])}*"])
        link = ledger_link(L, every)
        url = lambda t: f"https://web.whatsapp.com/send?phone={ph}&text={quote(t)}"
        if link:
            full = msg + f"\n\nPDF aur Excel yahan se download karein:\n{link}"
            a, b = st.columns(2)
            a.link_button("💻 WhatsApp Web par bhejein", url(full), type="primary", use_container_width=True)
            b.link_button("📱 Mobile WhatsApp se bhejein", f"https://wa.me/{ph}?text={quote(full)}", use_container_width=True)
            st.caption(f"Party ki chat message ke saath khulegi, bas Send dabayein. Party link se PDF aur Excel dono download kar legi (link {LINK_DAYS} din chalega, sirf isi ledger ka).")
        wa_file_button(pdf, xls, name, url(msg))
        st.caption("File khud lagani ho to: ye button dono file download karke chat kholta hai. Phir WhatsApp mein 📎 > Document se file chunein, ya Downloads se kheench kar chat mein chhod dein.")

    st.markdown("#### 💰 Payment ki entry")
    a, b = st.columns(2)
    a.button("💸 Is party ka payment likhein", use_container_width=True, on_click=_led_pay_cb, args=(party, "pay"))
    b.button("📜 Purana bakaya likhein", use_container_width=True, on_click=_led_pay_cb, args=(party, "due"), help="Software shuru karne se pehle ka baaki")
    st.caption("LR ka Advance / Paid khaate mein apne aap aata hai, use dobara na likhein.")

# ---------- 💾 Backup / Restore (saara data ek file mein; password kabhi file mein nahi jaata) ----------
_BK_SKIP_KEYS = {PW_ROW, "APP_PASSWORD_HASH"}

def backup_make():
    """Saare LR, bill, party aur settings ek JSON dict mein."""
    out = {"app": "JhansiAhmedabadLR", "made": dt.datetime.now().isoformat(timespec="seconds"), "version": 1,
           "rows": [], "settings": {}, "parties": []}
    sb = _sb()
    if sb:
        _lr_cache().clear()
        for x in _sb_rows(sb):
            if x.get("lr_no") in _BK_SKIP_KEYS:
                continue
            out["rows"].append({"lr_no": x["lr_no"], "data": x.get("data") or "", "updated": x.get("updated") or ""})
    else:
        with db() as c:
            c.row_factory = sqlite3.Row
            for r in c.execute("select * from lr order by id"):
                r = dict(r)
                d = _from_row(r)
                out["rows"].append({"lr_no": d["lr_no"], "data": r.get("data") or json.dumps(lr_pack(d), ensure_ascii=False),
                                    "updated": r.get("updated") or r.get("created") or ""})
    with db() as c:   # Company Details aur baaki settings (laptop) waghera
        for k, v in c.execute("select k, v from settings"):
            if sb and k.startswith((FIN_PRE, FLEET_KEY, LTR_PRE)):
                continue   # online ho to hisab upar aa chuka; laptop ki purani copy se hati hui entry wapas na aaye
            if k not in _BK_SKIP_KEYS:
                out["settings"][k] = v
        out["parties"] = [r[0] for r in c.execute("select name from parties")]
    return out

def backup_excel(bk):
    """Padhne layak Excel: LR sheet + Bills sheet (sirf dekhne/rakhne ke liye; restore JSON se hota hai)."""
    import io
    lrs, bills = [], []
    for x in bk["rows"]:
        if str(x["lr_no"]).startswith("__"):
            continue
        try:
            d = json.loads(x["data"])
        except Exception:
            continue
        pk, pg, ds = items_summary(d.get("items") or [])
        lrs.append({"LR No": d.get("lr_no", ""), "Date": d.get("date", ""), "Consignor": d.get("consignor", ""),
                    "Consignee": d.get("consignee", ""), "From": d.get("frm", ""), "To": d.get("to", ""),
                    "Truck": d.get("truck", ""), "Packages": pk, "Packing": pg, "Description": ds,
                    "Weight": d.get("weight", ""), "Freight": d.get("freight", ""), "Labour": d.get("hamali", ""), "Advance": d.get("advance", ""),
                    "Pay Type": d.get("ftype", ""), "PO No": d.get("po_no", ""), "Bill No": (d.get("bill") or {}).get("inv_no", "")})
        b = d.get("bill")
        if b:
            bills.append({"Bill No": b.get("inv_no", ""), "Bill Date": b.get("inv_date", ""), "Party": b.get("buyer", ""),
                          "LR No": d.get("lr_no", ""), "Amount": b.get("amount", "") or d.get("freight", ""),
                          "GST": TAX_OPTS[tax_mode(b.get("tax"))], "Remarks": b.get("remarks", "")})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(lrs or [{"LR No": ""}]).to_excel(w, sheet_name="LR", index=False)
        pd.DataFrame(bills or [{"Bill No": ""}]).to_excel(w, sheet_name="Bills", index=False)
        kv = [(x["lr_no"], x["data"]) for x in bk["rows"]] + list((bk.get("settings") or {}).items())
        fins = _fin_parse(dict(kv).items())
        try:
            fleet = json.loads(dict(kv).get(FLEET_KEY) or "{}")
        except ValueError:
            fleet = {}
        full = [_from_row({"data": x["data"], "updated": x.get("updated")}) for x in bk["rows"] if not str(x["lr_no"]).startswith("__")]
        if fins or fleet:
            book = fin_book(full, fins); al = fin_slice(book)
            ds = [d_ for d_ in [t["date"] for t in al["trips"]] + [_edate(e) for e in fins] if d_]
            tables_to_wb(w.book, [tbl_exps(al["exps"]), tbl_pays(fins), tbl_parties(party_rows(book)), tbl_drivers(driver_rows(fins)), tbl_emi(emi_rows(fleet, fins)),
                                  {"title": "Meri Gaadiyan", "heads": [("Gaadi", 90, "t"), ("Driver", 120, "t")], "rows": [[f.get("name", k), f.get("driver", "")] for k, f in sorted(fleet.items())]},
                                  tbl_trucks(truck_wise(book, None, None, all_trucks(full, fins, fleet))), tbl_trips(al["trips"])]
                         + ([tbl_months(month_rows(book, min(ds), max(ds)))] if ds else []))
    return buf.getvalue(), len(lrs), len(bills)

def backup_restore(bk):
    """Backup file ka data wapas daalta hai. Jo LR software mein abhi hain aur file mein nahi, wo nahi mitte."""
    rows = [x for x in bk.get("rows", []) if x.get("lr_no") and x.get("lr_no") not in _BK_SKIP_KEYS]
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        for i in range(0, len(rows), 500):
            part = [{"lr_no": x["lr_no"], "data": x["data"], "updated": x.get("updated") or "2000-01-01T00:00:00Z"} for x in rows[i:i + 500]]
            r = requests.post(sb[0] + "/rest/v1/" + TABLE + "?on_conflict=lr_no", headers=h, timeout=60, json=part)
            _chk(r)
        _lr_cache().clear()
        loc = [(k, v) for k, v in (bk.get("settings") or {}).items() if k.startswith(FIN_PRE)]
        for i in range(0, len(loc), 500):
            _fin_put(loc[i:i + 500])
    else:
        now = dt.datetime.now().isoformat(timespec="seconds")
        with db() as c:
            for x in rows:
                if str(x["lr_no"]).startswith("__"):
                    c.execute("insert or replace into settings values(?,?)", (x["lr_no"], x["data"]))
                    continue
                try:
                    d = json.loads(x["data"])
                except Exception:
                    continue
                d["packages"], d["packing"], d["descr"] = items_summary(d.get("items") or [])
                cols = ["lr_no", "date", "consignor", "consignee", "frm", "to_", "truck", "packages", "packing", "descr",
                        "weight", "cweight", "ftype", "freight", "advance", "value", "invoice"]
                vals = [str(d.get("to" if c_ == "to_" else c_, "") or "") for c_ in cols] + [json.dumps(d.get("items") or [], ensure_ascii=False), x["data"], x.get("updated") or now]
                row = c.execute("select id from lr where lr_no=?", (d.get("lr_no", x["lr_no"]),)).fetchone()
                if row:
                    c.execute("update lr set " + ",".join(f"{k}=?" for k in cols + ["items", "data", "updated"]) + " where id=?", vals + [row[0]])
                else:
                    c.execute(f"insert into lr({','.join(cols)},items,data,updated,created) values({','.join('?' * (len(cols) + 4))})", vals + [now])
    # laptop aur online ke beech: Company Details, Parties aur Register dono taraf sahi jagah jaayein
    sett = {k: v for k, v in (bk.get("settings") or {}).items() if k not in _BK_SKIP_KEYS}
    if sb and not any(x["lr_no"] == "__COMPANY__" for x in rows):
        for k in [k for k in sett if k.startswith("__") and not k.startswith(FIN_PRE)]:
            kv_set(k, sett[k])
        comp = {k: v for k, v in sett.items() if not k.startswith("__") and k != "LR_COPY_MODE"}
        if comp:
            kv_set("__COMPANY__", json.dumps(comp, ensure_ascii=False))
    if not sb:
        try:
            sett.update(json.loads(next((x["data"] for x in rows if x["lr_no"] == "__COMPANY__"), "{}")))
        except ValueError:
            pass
    with db() as c:
        for k, v in (bk.get("settings") or {}).items():
            if k not in _BK_SKIP_KEYS:
                c.execute("insert or replace into settings values(?,?)", (k, v))
        for p in bk.get("parties") or []:
            c.execute("insert or ignore into parties values(?)", (p,))
    for f in ("lr_numbers", "party_names", "place_names", "truck_names", "company_kv"):
        try:
            globals()[f].clear()
        except Exception:
            pass
    return len([x for x in rows if not str(x["lr_no"]).startswith("__")])

def backup_page():
    st.subheader("💾 Data Backup / Restore")
    st.caption(f"Data abhi yahan hai: **{storage_mode()}**. Hafte mein kam se kam ek baar backup download karke mobile / computer / Google Drive mein rakh lein.")
    st.markdown("#### 1️⃣ Backup download karein")
    if st.button("📦 Backup taiyaar karein", type="primary", key="bk_make"):
        try:
            with st.spinner("Saara data ikattha ho raha hai..."):
                bk = backup_make()
                st.session_state["_bk"] = (json.dumps(bk, ensure_ascii=False).encode("utf-8"), backup_excel(bk), bk["made"])
        except Exception as e:
            st.error(f"Backup nahi ban paya: {e}")
    if st.session_state.get("_bk"):
        js, (xl, n_lr, n_bill), made = st.session_state["_bk"]
        stamp = made[:16].replace(":", "-").replace("T", "_")
        st.success(f"Backup taiyaar ({made[:16].replace('T', ' ')}): **{n_lr} LR**, **{n_bill} Bill**.")
        a, b_ = st.columns(2)
        a.download_button("⬇️ Poora Backup (.json) – restore ke liye", js, f"JARL_Backup_{stamp}.json", "application/json",
                          use_container_width=True, key="bk_dl_json")
        b_.download_button("⬇️ Excel (LR, Bills, Hisab) – dekhne ke liye", xl, f"JARL_Data_{stamp}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True, key="bk_dl_xl")
        st.caption("🔒 Password backup file mein nahi jaata. JSON file sambhal kar rakhein, isme aapka poora data hai.")
    st.divider()
    st.markdown("#### 2️⃣ Backup se data wapas laayein (Restore)")
    st.caption("Pehle liya hua **.json** backup chunein. File ke LR / Bill software mein wapas aa jayenge. Jo LR abhi software mein hain aur file mein nahi, wo nahi mitenge. Same LR number ho to file wala data lag jayega.")
    up = st.file_uploader("Backup file (.json)", type=["json"], key="bk_up")
    if up is not None:
        try:
            bk = json.loads(up.getvalue().decode("utf-8"))
            assert isinstance(bk, dict) and isinstance(bk.get("rows"), list)
        except Exception:
            st.error("Ye sahi backup file nahi hai. Isi software ka '📦 Backup' wala .json file chunein.")
            return
        n = len([x for x in bk["rows"] if not str(x.get("lr_no", "")).startswith("__")])
        nb = 0
        for x in bk["rows"]:
            try:
                nb += 1 if json.loads(x.get("data") or "{}").get("bill") else 0
            except Exception:
                pass
        st.info(f"File: {str(bk.get('made', ''))[:16].replace('T', ' ')} ka backup – **{n} LR**, **{nb} Bill**.")
        ok = st.checkbox("Haan, main is backup ka data software mein wapas daalna chahta hoon", key="bk_ok")
        if st.button("♻️ Restore karein", type="primary", disabled=not ok, key="bk_restore"):
            try:
                with st.spinner("Data wapas daala ja raha hai..."):
                    cnt = backup_restore(bk)
                st.success(f"✅ {cnt} LR wapas aa gaye. 'Saved LR' / 'Saved Bills' mein dekh lein.")
            except Exception as e:
                st.error(f"Restore nahi ho paya: {e}")

# ---------- Password (login ID nahi, sirf password) ----------
import secrets as _secrets

def _pw_hash(pw, salt=None):
    salt = salt or _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"

def _pw_ok(pw, stored):
    try:
        salt, h = stored.split("$", 1)
        return hmac.compare_digest(_pw_hash(pw, salt).split("$", 1)[1], h)
    except Exception:
        return False

def pw_get():
    """Saved password ka hash ('' = abhi password nahi bana). Online ho to Supabase, warna lr.db."""
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + "/rest/v1/" + TABLE + f"?select=data&lr_no=eq.{PW_ROW}", headers=sb[1], timeout=20)
        _chk(r)
        rows = r.json()
        return rows[0]["data"] if rows else ""
    with db() as c:
        r = c.execute("select v from settings where k='APP_PASSWORD_HASH'").fetchone()
    return r[0] if r and r[0] else ""

def pw_set(pw):
    hv = _pw_hash(pw)
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + "/rest/v1/" + TABLE + "?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": PW_ROW, "data": hv, "updated": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"})
        _chk(r)
        return
    with db() as c:
        c.execute("insert or replace into settings values('APP_PASSWORD_HASH', ?)", (hv,))

def pw_check(pw, stored):
    """Saved password, ya secrets ka MASTER_PASSWORD (password bhool jaane par)."""
    master = str(S.get("MASTER_PASSWORD", "")).strip()
    return bool(pw) and ((stored and _pw_ok(pw, stored)) or (master and hmac.compare_digest(pw, master)))

def _login_header(name, emoji="🚚", logo_file="logo.png"):
    """Login page par beech mein company ka logo aur naam (logo na ho to purana title)."""
    import base64, html as _h
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), logo_file)
    if os.path.exists(p):
        try:
            b64 = base64.b64encode(open(p, "rb").read()).decode()
            st.markdown(
                f'<div style="text-align:center;margin:6px 0 2px"><img src="data:image/png;base64,{b64}" '
                f'style="max-height:140px;max-width:85%;object-fit:contain"></div>'
                f'<h2 style="text-align:center;margin:4px 0 10px">{_h.escape(str(name))}</h2>', unsafe_allow_html=True)
            return
        except Exception:
            pass
    st.title(f"{emoji} {name}")


def login_gate():
    ss = st.session_state
    if ss.get("auth"):
        return
    try:
        stored = pw_get()
    except Exception as e:
        st.error(f"Password check nahi ho paya: {e}")
        st.stop()
    _login_header((cfg("COMPANY_NAME") or "Jhansi Ahmedabad Road Lines"), "🚚")
    if not stored:
        st.subheader("🔐 Naya password banayein")
        st.caption("Pehli baar: app ke liye password rakhein. Aage se app kholne par sirf yahi password daalna hoga.")
        with st.form("pw_new"):
            p1 = st.text_input("Naya password", type="password")
            p2 = st.text_input("Password dobara", type="password")
            if st.form_submit_button("✅ Password set karein", type="primary", use_container_width=True):
                if len(p1) < 4:
                    st.error("Password kam se kam 4 akshar ka rakhein.")
                elif p1 != p2:
                    st.error("Dono password ek jaise nahi hain.")
                else:
                    try:
                        pw_set(p1); ss["auth"] = True; st.rerun()
                    except Exception as e:
                        st.error(f"Password save nahi hua: {e}")
    else:
        st.subheader("🔐 Password daalein")
        with st.form("pw_login"):
            p = st.text_input("Password", type="password")
            if st.form_submit_button("🔓 Kholein", type="primary", use_container_width=True):
                if pw_check(p, stored):
                    ss["auth"] = True; st.rerun()
                else:
                    st.error("Password galat hai.")
    st.stop()

# ---------- QR viewer: QR scan karne par LR khulta hai ----------
if "lr" in st.query_params:
    try:
        _d = lr_from_token(str(st.query_params["lr"]))
        st.title("🚚 " + (cfg("COMPANY_NAME") or "LR"))
        st.subheader(f"LR No: {_d['lr_no']}")
        _pdf = make_pdf(_d)
        _png = pdf_to_png(_pdf)
        if _png:
            st.image(_png, use_container_width=True)
        else:
            st.info(f"{_d['frm']} se {_d['to']} | {_d['consignor']} -> {_d['consignee']} | Truck {_d['truck']}")
        st.download_button("📄 LR PDF download karein", _pdf, file_name=pdf_name(_d), mime="application/pdf",
                           use_container_width=True, type="primary")
    except Exception:
        st.error("Ye LR link sahi nahi hai ya badal diya gaya hai. Nayi QR scan karein.")
    st.stop()

if "lg" in st.query_params:   # party ko bheja gaya ledger link
    try:
        _L = ledger_from_link(str(st.query_params["lg"]), st.query_params.get("s", ""))
    except Exception:
        _L = None
    if _L:
        st.title("📗 " + cfg("COMPANY_NAME")); st.subheader(_L["party"])
        st.write(f"Period: {led_period(_L)}  |  **Closing Balance: Rs {drcr(_L['closing'])}**")
        ledger_table(_L)
        _c1, _c2 = st.columns(2)
        _c1.download_button("📄 PDF download karein", ledger_pdf(_L), file_name=led_name(_L) + ".pdf", mime="application/pdf", type="primary", use_container_width=True)
        _c2.download_button("📥 Excel download karein", ledger_xlsx(_L), file_name=led_name(_L) + ".xlsx", mime=XLSX_MIME, use_container_width=True)
    else:
        st.error("Ye ledger link sahi nahi hai ya purana ho gaya hai. Naya link mangwa lein.")
    st.stop()

# ---------- Bill QR viewer: QR scan karne par bill khulta hai ----------
if "bill" in st.query_params:
    try:
        _d, _b = bill_from_token(str(st.query_params["bill"]))
        st.title("🧾 " + (cfg("COMPANY_NAME") or "Invoice"))
        st.subheader(f"Invoice No: {_b['inv_no']}  |  LR: {_d['lr_no']}")
        _pdf = make_bill_pdf(_d, _b)
        _png = pdf_to_png(_pdf)
        if _png:
            st.image(_png, use_container_width=True)
        st.download_button("📄 Bill PDF download karein", _pdf, file_name=bill_pdf_name(_d, _b), mime="application/pdf",
                           use_container_width=True, type="primary")
    except Exception:
        st.error("Ye bill link sahi nahi hai ya badal diya gaya hai. Nayi QR scan karein.")
    st.stop()

# ---------- SOFTWARE_ACCESS (Secrets): "on" / "off" - poora software chalu ya band ----------
def access_on():
    """Secrets mein SOFTWARE_ACCESS na ho to chalu. off / false / no / 0 / band = band."""
    v = next((v for k, v in S.items() if str(k).strip().upper() == "SOFTWARE_ACCESS"), "on")
    return str(v).strip().lower() not in ("off", "false", "no", "0", "band", "stop", "disabled")

if not access_on():
    st.session_state["auth"] = False      # jo pehle se login hain wo bhi bahar
    _login_header(cfg("COMPANY_NAME") or "Jhansi Ahmedabad Road Lines")
    st.error("🔒 Software ka access abhi band hai.")
    st.info(str(S.get("ACCESS_MESSAGE") or "Dobara chalu karwane ke liye SSG Softech Solution se sampark karein: 9993199719"))
    st.caption("Aapka saara data surakshit hai.")
    st.stop()

login_gate()

# ---------- UI ----------
init()   # yahan, taaki saare helper functions pehle ban chuke hon (warna agla LR number galat aata tha)
st.title("🎤 बोलकर या फॉर्म भरकर LR बनाएं")
with st.expander("📲 Mobile par icon banayein – baar baar WhatsApp mein link na dhoondhein"):
    st.markdown(
        "Ek baar ye kar lein, phir mobile ki screen par software ka **icon** ban jayega. Us par tap karte hi software seedha khulega.\n\n"
        "**Android (Chrome):**\n"
        "1. Ye software **Chrome** mein kholein (WhatsApp ke andar khula ho to upar ⋮ dabakar **Open in Chrome** chunein).\n"
        "2. Chrome mein upar daayein **⋮ (teen dot)** dabayein.\n"
        "3. **Add to Home screen** (ya *Home screen par jodein*) dabayein, naam rakhein, phir **Add**.\n\n"
        "**iPhone (Safari):**\n"
        "1. Ye software **Safari** mein kholein.\n"
        "2. Neeche **Share ⬆️** button dabayein.\n"
        "3. **Add to Home Screen** chunkar **Add** dabayein.\n\n"
        "💡 Computer par: Chrome mein upar address bar ke paas ⭐ dabakar bookmark kar lein, ya ⋮ → *Cast, save and share* → **Install page as app**."
    )
st.caption(comp_full())
# ===================== TURANT DELETE + "WAPAS LAAYEIN" + HAR LINE MEIN EDIT / DELETE =====================
# Ek click = delete (kuch poochha nahi jaata). Usi page par "Wapas laayein" se entry jaisi thi waisi hi laut aati hai.
HAS_BTN = hasattr(st.column_config, "ButtonColumn")   # list ke andar button (naya Streamlit)
CLICK = "👉 Har line ke aakhir mein ✏️ Edit aur 🗑️ Delete hai (mobile par list ko side mein khiskayein)." if HAS_BTN else "👆 Line par click karein, neeche Edit aur Delete aayega."
_FULL = {"width": "stretch"} if tuple(int(x) for x in re.findall(r"\d+", st.__version__)[:2]) >= (1, 52) else {"use_container_width": True}

def _can_del():
    return True

def _row_url(sb):
    return sb[0] + "/rest/v1/" + TABLE

def _row_get(key):
    """Database ki ek poori line jaisi hai waisi (na ho to None)."""
    sb = _sb(); key = str(key)
    if sb:
        import requests
        r = requests.get(_row_url(sb), headers=sb[1], params={"select": "lr_no,data,updated", "lr_no": "eq." + key}, timeout=20)
        _chk(r); j = r.json()
        return j[0] if j else None
    with db() as c:
        if key.startswith("__"):
            r = c.execute("select v from settings where k=?", (key,)).fetchone()
            return {"data": r[0]} if r else None
        c.row_factory = sqlite3.Row
        r = c.execute("select * from lr where lr_no=?", (key,)).fetchone()
        return dict(r) if r else None

def _row_put(key, row):
    sb = _sb(); key = str(key)
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        _chk(requests.post(_row_url(sb), headers=h, params={"on_conflict": "lr_no"}, json={"lr_no": key, "data": row["data"], "updated": row["updated"]}, timeout=20))
        return
    with db() as c:
        if key.startswith("__"):
            c.execute("insert or replace into settings(k, v) values(?,?)", (key, row["data"]))
        else:
            ks = list(row)
            c.execute(f"insert or replace into lr({','.join(ks)}) values({','.join('?' * len(ks))})", [row[k] for k in ks])

def _row_del(key):
    sb = _sb(); key = str(key)
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "return=representation"
        r = requests.delete(_row_url(sb), headers=h, params={"lr_no": "eq." + key}, timeout=20)
        _chk(r)
        if not r.json():
            raise RuntimeError("Supabase ne entry nahi hatayi")
        return
    with db() as c:
        c.execute("delete from settings where k=?" if key.startswith("__") else "delete from lr where lr_no=?", (key,))

def _row_edit(ops, key, fn):
    """Line ka data badlo; purani line 'Wapas laayein' ke liye yaad rakho."""
    r = _row_get(key)
    if not r or not r.get("data"):
        raise RuntimeError(f"{key} nahi mila")
    ops.append((key, r)); d = json.loads(r["data"]); fn(d)
    n = dict(r, data=json.dumps(d, ensure_ascii=False))
    if not str(key).startswith("__"):
        n["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if _sb() else dt.datetime.now().isoformat(timespec="seconds")
    _row_put(key, n)

def _row_drop(ops, key):
    r = _row_get(key)
    if not r:
        raise RuntimeError("ye entry ab list mein nahi hai")
    ops.append((key, r)); _row_del(key)

def _undo_ops(ops):
    for o in reversed(ops):
        if callable(o):
            o()
        else:
            _row_put(*o)

def _fresh():
    """Delete / wapas ke baad har list taaza ho."""
    st.cache_data.clear()
    pass

def _all_lr():
    return lr_all(True)

def _bill_auto(ds):
    """Bill ke wo khaane jo LR se apne aap bharte hain."""
    if not ds:
        return {}
    uniq = lambda vs: ", ".join(dict.fromkeys(str(v) for v in vs if v)); nos = ", ".join(str(x["lr_no"]) for x in ds)
    return {"dn": nos, "disp_doc": nos, "dn_date": str(ds[0].get("date", "")), "vehicle": uniq(x.get("truck", "") for x in ds), "dest": uniq(x.get("to", "") for x in ds)}

def _bill_unlink(inv, lrs, ops):
    for e in fin_all():
        if inv and e.get("kind") == "pay" and e.get("bill") and _norm_no(e["bill"]) == _norm_no(inv):
            _row_edit(ops, FIN_PRE + e["id"], lambda d: d.update(bill=""))

def _bill_del(rows, main, ops):
    """Bill hatao. LR rehte hain."""
    n = _norm_no(main["lr_no"]); inv = str((main.get("bill") or {}).get("inv_no", ""))
    for x in rows:
        if _norm_no((x.get("billed_in") or {}).get("lr")) == n:
            _row_edit(ops, x["lr_no"], lambda d: d.pop("billed_in", None))
    _row_edit(ops, main["lr_no"], lambda d: d.pop("bill", None))
    _bill_unlink(inv, [], ops)
    return inv

def _trim(x):
    return f"{x:.2f}".rstrip("0").rstrip(".") if x else ""

def _bill_drop(rows, main, n, ops):
    """Kai LR wale bill se ek LR nikaalo; bill baaki LR ka bana rehta hai. Bill hi hat gaya to uska number lautata hai."""
    b = json.loads(json.dumps(main["bill"])); by = {_norm_no(x["lr_no"]): x for x in rows}; m = _norm_no(main["lr_no"])
    own = "rows" if b.get("rows") else "lines"
    ls = b["rows"] if own == "rows" else bill_lines(main, b)
    keep = [x for x in ls if _norm_no(x.get("lr_no")) != n]
    left = [by[k] for k in dict.fromkeys(_norm_no(x.get("lr_no")) for x in keep) if k in by and (k == m or not by[k].get("bill"))]
    if not keep or not left:
        return _bill_del(rows, main, ops)
    head = main if m != n else left[0]
    if own == "rows":
        b["rows"] = keep
    else:
        was = _bill_auto([by[_norm_no(x.get("lr_no"))] for x in ls if _norm_no(x.get("lr_no")) in by]); now = _bill_auto(left)
        for k, v in now.items():      # haath se badla hua mat chhedo
            if k in b and str(b.get(k) or "").strip().upper() == str(was.get(k) or "").strip().upper():
                b[k] = v
        b["lines"] = keep; b["lrs"] = [str(x.get("lr_no")) for x in keep]
        for k in ("rate", "runit", "descr", "hamali", "extra", "fr", "oth", "pickup"):
            if k in b:
                b[k] = keep[0].get(k, "")
        if "qty" in b:
            b["qty"] = keep[0].get("qty", "") if len(keep) == 1 else qty_total(keep)
        b["amount"] = _trim(round(sum(num(x.get("amount")) + sum(num(x.get(k)) for k in ()) for x in keep), 2))
    h = _norm_no(head["lr_no"])
    for x in [main] if h == m else left if own == "lines" else [head]:
        def fn(d, me=_norm_no(x["lr_no"]) == h):
            if me:
                d["bill"] = b; d.pop("billed_in", None)
            else:
                d.pop("bill", None); d["billed_in"] = {"inv_no": b.get("inv_no", ""), "lr": head["lr_no"]}
        _row_edit(ops, x["lr_no"], fn)
    return ""

def _lr_unlink(n, ops):
    """LR se judi payment / kharcha / challan ka link hatao. Paisa hisab mein rehta hai."""
    def cut(e):
        e["lrs"] = [x for x in e.get("lrs") or [] if _norm_no(x) != n]
        if not e["lrs"]:
            e["bill"] = ""
    for e in fin_all():
        if n in [_norm_no(x) for x in e.get("lrs") or []]:
            _row_edit(ops, FIN_PRE + e["id"], cut)
        elif e.get("trip_lr") and _norm_no(e["trip_lr"]) == n:
            _row_edit(ops, FIN_PRE + e["id"], lambda d: d.update(trip_lr=""))

def _bill_of(rows, n):
    """LR n jis bill mein hai, us bill wali LR (ya None)."""
    d = next((x for x in rows if _norm_no(x["lr_no"]) == n), None) or {}
    if (d.get("bill") or {}).get("inv_no"):
        return d
    k = _norm_no((d.get("billed_in") or {}).get("lr"))
    return next((x for x in rows if x.get("bill") and ((k and _norm_no(x["lr_no"]) == k) or
                 any(_norm_no(y.get("lr_no")) == n for y in x["bill"].get("rows") or [] if isinstance(y, dict)))), None)

def _lr_del(no, ops):
    """Ek LR hatao; bill mein ho to bill se bhi nikal jaata hai (akela LR ho to bill bhi)."""
    n = _norm_no(no); d = next((x for x in lr_all() if _norm_no(x["lr_no"]) == n), None)
    if not d:
        raise RuntimeError("ye LR ab list mein nahi hai")
    rows = _all_lr(); more = ""
    me = _row_get(d["lr_no"])
    if not me:
        raise RuntimeError("ye LR ab list mein nahi hai")
    ops.append((d["lr_no"], me))
    main = _bill_of(rows, n)
    if main:
        inv = str(main["bill"].get("inv_no", ""))
        more = f" Uska Bill {inv} bhi delete ho gaya." if _bill_drop(rows, main, n, ops) else f" Bill {inv} ab baaki LR ka hai."
    more += _lr_unlink(n, ops) or ""
    _row_del(d["lr_no"])
    return more

def _party_del(k, ops):
    p = json.loads(kv_get(PARTY_KEY) or "{}")
    if k not in p:
        raise RuntimeError("ye party ab list mein nahi hai")
    rec = p.pop(k); kv_set(PARTY_KEY, json.dumps(p, ensure_ascii=False))
    def back():
        q = json.loads(kv_get(PARTY_KEY) or "{}"); q.setdefault(k, rec); kv_set(PARTY_KEY, json.dumps(q, ensure_ascii=False))
    ops.append(back)
    return f"Party {rec.get('name', k)} delete ho gayi."

def _reg_del(v, ops):
    idx, no = v; rows = json.loads(kv_get(REG_KEY) or "[]")
    if not (0 <= idx < len(rows) and _norm_no(rows[idx].get("lr_no")) == _norm_no(no)):
        idx = next((i for i, r in enumerate(rows) if _norm_no(r.get("lr_no")) == _norm_no(no)), -1)
    if idx < 0:
        raise RuntimeError("ye entry ab register mein nahi hai")
    rec = rows.pop(idx); reg_manual_save(rows); st.session_state["rg_edit"] = None
    def back():
        rs = json.loads(kv_get(REG_KEY) or "[]"); rs.insert(min(idx, len(rs)), rec); reg_manual_save(rs)
    ops.append(back)
    return f"LR {rec.get('lr_no')} register se delete ho gayi."

def _undo_cb():
    ss = st.session_state; u = ss.pop("undo", None)
    if not u:
        return
    try:
        if u["lr"] and _row_get(u["lr"]):
            raise RuntimeError(f"LR {u['lr']} number se nayi LR ban chuki hai")
        _undo_ops(u["ops"]); ss["delmsg"] = ("success", "Wapas aa gaya.")
    except Exception as e:
        ss["undo"] = u; ss["delmsg"] = ("error", f"Wapas nahi aaya: {e}.")
    _fresh(); ss["_tbl_gen"] = ss.get("_tbl_gen", 0) + 1

def _delete_cb(kind, no):
    ss = st.session_state; ops = []; lr = ""
    try:
        if not _can_del():
            raise PermissionError("delete sirf Super Admin kar sakta hai")
        if kind == "bill":
            rows = _all_lr(); main = next((x for x in lr_all(True) if _norm_no(x["lr_no"]) == _norm_no(no) and x.get("bill")), None)
            if not main:
                raise RuntimeError("ye bill ab list mein nahi hai")
            msg = f"Bill {_bill_del(rows, main, ops)} delete ho gaya. Uske LR saved hain."
        elif kind == "party":
            msg = _party_del(no, ops)
            if ss.get("pt_pick") == no:
                ss["pt_pick"] = "__new__"; _pt_load_cb()
        elif kind == "reg":
            msg = _reg_del(no, ops)
        elif kind == "kv":
            key, msg = no; _row_drop(ops, key)
            if ss.get("fin_edit") and key.endswith(str(ss["fin_edit"])):
                ss["fin_edit"] = None; ss["fin_gen"] = ss.get("fin_gen", 0) + 1
        elif kind == "fleet":
            f = json.loads(kv_get(FLEET_KEY) or "{}"); rec = f.pop(no, None)
            if not rec:
                raise RuntimeError("ye gaadi ab list mein nahi hai")
            def back():
                g = json.loads(kv_get(FLEET_KEY) or "{}"); g.setdefault(no, rec); kv_set(FLEET_KEY, json.dumps(g, ensure_ascii=False))
            kv_set(FLEET_KEY, json.dumps(f, ensure_ascii=False)); ops.append(back); ss.pop("fl_pick", None); msg = f"{rec.get('name', no)} list se delete ho gayi. LR aur kharche bane hue hain."
        else:
            lr = str(no); msg = f"LR {no} delete ho gaya." + _lr_del(no, ops)
            if _norm_no(ss.get("edit_lr")) == _norm_no(no):
                reset_form()          # form mein khula tha - galti se dobara save na ho
    except Exception as e:
        try:   # beech mein ruka to jo badla tha use wapas karo
            _undo_ops(ops)
        except Exception:
            pass
        _fresh(); ss["delmsg"] = ("error", f"Delete nahi hua: {e}."); return
    _fresh()
    ss["undo"] = {"ops": ops, "msg": msg, "page": ss.get("page"), "lr": lr}
    ss["bill_lr"] = ss["b_for"] = None
    for k in ("b_pick", "lr_pick", "sb_pick", "b_open_no"):
        ss.pop(k, None)
    ss["lr_jump"] = ss["sb_jump"] = ""
    ss["_tbl_gen"] = ss.get("_tbl_gen", 0) + 1   # list ka purana selection hatao

def _del_msg():
    ss = st.session_state
    if "delmsg" in ss:
        k_, t_ = ss.pop("delmsg"); getattr(st, k_)(t_)
    u = ss.get("undo")
    if u and u["page"] != ss.get("page"):
        ss.pop("undo"); u = None
    if u:
        c1, c2 = st.columns([3, 1])
        c1.success("🗑️ " + u["msg"]); c2.button("↩️ Wapas laayein", key="undo_btn", on_click=_undo_cb, **_FULL)

def delete_ui(kind, no, label, note="", k=""):
    """Ek click = turant delete."""
    if _can_del():
        st.button(f"🗑️ {label} Delete karein", key=f"del_{kind}_{no}{k}", help=note or None, on_click=_delete_cb, args=(kind, no), **_FULL)

def _tbl_sig(df):
    """List badalte hi purana click hat jaaye - warna wahi line number doosri entry par lag jaata."""
    return f"{hashlib.md5(df.to_csv(index=False).encode('utf-8')).hexdigest()[:12]}_{st.session_state.get('_tbl_gen', 0)}"

def _click_wins(sel, jump, last):
    """List mein nayi line par click hua to upar likha purana number hata do."""
    ss = st.session_state
    if sel and sel != ss.get(last):
        ss[jump] = ""
    ss[last] = list(sel or [])

def _row_cb(ck, acts, which):
    c = st.session_state.get(ck)
    x = acts[c["row"]].get(which) if c and c["row"] < len(acts) else None
    if x and which == "d":
        _delete_cb(*x)
    elif x:
        x[0](*x[1])

def act_cols(df, acts, key):
    """Har line ke aakhir mein Edit aur Delete button. acts[i] = {"e": (function, args), "d": (kind, no)}, na ho to None."""
    sig = f"{key}_{_tbl_sig(df)}"
    if not HAS_BTN:
        return df, {}, sig
    df = df.copy(); cc = {}
    for w, h, lab in (("e", "Edit", "✏️ Edit"), ("d", "Delete", "🗑️ Delete")):
        if w == "d" and not _can_del() or not any(x and x.get(w) for x in acts):
            continue
        df[h] = [lab if x and x.get(w) else None for x in acts]
        cc[h] = st.column_config.ButtonColumn(h, width=92, type="secondary", key=f"{w}_{sig}", on_click=_row_cb, args=(f"{w}_{sig}", [x or {} for x in acts], w))
    return df, cc, sig

def pick_table(df, acts, key):
    acts = list(acts); d, cc, sig = act_cols(df, acts, key)
    if HAS_BTN:
        st.dataframe(d, hide_index=True, column_config=cc, key=sig, **_FULL)
        return
    try:      # purana Streamlit: chuni hui line ke button neeche
        ev = st.dataframe(d, hide_index=True, on_select="rerun", selection_mode="single-row", key=sig, **_FULL)
        s = list(ev.selection.rows) if ev is not None else []
    except TypeError:
        st.dataframe(d, hide_index=True, **_FULL); s = []
    x = acts[s[0]] if s and s[0] < len(acts) else None
    if x:
        c1, c2 = st.columns(2)
        if x.get("e"):
            c1.button("✏️ Edit", key="re_" + key, on_click=x["e"][0], args=x["e"][1], **_FULL)
        if x.get("d") and _can_del():
            c2.button("🗑️ Delete", key="rd_" + key, on_click=_delete_cb, args=x["d"], **_FULL)

def sel_table(df, acts, key):
    """Edit / Delete wali list jisme line par click karke bhi chun sakte hain. Chuni hui rows lautata hai."""
    st.caption(CLICK)
    try:
        d, cc, sig = act_cols(df, list(acts), key)
        ev = st.dataframe(d, hide_index=True, on_select="rerun", selection_mode="single-row", key=sig, column_config=cc, **_FULL)
        return list(ev.selection.rows) if ev is not None else []
    except TypeError:   # bahut purana Streamlit
        st.dataframe(df, hide_index=True, **_FULL)
        return []

def A_lr(r):
    return {"e": (edit_lr_cb, (r,)), "d": ("lr", str(r["lr_no"]))} if r else None

def A_bill(r):
    return {"e": (open_bill_cb, (r["lr_no"],)), "d": ("bill", str(r["lr_no"]))}

def _pt_edit_cb(k):
    ss = st.session_state; ss["pt_pick"] = k; _pt_load_cb()
    ss["delmsg"] = ("info", f"✏️ {ss.get('pt_name') or 'Party'}: neeche form mein khul gayi hai. Badalkar Save karein.")

def A_party(k):
    return {"e": (_pt_edit_cb, (k,)), "d": ("party", k)}

def _reg_edit_cb(r):
    ss = st.session_state; ss["rg_edit"] = r["idx"]
    try:
        ss["rg_date"] = dt.date.fromisoformat(r["date"])
    except ValueError:
        pass
    for k, f in (("rg_lr", "lr_no"), ("rg_cnor", "consignor"), ("rg_cnee", "consignee"), ("rg_frm", "frm"), ("rg_place_to", "to"), ("rg_truck", "truck")):
        ss[k] = str(r.get(f, "") or "")
    ss["delmsg"] = ("info", f"✏️ LR {r.get('lr_no')}: form mein khul gayi hai. Badalkar 'Badlav save karein' dabayein.")

def _reg_put(rows, new):
    """Edit chal raha ho to wahi entry badlo, warna nayi jodo."""
    ed = st.session_state.get("rg_edit")
    if ed is not None and 0 <= ed < len(rows):
        rows[ed] = {**rows[ed], **{k: v for k, v in new.items() if k not in ("branch", "br")}}
    else:
        rows.append(new)

def A_regs(rows):
    by = {_norm_no(x["lr_no"]): x for x in lr_all()}
    return [{"e": (_reg_edit_cb, (dict(r),)), "d": ("reg", (r["idx"], str(r["lr_no"])))} if r.get("src") == "Form" else A_lr(by.get(_norm_no(r["lr_no"]))) for r in rows]

def _fin_edit_cb(i):
    ss = st.session_state
    ss["fin_edit"] = i; ss["fin_gen"] = ss.get("fin_gen", 0) + 1; ss["page"] = "💸 Kharcha / Payment"

def A_fin(e):
    """Kharcha / payment ki ek entry. Challan se apne aap aaya kharcha yahan se nahi badalta."""
    return None if not e or e.get("auto") else {"e": (_fin_edit_cb, (e["id"],)), "d": ("kv", (FIN_PRE + str(e["id"]), "Entry delete ho gayi."))}

def _fl_edit_cb(k):
    ss = st.session_state; ss["fl_pick"] = k
    ss["delmsg"] = ("info", f"✏️ {k}: neeche form mein khul gayi hai. Badalkar Save karein.")

# ===================== REPORTS: PDF + EXCEL =====================
# Har report wahi data dikhati hai jo software mein pehle se hai. table = {"title", "heads": [(naam, chaudai, kism)], "rows", "total"}
# kism: t = likha hua, d = date, c = beech mein, n = ginti, r = rakam. total = True ho to n / r ka jod neeche.
_XL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

def _rk_txt(v, k):
    if v is None or v == "":
        return ""
    if isinstance(v, dt.date):
        return v.strftime("%d-%m-%Y")
    if k == "r" and isinstance(v, (int, float)):
        return inr(v)
    if k == "n" and isinstance(v, (int, float)):
        return f"{v:,.3f}".rstrip("0").rstrip(".") if v % 1 else f"{int(v)}"
    return re.sub(r"\s*\n\s*", ", ", str(v)).replace("→", "-").replace("₹", "Rs ").replace("–", "-").replace("\u200b", "").strip()

def _rk_total(t):
    out = []
    for i, (_h, _w, k) in enumerate(t["heads"]):
        vs = [r[i] for r in t["rows"] if isinstance(r[i], (int, float))]
        out.append(round(sum(vs), 2) if k in "nr" and vs and _h not in t.get("nosum", ()) else "")
    if out and out[0] == "":
        out[0] = "TOTAL"
    return out

def _rk_head():
    g = lambda k: str(cfg(k) or "").strip()
    return g("COMPANY_NAME"), re.sub(r"\s*\n\s*", ", ", g("COMPANY_ADDRESS")), " | ".join(x for x in (f"GSTIN: {g('GSTIN')}" if g("GSTIN") else "", f"Mob: {g('MOBILES')}" if g("MOBILES") else "") if x)

def _rk_uni(items):
    """Hindi / Gujarati likhawat: har alag shabd-samuh ek chhote page par, font ek hi baar. items = [(html, chaudai, unchai)]"""
    try:
        import pymupdf as mu
    except ImportError:
        import fitz as mu
    buf = io.BytesIO(); wr = mu.DocumentWriter(buf)
    for h, w, ht in items:
        rc = mu.Rect(0, 0, w, ht + 2); dev = wr.begin_page(rc); t = mu.Story(h, user_css="body{margin:0;padding:0}", em=8); t.place(mu.Rect(0, 2, w, ht + 2)); t.draw(dev); wr.end_page()
    wr.close(); d = mu.open("pdf", buf.getvalue())
    return mu, d

@st.cache_data(ttl=900, max_entries=30, show_spinner=False)
def _rk_pdf(head, title, sub, tables, metrics):
    from html import escape
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    wide = max(sum(h[1] for h in t["heads"]) for t in tables) > 560
    W, H = (842, 595) if wide else (595, 842)
    M, SZ, LH = 24, 7.8, 10.2
    buf = io.BytesIO(); C = canvas.Canvas(buf, pagesize=(W, H)); C.setTitle(title); S_ = {"y": 0.0, "n": 0}; late, wm, lm = [], {}, {}
    DARK, SOFT, ZEB, LINE = (.17, .24, .36), (.88, .91, .95), (.97, .975, .985), (.72, .75, .8)
    def lat(s):
        if s not in lm:
            lm[s] = all(ord(ch) < 256 for ch in s)
        return lm[s]
    def tw(s, sz, b):
        k = (s, sz, b)
        if k not in wm:
            wm[k] = stringWidth(s, "Helvetica-Bold" if b else "Helvetica", sz) if lat(s) else len(s) * sz * .56
        return wm[k]
    def wrap(s, w, sz, b):
        if not s or tw(s, sz, b) <= w:
            return [s]
        out, cur = [], ""
        for word in s.split(" "):
            if tw((cur + " " + word).strip(), sz, b) <= w:
                cur = (cur + " " + word).strip(); continue
            if cur:
                out.append(cur)
            while tw(word, sz, b) > w and len(word) > 1:      # lamba shabd tod do
                k = len(word) - 1
                while k > 1 and tw(word[:k], sz, b) > w:
                    k -= 1
                out.append(word[:k]); word = word[k:]
            cur = word
        return out + ([cur] if cur else [])
    def put(x, y, w, lines, sz, b=False, al="l", col=(0, 0, 0)):
        """y = pehli line ka upar"""
        if all(map(lat, lines)):
            C.setFillColorRGB(*col); C.setFont("Helvetica-Bold" if b else "Helvetica", sz)
            for i, s in enumerate(lines):
                k = tw(s, sz, b); C.drawString(x if al == "l" else x + (w - k) / 2 if al == "c" else x + w - k, H - (y + sz + i * sz * 1.3), s)
        else:
            late.append((S_["n"] - 1, x, y - 1, (f'<p style="margin:0;font-family:sans-serif;font-size:{sz}px;line-height:1.15;{"font-weight:bold;" if b else ""}text-align:{dict(l="left", c="center", r="right")[al]};color:rgb({",".join(str(int(v * 255)) for v in col)})">{escape(" ".join(lines))}</p>', round(w, 1), round(len(lines) * sz * 1.35 + 6, 1))))
    def box(x, y, w, h, fill=None, line=LINE):
        C.setStrokeColorRGB(*line); C.setLineWidth(.5)
        if fill:
            C.setFillColorRGB(*fill)
        C.rect(x, H - y - h, w, h, stroke=1, fill=1 if fill else 0)
    def close():
        if S_["n"]:
            put(M, H - 20, W - 2 * M, [f"Page {S_['n']}"], 7, al="r", col=(.4, .4, .4)); put(M, H - 20, W - 2 * M, [title], 7, col=(.4, .4, .4)); C.showPage()
    def page():
        close(); S_["n"] += 1; S_["y"] = 22
    page()
    put(M, S_["y"], W - 2 * M, [head[0].upper()], 17, True, "c", DARK); S_["y"] += 24
    for s in head[1:]:
        if s:
            ls = wrap(s, W - 2 * M, 8, False); put(M, S_["y"], W - 2 * M, ls, 8, al="c"); S_["y"] += 11 * len(ls)
    S_["y"] += 5; box(M, S_["y"], W - 2 * M, 21, DARK, DARK)
    put(M + 7, S_["y"] + 4, (W - 2 * M) * .6, [title.upper()], 11, True, col=(1, 1, 1)); put(M + (W - 2 * M) * .5, S_["y"] + 5, (W - 2 * M) * .5 - 7, wrap(sub, (W - 2 * M) * .5 - 7, 9, True)[:1], 9, True, "r", (1, 1, 1)); S_["y"] += 27
    if metrics:
        w = (W - 2 * M) / len(metrics)
        for i, (a, v) in enumerate(metrics):
            box(M + i * w, S_["y"], w, 31, SOFT); put(M + i * w, S_["y"] + 4, w, [str(a)], 7.5, al="c"); put(M + i * w, S_["y"] + 14, w, [v if isinstance(v, str) else "Rs " + inr(v)], 11, True, "c", (.72, .1, .1) if not isinstance(v, str) and v < 0 else (0, 0, 0))
        S_["y"] += 38
    for t in tables:
        hs = t["heads"]; k = (W - 2 * M) / sum(h[1] for h in hs); ws = [h[1] * k for h in hs]; sz = SZ if k >= .8 else max(5.8, SZ * k / .8); lh = sz * 1.31      # bahut column = chhote akshar
        need = [tw("00-00-0000", sz, False) + 6.5 if h[2] == "d" else 0 for h in hs]; short = sum(max(0, n - w) for n, w in zip(need, ws)); free = sum(w for n, w, h in zip(need, ws, hs) if h[2] == "t") or 1      # date ek hi line mein
        ws = [max(n, w) if n else w - short * w / free if h[2] == "t" else w for n, w, h in zip(need, ws, hs)]; al = [dict(r="r", n="r", d="c", c="c").get(h[2], "l") for h in hs]
        def header():
            ls = [wrap(h[0], w - 5, sz, True) for h, w in zip(hs, ws)]; hh = max(map(len, ls)) * lh + 6; x = M
            for l_, w in zip(ls, ws):
                box(x, S_["y"], w, hh, DARK); put(x + 2.5, S_["y"] + 2.5, w - 5, l_, sz, True, "c", (1, 1, 1)); x += w
            S_["y"] += hh
        if S_["y"] > H - 95:
            page()
        if t.get("title"):
            put(M, S_["y"], W - 2 * M, [t["title"]], 10, True, col=DARK); S_["y"] += 16
        header()
        body = [(r, False) for r in t["rows"]] + ([(_rk_total(t), True)] if t.get("total") and t["rows"] else [])
        if not t["rows"]:
            put(M, S_["y"] + 5, W - 2 * M, ["Is samay mein koi entry nahi."], 8.5); S_["y"] += 20
        for n, (r, tot) in enumerate(body):
            ls = [wrap(_rk_txt(v, h[2]), w - 5, sz, tot) for v, h, w in zip(r, hs, ws)]; hh = max(max(map(len, ls)), 1) * lh + 4.5
            if S_["y"] + hh > H - 30:
                page(); header()
            x = M
            for i, (l_, w) in enumerate(zip(ls, ws)):
                box(x, S_["y"], w, hh, SOFT if tot else ZEB if n % 2 else None)
                put(x + 2.5, S_["y"] + 1.5, w - 5, l_, sz, tot, al[i], (.72, .1, .1) if hs[i][2] == "r" and isinstance(r[i], (int, float)) and r[i] < 0 else (0, 0, 0)); x += w
            S_["y"] += hh
        S_["y"] += 13
    close(); C.save()
    if not late:
        return buf.getvalue()
    uq = list(dict.fromkeys(x[3] for x in late)); mu, src = _rk_uni(uq); ix = {u: i for i, u in enumerate(uq)}; doc = mu.open("pdf", buf.getvalue())
    for pn, x, y, it in late:
        if ix[it] < src.page_count:
            doc[pn].show_pdf_page(mu.Rect(x, y, x + it[1], y + it[2] + 2), src, ix[it])
    try:
        doc.subset_fonts()
    except Exception:
        pass
    return doc.tobytes(garbage=3, deflate=True)

@st.cache_data(ttl=900, max_entries=30, show_spinner=False)
def _rk_xlsx(head, title, sub, tables, metrics):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as GL
    s_ = Side(style="thin", color="B5BBC6"); bx = Border(left=s_, right=s_, top=s_, bottom=s_); F = lambda **k: Font(name="Arial", **k)
    wb = Workbook(); wb.remove(wb.active); used = set()
    def text(c, v):
        c.value = v
        if isinstance(v, str):
            c.data_type = "s"      # naam formula na ban jaaye
    for t in tables:
        nm = re.sub(r"[\[\]:*?/\\']", " ", t.get("sheet") or t.get("title") or title)[:28].strip() or "Report"; b, i = nm, 2
        while nm.lower() in used:
            nm = f"{b[:25]} {i}"; i += 1
        used.add(nm.lower()); ws = wb.create_sheet(nm); hs = t["heads"]; nc = max(len(hs), 2)
        top = [(head[0].upper(), 15, True), (head[1], 9, False), (head[2], 9, False), (f"{title.upper()}   ({sub})" if sub else title.upper(), 11.5, True)] + ([(t["title"], 10.5, True)] if t.get("title") and t["title"].upper() != title.upper() else [])
        for r, (v, sz, bold) in enumerate(top, 1):
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=nc); c = ws.cell(r, 1); text(c, v); c.font = F(size=sz, bold=bold); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.row_dimensions[r].height = 24 if r == 1 else 17
        r0 = len(top) + 1
        for i, (h, w, _k) in enumerate(hs, 1):
            c = ws.cell(r0, i); text(c, h); c.font = F(size=10, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="2B3D5C"); c.border = bx; c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[GL(i)].width = max(9, w / 5.2)
        ws.row_dimensions[r0].height = 30
        n = r0
        for row in t["rows"]:
            n += 1
            for i, v in enumerate(row, 1):
                k = hs[i - 1][2]; c = ws.cell(n, i); text(c, None if v == "" else v); c.border = bx; c.font = F(size=10)
                c.alignment = Alignment(vertical="center", wrap_text=k == "t", horizontal="center" if k in "cd" else "right" if k in "nr" else None)
                c.number_format = {"r": "#,##0.00", "n": "#,##0.###", "d": "dd-mm-yyyy"}.get(k, "@")
                if k == "n" and isinstance(v, (int, float)) and not v % 1:
                    c.number_format = "#,##0"
        if t.get("total") and t["rows"]:
            for i, v in enumerate(_rk_total(t), 1):
                c = ws.cell(n + 1, i); c.border = bx; c.font = F(size=10, bold=True); c.fill = PatternFill("solid", fgColor="E1E7F0")
                if isinstance(v, (int, float)):
                    c.value = f"=SUM({GL(i)}{r0 + 1}:{GL(i)}{n})"; c.number_format = "#,##0.00" if hs[i - 1][2] == "r" else "#,##0.###" if v % 1 else "#,##0"
                elif v:
                    text(c, v)
        ws.freeze_panes = f"A{r0 + 1}"; ws.page_setup.paperSize = 9; ws.page_setup.orientation = "landscape" if len(hs) > 7 else "portrait"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0; ws.sheet_properties.pageSetUpPr.fitToPage = True; ws.print_title_rows = f"{r0}:{r0}"
        if t["rows"]:
            ws.auto_filter.ref = f"A{r0}:{GL(len(hs))}{n}"
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()

def rk_buttons(title, sub, tables, metrics=(), key="rk", xl=True):
    """PDF + Excel download button."""
    fn = re.sub(r"[\s\\/:*?\"<>|&%#.,()=]+", "_", f"{title}_{sub}").strip("_")[:90]; cs = st.columns(2) if xl else [st]
    a = (_rk_head(), title, sub, tables, tuple(metrics))
    try:
        cs[0].download_button("📄 PDF download karein", _rk_pdf(*a), file_name=fn + ".pdf", mime="application/pdf", type="primary", key=key + "_pdf", **_FULL)
    except Exception as e:
        cs[0].error(f"PDF nahi bani: {e}")
    if xl:
        cs[1].download_button("📥 Excel download karein", _rk_xlsx(*a), file_name=fn + ".xlsx", mime=_XL, key=key + "_xl", **_FULL)

def rk_show(title, sub, tables, metrics=(), key="rk"):
    """Report screen par + PDF / Excel button."""
    if metrics:
        for c, (n, v) in zip(st.columns(len(metrics)), metrics):
            c.metric(n, v if isinstance(v, str) else f"₹ {inr(v)}")
    rk_buttons(title, sub, tables, metrics, key)
    for i, t in enumerate(tables):
        if t.get("title"):
            st.markdown(f"**{t['title']}**")
        if not t["rows"]:
            st.info("Is samay mein koi entry nahi."); continue
        rows = t["rows"] + ([_rk_total(t)] if t.get("total") else [])
        st.dataframe(pd.DataFrame([[_rk_txt(v, h[2]) for v, h in zip(r, t["heads"])] for r in rows], columns=[h[0] for h in t["heads"]]), hide_index=True, key=f"{key}_{i}", **_FULL)

def rk_df_table(df, title="", total=True):
    """DataFrame se report table: number wale khaane = rakam."""
    hs = []
    for c in df.columns:
        num_ = pd.api.types.is_numeric_dtype(df[c]); ln = max([len(str(c))] + [min(len(_rk_txt(v, "r" if num_ else "t")), 34) for v in df[c]])
        hs.append((str(c), max(38, ln * 4.6), ("n" if pd.api.types.is_integer_dtype(df[c]) else "r") if num_ else "t"))
    return {"title": title, "nosum": ("Din",), "heads": hs, "rows": [[None if v is None or v != v else v.item() if hasattr(v, "item") else v for v in r] for r in df.itertuples(index=False)], "total": total and any(h[2] in "nr" for h in hs)}

def _rk_ft(r):
    return re.sub(r"[^a-z]", "", str(r.get("ftype") or "").lower())

def _rk_tot(r):
    return round(float(lr_money(r)[2]), 2)

def _rk_got(r):
    """LR par mila paisa: advance; Paid LR = poora."""
    a = num(r.get("advance"))
    return max(a, _rk_tot(r)) if _rk_ft(r) in ("paid", "prepaid") else a

def _rk_goods(r):
    d = str(r.get("descr") or "").strip()
    return d or ", ".join(dict.fromkeys(str(i.get("descr") or "").strip() for i in r.get("items") or [] if str(i.get("descr") or "").strip()))

def _rk_pk(r):
    return sum(num(i.get("packages")) for i in r.get("items") or []) if r.get("items") else num(r.get("packages"))

def _rk_no(r):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", str(r.get("lr_no") or ""))]

def _rk_period(key, first="Is mahina", every=False):
    """(kab se, kab tak) - na bane to None"""
    today = dt.date.today(); fy0 = today.year - (today.month < 4)
    o = ["Is mahina", "Mahina chunein", "Financial year", "Apni dates"] + (["Shuru se aaj tak"] if every else [])
    m = st.radio("Kis samay ki report?", o, index=o.index(first), horizontal=True, key=key + "m")
    if m == "Is mahina":
        return today.replace(day=1), today
    if m == "Mahina chunein":
        ms = [dt.date(today.year + (today.month - 1 - k) // 12, (today.month - 1 - k) % 12 + 1, 1) for k in range(36)]
        a = st.selectbox("Mahina", ms, format_func=lambda x: x.strftime("%B %Y"), key=key + "mm")
        return a, dt.date(a.year + a.month // 12, a.month % 12 + 1, 1) - dt.timedelta(days=1)
    if m == "Financial year":
        y = st.selectbox("Financial year", [fy0 - k for k in range(5)], format_func=lambda y: f"{y}-{str(y + 1)[2:]}", key=key + "fy")
        return dt.date(y, 4, 1), dt.date(y + 1, 3, 31)
    if m == "Apni dates":
        c1, c2 = st.columns(2)
        a = c1.date_input("Kab se", value=today.replace(day=1), format="DD-MM-YYYY", key=key + "a"); z = c2.date_input("Kab tak", value=today, format="DD-MM-YYYY", key=key + "z")
        if z < a:
            st.error("'Kab tak' ki date 'Kab se' ke baad honi chahiye."); return None
        return a, z
    return dt.date(2000, 1, 1), dt.date(2100, 1, 1)

def _rk_sub(p):
    return "Shuru se aaj tak" if p[0].year == 2000 else f"{p[0]:%d-%m-%Y} se {p[1]:%d-%m-%Y}"

def _rk_iso(x):
    try:
        return dt.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None

# ---------- LR list ----------
def _rk_nb(t):
    """Payment alag likha jaata hai, isliye LR list mein baaki nahi dikhate (sahi baaki: Ledger / Party baaki)."""
    if not True:
        return t
    ix = [i for i, h in enumerate(t["heads"]) if h[0] != "Baaki Rs"]
    return {**t, "heads": [("LR par mila Rs" if h[0] == "Mila Rs" else h[0], *h[1:]) for h in t["heads"] if h[0] != "Baaki Rs"], "rows": [[r[i] for i in ix] for r in t["rows"]]}

def rk_lr_table(rows, title="LR list"):
    return _rk_nb({"title": title, "total": True, "heads": [("Date", 54, "d"), ("LR No", 48, "t"), ("Consignor", 116, "t"), ("Consignee", 118, "t"), ("From", 62, "t"), ("To", 62, "t"), ("Truck", 66, "t"), ("Maal", 84, "t"), ("Pkgs", 34, "n"), ("Weight", 46, "t"),
            ("Bhada type", 42, "c"), ("Total Rs", 62, "r"), ("Mila Rs", 58, "r"), ("Baaki Rs", 62, "r")],
            "rows": [[_lr_date(r) or "", str(r["lr_no"]), r.get("consignor", ""), r.get("consignee", ""), r.get("frm", ""), r.get("to", ""), str(r.get("truck") or "").upper(), _rk_goods(r), _rk_pk(r), wtxt(r), str(r.get("ftype") or ""),
                      _rk_tot(r), _rk_got(r), round(_rk_tot(r) - _rk_got(r), 2)] for r in sorted(rows, key=lambda r: (_lr_date(r) or dt.date.max, _rk_no(r)))]})

def rk_lr_day(rows):
    by, bm = {}, {}
    for r in rows:
        d = _lr_date(r)
        if d:
            for g, k in ((by, d), (bm, d.replace(day=1))):
                x = g.setdefault(k, [0, 0.0, 0.0]); x[0] += 1; x[1] += _rk_tot(r); x[2] += _rk_got(r)
    H = lambda n, k: [(n, 90, k), ("LR", 50, "n"), ("Total Rs", 100, "r"), ("Mila Rs", 100, "r"), ("Baaki Rs", 100, "r")]
    f = lambda v: [v[0], round(v[1], 2), round(v[2], 2), round(v[1] - v[2], 2)]
    return [_rk_nb(t) for t in [{"title": "Month-wise", "total": True, "heads": H("Mahina", "t"), "rows": [[k.strftime("%B %Y")] + f(v) for k, v in sorted(bm.items())]},
            {"title": "Day-wise", "total": True, "heads": H("Date", "d"), "rows": [[k] + f(v) for k, v in sorted(by.items())]}]]

def rk_lr_pdf(rows, a, z, key="rklr"):
    """Purani LR report ke saath PDF button."""
    rk_buttons("LR Report", _rk_sub((a, z)), rk_lr_day(rows) + [rk_lr_table(rows)], (), key, xl=False)

def rk_reg_pdf(rows, period, key="rkreg"):
    rk_buttons("LR Register", period, [{"title": "", "heads": [("SN", 26, "n"), ("Date", 54, "d"), ("LR No", 56, "t"), ("Consignor", 150, "t"), ("Consignee", 150, "t"), ("From", 76, "t"), ("To", 76, "t"), ("Truck No", 74, "t")],
                "rows": [[i + 1, _rk_iso(r.get("date")) or str(r.get("date") or ""), str(r.get("lr_no", "")), r.get("consignor", ""), r.get("consignee", ""), r.get("frm", ""), r.get("to", ""), str(r.get("truck") or "").upper()] for i, r in enumerate(rows)]}], (), key, xl=False)

# ---------- Invoice report ----------
def _rk_calc(b):
    """(rakam GST ke bina, GST, GST kaun bharega, bill total)"""
    rate, _i, taxable, tax, grand = tax_calc(b); m = tax_mode(b.get("tax")); return round(taxable, 2), round(tax, 2) if m.startswith("FCM") else 0.0, "" if m == "NONE" or not rate else f"RCM {rate:g}%" if m.startswith("RCM") else f"{rate:g}%", round(grand, 2)

def _rk_blrs(r, b):
    return [str(x) for x in (b.get("lrs") or [y.get("lr_no") for y in b.get("rows") or b.get("lines") or [] if isinstance(y, dict)]) if str(x or "").strip()] or [str(r["lr_no"])]

def rk_invoice():
    st.subheader("🧾 Invoice Report")
    p = _rk_period("rki_")
    if not p:
        return
    rows = [(r, r["bill"], _rk_iso(r["bill"].get("inv_date")) or _lr_date(r)) for r in lr_all(True) if (r.get("bill") or {}).get("inv_no")]
    rows = sorted([x for x in rows if x[2] and p[0] <= x[2] <= p[1]], key=lambda x: (x[2], _rk_no({"lr_no": x[1]["inv_no"]})))
    ps = {}
    for _r, b, _d in rows:
        ps.setdefault(_pkey(b.get("buyer")), str(b.get("buyer") or "").strip())
    who = st.selectbox("Party", [""] + sorted(ps, key=lambda k: ps[k].lower()), key="rki_p", format_func=lambda k: ps.get(k, "Sabhi party"))
    if who:
        rows = [x for x in rows if _pkey(x[1].get("buyer")) == who]
    T, by, bm = [], {}, {}
    for r, b, d in rows:
        amt, gst, how, tot = _rk_calc(b); T.append([str(b["inv_no"]), d, str(b.get("buyer") or ""), str(b.get("buyer_gstin") or ""), ", ".join(_rk_blrs(r, b)), amt, gst, how, tot])
        for g, k in ((by, _pkey(b.get("buyer"))), (bm, d.replace(day=1))):
            x = g.setdefault(k, [0, 0.0, 0.0, 0.0]); x[0] += 1; x[1] += amt; x[2] += gst; x[3] += tot
    f = lambda v: [v[0]] + [round(y, 2) for y in v[1:]]
    H = [("Bill", 45, "n"), ("Rakam Rs", 90, "r"), ("GST Rs", 80, "r"), ("Bill Total Rs", 95, "r")]
    ts = [{"title": "Invoice list", "total": True, "heads": [("Invoice No", 66, "t"), ("Date", 54, "d"), ("Party (Bill to)", 150, "t"), ("GSTIN", 92, "t"), ("LR No", 96, "t"), ("Rakam Rs", 74, "r"), ("GST Rs", 62, "r"), ("GST", 58, "c"), ("Bill Total Rs", 78, "r")], "rows": T},
          {"title": "Party-wise", "total": True, "heads": [("Party", 220, "t")] + H, "rows": [[ps[k]] + f(v) for k, v in sorted(by.items(), key=lambda x: -x[1][3])]},
          {"title": "Month-wise", "total": True, "heads": [("Mahina", 220, "t")] + H, "rows": [[k.strftime("%B %Y")] + f(v) for k, v in sorted(bm.items())]}]
    rk_show("Invoice Report" + (f" - {ps[who]}" if who else ""), _rk_sub(p), ts if T else ts[:1], (("Kul bill", str(len(T))), ("Rakam (bina GST)", round(sum(x[5] for x in T), 2)), ("GST", round(sum(x[6] for x in T), 2)), ("Bill Total", round(sum(x[8] for x in T), 2))), "rki")
    if any(str(x[7]).startswith("RCM") for x in T):
        st.caption("RCM wala GST party khud bharti hai, isliye wo Bill Total mein nahi juda.")

# ---------- Kharcha, Profit & Loss, Payment (wahi hisab jo Hisab Reports mein hai) ----------
def _rk_fin():
    rows, fins = lr_all(), fin_all()
    return rows, fins, fin_book(rows, fins)

def _rk_exps(sl):
    return sl["exps"]

def rk_exp():
    st.subheader("💸 Kharcha (Expense) Report")
    p = _rk_period("rke_")
    if not p:
        return
    _r, _f, book = _rk_fin(); X = _rk_exps(fin_slice(book, *p)); tks, cats = {}, sorted({exp_cat(e) for e, _ in X})
    for e, _t in X:
        tks.setdefault(truck_key(e.get("truck")), str(e.get("truck") or "").upper() or "Office / aam")
    a, b = st.columns(2)
    tk = a.selectbox("Truck", ["*"] + sorted(tks), key="rke_t", format_func=lambda k: "Sabhi" if k == "*" else tks.get(k, k)); ct = b.selectbox("Kharcha", ["*"] + cats, key="rke_c", format_func=lambda k: "Sabhi" if k == "*" else k)
    X = [(e, t) for e, t in X if tk in ("*", truck_key(e.get("truck"))) and ct in ("*", exp_cat(e))]
    def grp(f):
        g = {}
        for e, _t in X:
            x = g.setdefault(f(e), [0, 0.0]); x[0] += 1; x[1] += num(e.get("amount"))
        return [[k, v[0], round(v[1], 2)] for k, v in sorted(g.items(), key=lambda x: -x[1][1])]
    H = lambda n: [(n, 240, "t"), ("Entry", 60, "n"), ("Amount Rs", 110, "r")]
    rk_show("Expense Report" + ("" if tk == "*" else f" - {tks[tk]}") + ("" if ct == "*" else f" - {ct}"), _rk_sub(p),
            [{"title": "Kharcha kis cheez mein", "total": True, "heads": H("Kharcha"), "rows": grp(lambda e: exp_cat(e))}, {"title": "Truck-wise kharcha", "total": True, "heads": H("Truck"), "rows": grp(lambda e: str(e.get("truck") or "").upper() or "Office / aam")},
             {"title": "Saari entries", "total": True, "heads": [("Date", 54, "d"), ("Kharcha", 104, "t"), ("Truck", 72, "t"), ("Trip", 130, "t"), ("Detail", 150, "t"), ("Kaise", 44, "c"), ("Amount Rs", 72, "r")],
              "rows": [[_rk_iso(e.get("date")) or "", exp_cat(e), str(e.get("truck") or "").upper(), t["route"] if t else "", exp_note(e), e.get("mode") or "", num(e.get("amount"))] for e, t in sorted(X, key=lambda x: str(x[0].get("date")))]}],
            (("Entry", str(len(X))), ("Kul kharcha", round(sum(num(e.get("amount")) for e, _ in X), 2))), "rke")

def rk_pay():
    st.subheader("💰 Payment Report")
    p = _rk_period("rky_")
    if not p:
        return
    rows, fins, _b = _rk_fin(); L = [e for e in fins if e.get("kind") == "pay" and _rk_iso(e.get("date")) and p[0] <= _rk_iso(e["date"]) <= p[1]]; ps = {}
    for e in L:
        ps.setdefault(_pkey(e.get("party")), str(e.get("party") or "").strip() or "(naam nahi likha)")
    who = st.selectbox("Party", ["*"] + sorted(ps), key="rky_p", format_func=lambda k: "Sabhi party" if k == "*" else ps.get(k, k)); L = [e for e in L if who in ("*", _pkey(e.get("party")))]; g = {}
    for e in L:
        x = g.setdefault(_pkey(e.get("party")), [0, 0.0]); x[0] += 1; x[1] += num(e.get("amount"))
    A = [r for r in rows if _rk_got(r) and _lr_date(r) and p[0] <= _lr_date(r) <= p[1]] if who == "*" else []
    ts = [{"title": "Party se mile payment", "total": True, "heads": [("Date", 54, "d"), ("Party", 150, "t"), ("Kiska", 120, "t"), ("Kaise", 46, "c"), ("Note", 110, "t"), ("Amount Rs", 76, "r")],
           "rows": [[_rk_iso(e["date"]), ps[_pkey(e.get("party"))], f"Bill {e['bill']}" if e.get("bill") else "LR " + ", ".join(map(str, e["lrs"])) if e.get("lrs") else "On account", e.get("mode") or "", str(e.get("note") or ""), num(e.get("amount"))] for e in sorted(L, key=lambda e: str(e["date"]))]},
          {"title": "Party-wise", "total": True, "heads": [("Party", 240, "t"), ("Entry", 60, "n"), ("Amount Rs", 110, "r")], "rows": [[ps[k], v[0], round(v[1], 2)] for k, v in sorted(g.items(), key=lambda x: -x[1][1])]}]
    if A:
        ts.append({"title": "LR par mila (Advance / Paid)", "total": True, "heads": [("Date", 54, "d"), ("LR No", 60, "t"), ("Consignor", 160, "t"), ("Consignee", 160, "t"), ("Type", 50, "c"), ("Mila Rs", 76, "r")], "rows": [[_lr_date(r), str(r["lr_no"]), r.get("consignor", ""), r.get("consignee", ""), str(r.get("ftype") or ""), _rk_got(r)] for r in sorted(A, key=_lr_date)]})
    rk_show("Payment Report" + ("" if who == "*" else f" - {ps[who]}"), _rk_sub(p), ts, (("Payment entry", str(len(L))), ("Payment mila", round(sum(num(e.get("amount")) for e in L), 2)), ("LR par mila", round(sum(map(_rk_got, A)), 2))), "rky")

# ---------- Reports page ----------
def rep_center():
    R = {"📄 LR Report (day / month / LR list)": reports_page, "🧾 Invoice Report": rk_invoice, "💸 Kharcha (Expense) Report": rk_exp, "💰 Payment Report": rk_pay}
    w = st.selectbox("📑 Kaunsi report chahiye?", list(R), key="rk_which") if len(R) > 1 else list(R)[0]
    st.caption("Party Ledger '📗 Party Ledger' mein, aur Truck Wise / Monthly Profit & Loss / Trip / Driver / EMI report '💰 Hisab Reports' mein PDF + Excel ke saath hain.")
    R[w]()

# ---------- 📝 LETTERHEAD: company ke letterhead par type karke PDF / print ----------
LTR_PRE = "__LTR__"      # har letter apni alag row mein
LTR_IMG = os.path.join(_HERE, "letterhead.jpg")

def _ltr_parse(pairs):
    out = []
    for k, v in pairs:
        if str(k).startswith(LTR_PRE):
            try:
                e = json.loads(v)
            except (ValueError, TypeError):
                continue
            if isinstance(e, dict):
                e["id"] = str(k)[len(LTR_PRE):]; out.append(e)
    return sorted(out, key=lambda e: (str(e.get("date")), str(e.get("at"))), reverse=True)

def ltr_all():
    sb = _sb()
    if sb:
        return _ltr_parse((x["lr_no"], x["data"]) for x in _sb_rows(sb))
    with db() as c:
        return _ltr_parse(c.execute("select k, v from settings where substr(k,1,?)=?", (len(LTR_PRE), LTR_PRE)).fetchall())

def _ltr_html(t):
    """Jaisa type kiya waisa: line, khaali line aur shuru ki jagah bani rahe. **shabd** = bold."""
    from html import escape
    out = []
    for ln in str(t or "").replace("\r", "").replace("\t", "    ").split("\n"):
        ln = escape(ln).replace("  ", "&#160;&#160;")
        out.append(f"<p>{re.sub(r'[*][*](.+?)[*][*]', r'<b>\1</b>', ln) or '&#160;'}</p>")
    return "".join(out)

def letter_pdf(e):
    """Letterhead par letter. Matter lamba ho to agla page bhi letterhead par. Hindi / English dono."""
    import pymupdf
    from html import escape
    sz = int(e.get("size") or 12); A4_ = pymupdf.paper_rect("a4"); k = A4_.width / 1131
    css = f"* {{font-family: sans-serif; font-size: {sz}px; line-height: 1.45;}} p {{margin: 0;}} .j p {{text-align: justify;}} .s {{text-align: center; font-weight: bold; text-decoration: underline;}}"
    h = ""
    if _nm(e.get("to")):
        h += _ltr_html(str(e["to"]).strip("\n")) + "<p>&#160;</p>"
    if _nm(e.get("subject")):
        h += f'<p class="s">{escape(_nm(e["subject"]))}</p><p>&#160;</p>'
    h += f'<div class="{"j" if e.get("justify") else ""}">{_ltr_html(str(e.get("body") or "").rstrip())}</div>'
    box = pymupdf.Rect(48, 188, 548, 800); buf = io.BytesIO()
    story = pymupdf.Story(h, user_css=css); wr = pymupdf.DocumentWriter(buf); more, end = 1, box.y0
    while more:
        dev = wr.begin_page(A4_); more, fill = story.place(box); end = fill[3]
        story.draw(dev); wr.end_page()
    wr.close()
    doc = pymupdf.open("pdf", buf.getvalue())
    if e.get("sign"):
        if end + 96 > box.y1:
            doc.new_page(width=A4_.width, height=A4_.height); end = box.y0
        pg, y = doc[-1], end + 16
        lab = lambda r, t: pg.insert_htmlbox(r, f'<p style="font-family:sans-serif;font-size:11px;text-align:center;margin:0">{t}</p>')
        lab(pymupdf.Rect(338, y, 548, y + 18), f"<b>For {escape(comp_full())}</b>")
        if os.path.exists(SIGN):
            pg.insert_image(pymupdf.Rect(368, y + 18, 518, y + 60), filename=SIGN)
        lab(pymupdf.Rect(338, y + 62, 548, y + 80), "Authorised Signatory")
    xref, n = 0, doc.page_count
    dd = _edate(e)
    for i, pg in enumerate(doc):
        small = lambda r, t, al="left": pg.insert_htmlbox(r, f'<p style="font-family:sans-serif;font-size:11px;text-align:{al};margin:0;white-space:nowrap">{t}</p>')
        if dd:
            pg.draw_rect(pymupdf.Rect(922 * k, 296 * k, 1092 * k, 326 * k), color=None, fill=(1, 1, 1))
            small(pymupdf.Rect(927 * k, 157, 1102 * k, 173), "<b>" + dd.strftime("%d-%m-%Y") + "</b>")
        if _nm(e.get("ref")):
            small(pymupdf.Rect(96 * k, 157, 440, 173), "<b>" + escape(_nm(e["ref"])) + "</b>")
        if n > 1:
            small(pymupdf.Rect(400, 812, 548, 828), f"Page {i + 1} / {n}", "right")
        xref = pg.insert_image(A4_, xref=xref, overlay=False) if xref else pg.insert_image(A4_, filename=LTR_IMG, overlay=False)
    doc.subset_fonts()
    return doc.tobytes(garbage=3, deflate=True)

def _ltr_load(e=None, copy=False):
    """Letter form mein kholo (e na ho to naya khaali)"""
    ss = st.session_state; e = e or {}
    ss["lt_id"] = None if copy else e.get("id")
    ss["lt_ref"], ss["lt_to"], ss["lt_subject"], ss["lt_body"] = (str(e.get(x) or "") for x in ("ref", "to", "subject", "body"))
    ss["lt_date"] = dt.date.today() if copy or not e else _edate(e)
    ss["lt_size"] = int(e.get("size") or 12); ss["lt_justify"] = bool(e.get("justify")); ss["lt_sign"] = bool(e.get("sign", True))

def _ltr_keep(e):
    """Doosre page par jaakar lautein to bhi type kiya hua rahe"""
    st.session_state["_lt_keep"] = e

def letter_page():
    ss = st.session_state
    st.subheader("📝 Letterhead")
    st.caption("Jo type karenge wahi company ke letterhead par chhapega. Hindi ya English, dono chalega.")
    if not os.path.exists(LTR_IMG):
        st.error("letterhead.jpg file nahi mili. GitHub / folder mein app.py ke saath rakhein."); return
    try:
        old = ltr_all()
    except Exception as e:
        st.error(f"Saved letter nahi mil paye: {e}"); old = []
    if "lt_body" not in ss:
        k = ss.get("_lt_keep") or {}
        _ltr_load(k)
    if ss.get("lt_id") and ss["lt_id"] not in [x["id"] for x in old]:
        ss["lt_id"] = None       # khula letter delete ho chuka hai
    if ss.get("lt_msg"):
        st.success(ss.pop("lt_msg"))
    if ss["lt_id"]:
        st.info("✏️ Saved letter khula hai. Save karne par yahi letter badlega.")
    c1, c2 = st.columns(2)
    c1.text_input("Ref.", key="lt_ref", placeholder="jaise JARL/2026/15 (zaroori nahi)")
    c2.date_input("Date", key="lt_date", format="DD-MM-YYYY")
    st.text_area("Kisko (To)", key="lt_to", height=110, placeholder="To,\nThe Manager,\nABC Company, Jhansi")
    st.text_input("Subject", key="lt_subject", placeholder="jaise Subject: Regarding pending payment")
    st.text_area("Letter ka matter", key="lt_body", height=340, placeholder="Yahan type karein. Nayi line ke liye Enter dabayein.",
                 help="Kisi shabd ko mota karna ho to uske dono taraf ** lagayein, jaise **10,000**")
    s1, s2 = st.columns(2)
    s1.selectbox("Akshar ka size", [10, 11, 12, 13, 14, 16, 18], key="lt_size")
    s2.checkbox("✍️ Digital signature lagayein", key="lt_sign"); s2.checkbox("Dono kinaare barabar (justify)", key="lt_justify")
    e = {"id": ss["lt_id"], "date": str(ss["lt_date"] or ""), **{x: ss["lt_" + x] for x in ("ref", "to", "subject", "body", "size", "sign", "justify")}}
    _ltr_keep(e)
    try:
        pdf = letter_pdf(e)
    except Exception as x:
        st.error(f"Letter nahi bana: {x}"); pdf = None
    if pdf:
        with st.expander("👁️ Preview", expanded=True):
            import pymupdf
            for pg in pymupdf.open("pdf", pdf):
                st.image(pg.get_pixmap(dpi=110).tobytes("png"), use_container_width=True)
        b1, b2, b3 = st.columns(3)
        fn = re.sub(r"[^A-Za-z0-9]+", "_", f"Letter {e['ref'] or e['subject']} {_dmy(ss['lt_date'])}").strip("_") + ".pdf"
        if b1.button("💾 Save", type="primary", use_container_width=True, key="lt_save"):
            if not any(_nm(e[x]) for x in ("to", "subject", "body")):
                st.error("Letter khaali hai, pehle kuch type karein.")
            else:
                e["id"] = e["id"] or uuid.uuid4().hex[:16]; e["at"] = dt.datetime.now().isoformat(timespec="seconds")
                try:
                    _fin_put([(LTR_PRE + e["id"], json.dumps(e, ensure_ascii=False))])
                except Exception as x:
                    st.error(f"Save nahi hua: {x}")
                else:
                    ss["lt_id"] = e["id"]; ss["lt_msg"] = "Letter save ho gaya."; st.rerun()
        b2.download_button("📄 PDF", pdf, file_name=fn, mime="application/pdf", use_container_width=True, key="lt_pdf")
        with b3:
            print_button(pdf, "🖨️ Print", "ltp")
    st.button("➕ Naya letter", key="lt_new", use_container_width=True, on_click=_ltr_load)
    st.divider()
    st.markdown("**Saved letters**")
    if not old:
        st.caption("Abhi koi letter save nahi hua."); return
    byid = {x["id"]: x for x in old}
    first = lambda x: next((ln.strip() for ln in str(x or "").split("\n") if ln.strip() and _pkey(ln).strip(" ,") not in ("TO", "SEVA MEIN", "सेवा में")), "")
    name = lambda x: " | ".join(y for y in (fmt_d(x.get("date")), _nm(x.get("ref")), first(x.get("to"))[:40], _nm(x.get("subject"))[:50] or first(x.get("body"))[:50]) if y)
    p = st.selectbox("Letter chunein", list(byid), index=None, placeholder="Type karke dhoondhein", key=f"lt_pick_{ss.get('_tbl_gen', 0)}", format_func=lambda i: name(byid[i]) if i in byid else str(i))
    if p in byid:
        x = byid[p]; a, b, c = st.columns(3)
        a.button("✏️ Kholein / badlein", key="lt_open", use_container_width=True, on_click=_ltr_load, args=(x,))
        b.button("📋 Copy se naya", key="lt_copy", use_container_width=True, on_click=_ltr_load, args=(x, True))
        with c:
            delete_ui("kv", (LTR_PRE + p, "Letter delete ho gaya."), "Letter")

MENU = ["Naya LR", "Saved LR", "🧾 Bill", "🗂️ Saved Bills", "📝 Letterhead", "🏢 Parties", "📗 Party Ledger", "📒 LR Register", "🚛 Truck Report", "📊 Reports", "📈 Dashboard", "💸 Kharcha / Payment", "💰 Hisab Reports", "🚚 Meri Gaadiyan / EMI", "Company Details", "💾 Backup", "🔐 Password"]
if st.session_state.get("_open_bill_next"):
    open_bill_cb(st.session_state.pop("_open_bill_next"))
page = st.radio("Menu", MENU, horizontal=True, key="page", label_visibility="collapsed")
if page not in ("Naya LR", "🧾 Bill", "📝 Letterhead", "Company Details", "💾 Backup", "🔐 Password", "🚚 Challan", "Subscription"):   # list wale page chaude, taaki Edit / Delete dikhe
    st.markdown("<style>[data-testid='stMainBlockContainer'], .block-container {max-width: 1500px !important;}</style>", unsafe_allow_html=True)
if page != "📒 LR Register":
    st.session_state["rg_edit"] = None      # adhura badlav agli nayi entry par na lage
_del_msg()   # kisi bhi page par delete ka jawab

if page == "🔐 Password":
    st.subheader("Password badlein")
    with st.form("pw_change", clear_on_submit=True):
        old = st.text_input("Purana password", type="password")
        n1 = st.text_input("Naya password", type="password")
        n2 = st.text_input("Naya password dobara", type="password")
        if st.form_submit_button("💾 Password badlein", type="primary", use_container_width=True):
            try:
                if not pw_check(old, pw_get()):
                    st.error("Purana password galat hai.")
                elif len(n1) < 4:
                    st.error("Naya password kam se kam 4 akshar ka rakhein.")
                elif n1 != n2:
                    st.error("Naye dono password ek jaise nahi hain.")
                else:
                    pw_set(n1)
                    st.success("Password badal gaya. Agli baar naya password daalein.")
            except Exception as e:
                st.error(f"Password nahi badla: {e}")
    st.caption("Password bhool jaayein to Streamlit Secrets mein MASTER_PASSWORD = \"koi password\" daalkar usse khol sakte hain, phir yahan naya password rakh dein.")
    st.divider()
    if st.button("🚪 Logout", use_container_width=True):
        st.session_state["auth"] = False
        st.rerun()

if page == "🧾 Bill":
    bill_page()

if page == "🗂️ Saved Bills":
    saved_bills_page()

if page == "🏢 Parties":
    parties_page()

if page == "📗 Party Ledger":
    ledger_page()

if page == "📒 LR Register":
    register_page()

if page == "🚛 Truck Report":
    truck_page()

if page == "📊 Reports":
    rep_center()

if page == "📝 Letterhead":
    letter_page()

if page == "📈 Dashboard":
    dashboard_page()

if page == "💸 Kharcha / Payment":
    entry_page()

if page == "💰 Hisab Reports":
    hisab_page()

if page == "🚚 Meri Gaadiyan / EMI":
    fleet_page()

if page == "💾 Backup":
    backup_page()


if page == "Naya LR":
    if st.session_state.get("edit_lr"):
        st.info(f"✏️ Edit mode: LR {st.session_state['edit_lr']} - badlav karke PDF download karein, LR apne aap update ho jaayega.")
    _g = st.session_state.get("audio_gen", 0)
    st.audio_input("🎤 Mic dabake bolein, phir rok dein", key=f"mic_{_g}")
    st.file_uploader("📁 Ya voice file upload karein (WhatsApp voice note, mp3, m4a, wav, ogg, opus)",
                     type=["wav", "mp3", "m4a", "aac", "ogg", "opus", "oga", "flac"], key=f"upl_{_g}")
    st.text_area("Ya yahan type karein / bola hua text edit karein", key="spoken", height=80)
    st.button("🤖 Form bharein", type="primary", use_container_width=True, on_click=do_fill)
    if "msg" in st.session_state:
        kind, txt = st.session_state.pop("msg")
        getattr(st, kind)(txt)

    st.subheader("LR Form")
    plist = parties()
    c1, c2 = st.columns(2)
    c1.text_input("L.R. No.", key="f_lr_no")
    c2.date_input("Date", key="f_date", format="DD-MM-YYYY")
    _no = _norm_no(st.session_state["f_lr_no"])
    if _no and _no in lr_numbers() and _norm_no(st.session_state.get("edit_lr")) != _no:
        st.warning(f"⚠️ LR {st.session_state['f_lr_no'].strip()} pehle se ban chuki hai! Naya LR number daalein, "
                   "ya purani LR badalni ho to 'Saved LR' se Edit karein.")
    _party_block()
    st.markdown("**Items** (Packages · Method of Packing · Description · Weight sirf pehli line mein)")
    _wtext, _wunit = parse_wt(st.session_state["f_weight"])
    for i in range(int(st.session_state["n_items"])):
        if i:
            st.markdown(f"<div style='margin-top:4px;font-size:0.85em;opacity:.7'>Item {i + 1}</div>", unsafe_allow_html=True)
        if i == 0:
            a, b, w1, w2 = st.columns([1, 1.6, 1.5, 1.1])
        else:   # doosre item mein weight nahi - khaali jagah na bane
            a, b = st.columns([1, 1.6])
        a.text_input("Packages", key=f"f_ipk_{i}", placeholder="Pkgs")
        b.text_input("Method of Packing", key=f"f_ipack_{i}", placeholder="Packing")
        # Description: poori chaudai, 2 line ooncha - lamba description poora dikhe
        st.text_area("Description (said to contain)", key=f"f_idesc_{i}", height=72, placeholder="Description (lamba ho to bhi yahan poora likhein)")
        if i == 0:   # Actual / Charged weight sirf pehle item ke saath; 2nd, 3rd item mein khaali
            w1.text_input("Weight Actual", key="f_weight", placeholder="2 MT / 500 KG / Fixed", on_change=_lr_rate_cb,
                          help="Unit saath mein likhein: 2 MT, 500 KG, 20 quintal ya Fixed. Sirf number likha to KG maana jaayega.")
            w2.text_input("Weight Charged", key="f_chwt", placeholder=wtxt({"weight": _wtext, "wunit": _wunit}, "cweight") or "25 MT", on_change=_lr_rate_cb,
                          help="Charged weight alag ho to yahan likhein (jaise 25 MT) - Freight isi par banega. Khaali chhodein to LR par sirf unit (MT/KG/FIXED) chhapega.")
    i1, i2 = st.columns(2)
    i1.button("➕ Item jodein", use_container_width=True, on_click=add_item, disabled=st.session_state["n_items"] >= MAXI)
    i2.button("➖ Aakhri item hatayein", use_container_width=True, on_click=del_item, disabled=st.session_state["n_items"] <= 1)
    r1, r2, r3 = st.columns(3)
    r1.text_input("Rate Rs.", key="f_rate", on_change=_lr_rate_cb, placeholder="jaise 850",
                  help="Rate daalte hi Freight apne aap ban jaata hai (Weight x Rate). Freight haath se bhi badal sakte hain. Ye rate bill mein bhi jaata hai.")
    r2.selectbox("Rate kis par", list(RATE_UNITS), key="f_runit", format_func=RATE_UNITS.get, on_change=_lr_rate_cb)
    if num(st.session_state.get("f_rate")):
        r3.caption(f"Freight = {st.session_state.get('f_chwt') or st.session_state.get('f_weight') or '?'} x Rs {st.session_state['f_rate']} {RATE_UNITS[st.session_state['f_runit']].lower()}")
    c1, c2, c4, c3 = st.columns(4)
    c1.selectbox("To Pay / Paid / TBB", FTYPES, key="f_ftype")
    c2.text_input("Freight Rs.", key="f_freight"); c4.text_input("Labour Charge Rs.", key="f_hamali"); c3.text_input("Advance Rs. (gaadi wale ko)", key="f_advance")
    c1, c2 = st.columns(2)
    c1.text_input("Value (maal ki keemat)", key="f_value")
    c2.text_input("Invoice No. (ek se zyada ho to comma se alag karein)", key="f_invoice")
    c1.text_input("PO Number", key="f_po", placeholder="Purchase Order no. (na ho to khaali)")
    c2.text_input("E-Way Bill No.", key="f_esugam")
    st.text_input("Delivery at", key="f_delivery", placeholder="Maal kahan utarna hai")
    st.text_input("Remarks (LR ke Remarks khaane mein chhapega)", key="f_remarks")
    _m = lr_money({k: st.session_state["f_" + k] for k in ("freight", "hamali", "advance", "ftype")})
    st.write(f"**LR ka Total: Rs {inr(_m[2] - _m[3])}**  (Freight {inr(_m[0])} + Labour {inr(_m[1])} - Advance {inr(_m[3])})")

    if os.path.exists(SIGN):
        st.session_state.setdefault("f_sign", True)
        st.checkbox("✍️ Digital signature lagayein", key="f_sign")
    else:
        st.session_state["f_sign"] = True
        st.caption("✍️ Digital signature lagana ho to 'Company Details' mein sign ki photo upload karein. Tab tak Authorised Signatory ki jagah khaali chhapegi.")
    d = {k: st.session_state["f_" + k] for k in KEYS}
    d["items"] = get_items(st.session_state)
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["sign"] = st.session_state["f_sign"]
    d["weight"], d["wunit"] = parse_wt(st.session_state["f_weight"])
    d["cweight"] = ""; d["cunit"] = d["wunit"]
    d["ftype"] = st.session_state["f_ftype"]; d["date"] = str(st.session_state["f_date"])
    d["consignor_gst"] = str(st.session_state["f_cnor_gst"]).strip().upper()
    d["consignee_gst"] = str(st.session_state["f_cnee_gst"]).strip().upper()
    d["consignor_addr"] = str(st.session_state["f_cnor_addr"]).strip(); d["consignee_addr"] = str(st.session_state["f_cnee_addr"]).strip()
    d["truck"] = d["truck"].strip().upper(); d["lr_no"] = d["lr_no"].strip()
    d["po_no"] = str(st.session_state.get("f_po", "")).strip()
    d["rate"] = str(st.session_state.get("f_rate", "")).strip(); d["runit"] = st.session_state.get("f_runit", "MT")
    st.caption("Sirf LR No. aur Truck No. bharkar bhi LR save aur PDF ho jaata hai. Baaki details baad mein Saved LR > Edit se bhar sakte hain.")
    copy_choice("ncopy_new")
    b1, b2, b3 = st.columns(3)
    editing = st.session_state.get("edit_lr")
    sv = "💾 Update" if editing else "💾 Save"
    pdf = make_pdf(d)
    fname = pdf_name(d)
    wa_to = cfg("WA_TO", "")
    if wa_ready() and wa_number(wa_to):
        st.checkbox(f"📲 PDF download karte hi WhatsApp par {wa_number(wa_to)} ko bhejein", value=True, key="f_wa")
    send = wa_ready() and wa_number(wa_to) and st.session_state.get("f_wa", True)
    if send:
        summary = f"{d['lr_no']} | {d['frm']} se {d['to']} | {d['consignor']}"[:200]
        caption = f"LR No: {d['lr_no']}\n{d['frm']} to {d['to']}\nConsignor: {d['consignor']}\nConsignee: {d['consignee']}\nTruck: {d['truck']}\nGoods: {d['packages']} {d['packing']} {d['descr']}"
        b1.button(f"{sv} + 📄 PDF + WhatsApp", use_container_width=True, type="primary", key="go_lrwa", on_click=_defer_cb, args=("go_lrwa",))
        _run_defer("go_lrwa", dl_cb, (d, pdf, fname, wa_to, caption, summary), dl=(pdf, fname))
    else:
        b1.button(f"{sv} + 📄 PDF", use_container_width=True, type="primary", key="go_lrpdf", on_click=_defer_cb, args=("go_lrpdf",))
        _run_defer("go_lrpdf", dl_cb, (d,), dl=(pdf, fname))
        if not wa_ready():
            st.caption("WhatsApp par apne aap bhejne ke liye secrets mein WA_TOKEN aur WA_PHONE_ID daalein.")
    b2.button(f"{sv} + 🖨️ Print", use_container_width=True, key="go_lrprint", on_click=_defer_cb, args=("go_lrprint",))
    _run_defer("go_lrprint", save_print_cb, (d,))
    b3.button("🔳 QR (PNG)", use_container_width=True, key="go_qr", on_click=_defer_cb, args=("go_qr",))
    if "go_qr" in (st.session_state.get("_defer"), st.session_state.get("_autodl")):
        try:
            _run_defer("go_qr", lambda: True, dl=(qr_png(lr_qr_payload(d)), f"{d['lr_no']}_QR.png", "image/png"))
        except (ValueError, KeyError, IndexError) as e:
            b3.caption(f"QR nahi bana: {e}")
    if st.session_state.pop("do_print_lr", False):
        st.caption("LR save ho gaya. Print window na khule (mobile par) to ye button dabayein:")
        print_button(pdf, "🖨️ LR Print karein", "plr", auto=True)
    if "msg2" in st.session_state:
        kind, txt = st.session_state.pop("msg2")
        getattr(st, kind)(txt)
    st.button("🧾 Is LR ka Bill banayein", use_container_width=True, key="go_bill", on_click=_defer_cb, args=("go_bill",))
    _run_defer("go_bill", bill_from_form_cb, (d,))
    st.button("➕ Naya LR (form saaf)", use_container_width=True, on_click=reset_form)

if page == "Saved LR":
    st.caption("Storage: " + storage_mode())
    try:
        rows = lr_serial(lr_all())
    except Exception as e:
        rows = []
        st.error(f"Saved LR nahi mil paye: {e}")
    if not rows:
        st.info("Abhi koi LR save nahi hua. PDF download karte hi LR apne aap save ho jaata hai.")
    else:
        q = st.text_input("🔎 Khojein (LR number, party, truck, city...)", key="lr_q").strip().lower()
        def _line(r):
            return " ".join(str(r.get(k, "")) for k in ("lr_no", "consignor", "consignee", "frm", "to", "truck", "invoice")).lower()
        shown = [r for r in rows if q in _line(r)] if q else rows
        def _dd(x):
            try:
                return dt.date.fromisoformat(str(x)).strftime("%d-%m-%Y")
            except ValueError:
                return str(x)
        df = pd.DataFrame([{"LR No": r["lr_no"], "Date": _dd(r["date"]), "Consignor": r["consignor"], "Consignee": r["consignee"],
                            "From": r["frm"], "To": r["to"], "Truck": r["truck"], "Weight": wtxt(r), "Freight": r["freight"], "Labour": r["hamali"],
                            "Advance": r["advance"], "Type": r["ftype"], "Invoice": r["invoice"],
                            "Bill No": (r.get("bill") or r.get("billed_in") or {}).get("inv_no", "")} for r in shown])
        st.caption("👇 List mein kisi bhi LR ki line par click karein, neeche uske Edit / Bill / Print button aa jayenge.")
        sel = sel_table(df, [A_lr(r) for r in shown], "lr_table")
        if shown:
            # LR number likh kar seedha bhi khol sakte hain
            _click_wins(sel, "lr_jump", "_lr_last")
            j1, j2 = st.columns([3, 1])
            jn = j1.text_input("Ya LR number likhein", key="lr_jump", placeholder="jaise 597").strip().upper()
            pick = None
            if jn:
                hit = [i for i, r in enumerate(shown) if str(r.get("lr_no", "")).strip().upper() == jn]
                if hit:
                    pick = hit[0]
                else:
                    j1.caption("Ye LR number list mein nahi mila.")
            elif sel and sel[0] < len(shown):
                pick = sel[0]
            if pick is None:
                st.info("Upar list mein LR par click karein (ya LR number likhein).")
            else:
                r_ = shown[pick]
                st.markdown(f"**Chuna gaya LR: {r_['lr_no']}** | {_dd(r_['date'])} | " + (f"{r_['consignor']} ➜ {r_['consignee']}" if r_['consignor'] or r_['consignee'] else f"Truck {r_['truck']}"))
                e1, e2 = st.columns(2)
                e1.button("✏️ Edit / Update karein", type="primary", use_container_width=True,
                          key=f"lr_edit_{r_['lr_no']}", on_click=edit_lr_cb, args=(r_,))
                e2.button("🧾 Bill dekhein" if (r_.get("bill") or r_.get("billed_in")) else "🧾 Is LR ka Bill banayein", use_container_width=True,
                          key=f"lr_bill_{r_['lr_no']}", on_click=open_bill_cb, args=(r_["lr_no"],))
                delete_ui("lr", r_["lr_no"], f"LR {r_['lr_no']}")
                copy_choice("ncopy_saved")
                p1, p2 = st.columns(2)
                with p1:
                    try:
                        print_button(make_pdf(r_), f"🖨️ LR {r_['lr_no']} Print", "slr")
                    except Exception as e:
                        st.caption(f"LR print nahi bana: {e}")
                with p2:
                    if r_.get("bill"):
                        try:
                            print_button(make_bill_pdf(r_, r_["bill"]), f"🖨️ Bill {r_['bill'].get('inv_no', '')} Print", "sbill")
                        except Exception as e:
                            st.caption(f"Bill print nahi bana: {e}")
        else:
            st.warning("Koi LR nahi mila.")
        st.download_button("⬇️ Excel/CSV", df.to_csv(index=False).encode("utf-8-sig"), "lr_list.csv", "text/csv")

if page == "Company Details":
    st.caption("Ye details LR ke PDF mein upar chhapti hain. Badalkar Save karein.")
    FIELDS = [("COMPANY_NAME", "Company ka naam", ""), ("TAGLINE", "Naam ke neeche wali line", ""),
              ("COMPANY_ADDRESS", "Poora address", ""), ("GSTIN", "GSTIN", ""), ("PAN", "PAN No.", ""),
              ("MOBILES", "Mobile numbers (comma se alag, max 3; pehla WhatsApp wala)", ""), ("BRANCH_OFFICE", "Branch Office", ""),
              ("BRANCH_MOBILES", "Branch ke mobile (comma se alag, max 2)", ""), ("JURISDICTION", "Jurisdiction (jaise Jhansi)", ""), ("EMAIL", "Email (sirf bill par)", ""),
              ("LR_COPIES", "LR ki copies (comma se alag; har copy ka alag page)", "CONSIGNEE COPY,CONSIGNOR COPY,DRIVER COPY,TRANSPORTER COPY"),
              ("APP_URL", "App ka online link (QR scan par LR isi se khulega, jaise https://xxxx.streamlit.app)", ""), ("LR_START", "Pehla LR No. (is software se banne wala)", "597"), ("LR_PREFIX", "LR No. ka prefix (na ho to khaali)", ""),
              ("WA_TO", "WhatsApp number jis par LR PDF jaana hai (country code ke saath)", ""),
              ("BILL_PREFIX", "Bill number ka prefix (jaise JARL26-27/)", "JARL/"),
              ("BILL_START", "Pehla bill number (is software se banne wala, jaise 286)", "1"),
              ("BILL_COPIES", "Bill ki copies (comma se alag, jaise ORIGINAL FOR RECIPIENT,DUPLICATE FOR TRANSPORTER)", "ORIGINAL FOR RECIPIENT"),
              ] + BANK_FIELDS
    with st.form("company"):
        vals = {k: st.text_input(lab, value=cfg(k, dflt), key="cfg_" + k) for k, lab, dflt in FIELDS}
        logo = st.file_uploader("Logo (png/jpg) - LR par gaadi ke baju wala JARL logo", type=["png", "jpg", "jpeg"])
        stamp_up = st.file_uploader("Rubber stamp (png/jpg) - bill par sign ke saath lagega", type=["png", "jpg", "jpeg"])
        sign_up = st.file_uploader("Digital signature (safed kaagaz par sign ki photo, png/jpg) - LR aur bill mein Authorised Signatory ke upar lagega", type=["png", "jpg", "jpeg"])
        if st.form_submit_button("💾 Save Company Details", use_container_width=True):
            if _sb():
                kv_set("__COMPANY__", json.dumps({k: v.strip() for k, v in vals.items()}, ensure_ascii=False)); company_kv.clear()
            else:
                with db() as c:
                    for k, v in vals.items():
                        c.execute("insert or replace into settings values(?,?)", (k, v.strip()))
            try:
                if logo is not None:
                    open(LOGO, "wb").write(prep_png(logo.getvalue(), max_w=420))
                if stamp_up is not None:
                    open(STAMP, "wb").write(prep_png(stamp_up.getvalue(), ink=(88, 60, 185), max_w=900))
                if sign_up is not None:
                    open(SIGN, "wb").write(prep_png(sign_up.getvalue(), ink=(20, 50, 200), max_w=700))
            except Exception as e:
                st.error(f"Image process nahi hui: {e}")
            st.success("Save ho gaya. Ab se PDF mein ye details aayengi.")
    cc1, cc2 = st.columns(2)
    if os.path.exists(LOGO):
        cc1.image(LOGO, width=90, caption="Current logo")
    if os.path.exists(SIGN):
        cc2.image(SIGN, width=140, caption="Current signature")
    if os.path.exists(STAMP):
        st.image(STAMP, width=200, caption="Current rubber stamp")

st.session_state.pop("_defer", None)   # na chala ho to agli baar mat chalao
