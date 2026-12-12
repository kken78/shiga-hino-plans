#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shiryo_hyo.py — 資料の表 data/hyo/(PLAN_SCHEMA §14・DESIGN.md ADR-20)

計画の資料(原典の PDF)の中の表とグラフを、生成AIの読み手2人がページの画像と原典の文字(§10)から読み、道具が2人の読みと
原典の文字を照らして、構造にしたデータとして持つ。1ページに1ファイル data/hyo/<計画id>/<ファイル名>-p<ページ>.json。
作るのは data/hyo/pages.tsv のページだけ。照合の相手は原典の文字(data/text・data/text_raw)だけで、原典の PDF は使わない。

使い方:
  python3 tools/shiryo_hyo.py --zairyo data/hyo/pages.tsv [--yomi DIR]
        # 材料をリポジトリの外の DIR(既定 /home/claude/an/hyo-yomi)に作る: ページのキーの一覧 pages.txt、束 taba-TT.txt
        #   (前の束は残し、まだ束に入っていないページだけを新しい束にする)、ページの文字 moji/<キー>.text.txt・.text_raw.txt、
        #   読み手への指示の文 shiji-yomite.md、ページの画像を作る命令 render.sh(原典の PDF のある PC で動かす)
  python3 tools/shiryo_hyo.py --torikomi <a のフォルダ> <b のフォルダ> [--yomi DIR] [--date YYYY-MM-DD]
        # 2人の読み(<フォルダ>/**/<キー>.json)のうち、両方にあるページを §14.3 で照らし、data/hyo/ と
        #   台帳 data/audit_log/hyo/<計画id>.tsv を書く。分かれた所の一覧(data/hyo の全部のページ)を DIR/wakare.tsv に出す
  python3 tools/shiryo_hyo.py --kensa          # data/hyo/ の形・原典の文字との照合・台帳・画像(§14.9。CI でも行う)
  python3 tools/shiryo_hyo.py --ichiran        # 資料ごとの数 build/hyo/ichiran.tsv(CI でも作り直す)
  python3 tools/shiryo_hyo.py --gazo <ページの画像のフォルダ>
        # <フォルダ>/<キー>.png から、表とグラフの部分を ichi で切り出して data/hyo_gazo/ に書く(Pillow が要る。§14.8)
  python3 tools/shiryo_hyo.py --hikaku [--yomi DIR]
        # 計画の JSON の照合済みの table ブロックの数と、同じページの資料の表の値を比べ、DIR/hikaku.tsv に出す(何も書き換えない)
  python3 tools/shiryo_hyo.py --selftest       # 道具の検査(作った読みと字で。原典は使わない)
"""
import csv
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HYO = ROOT / "data" / "hyo"
PAGES_TSV = HYO / "pages.tsv"
KIME_TSV = HYO / "kime.tsv"   # 決めた扱いの表(§14.10)
GAZO = ROOT / "data" / "hyo_gazo"
LEDGER_DIR = ROOT / "data" / "audit_log" / "hyo"
BUILD = ROOT / "build" / "hyo"
MANIFEST = ROOT / "data" / "manifest.json"
SOURCES_INDEX = ROOT / "data" / "sources_index.tsv"
TEXT = ROOT / "data" / "text"
TEXT_RAW = ROOT / "data" / "text_raw"
PLANS = ROOT / "data" / "plans"
AUDIT_LOG = ROOT / "data" / "audit_log"
YOMI_DEFAULT = Path("/home/claude/an/hyo-yomi")

SCHEMA = 1
SHURUI = ("hyo", "graph", "zu")
KIHYO = ("ai2", "hito", "yojin")
KAKUSHIN = ("takai", "chu", "hikui")
TABA_SIZE = 9            # 束のページの数
IOU_MIN = 0.5            # 表の数が2人で違うとき、位置で組にする重なりの下限(§14.3 の1)
H4_KAZU = 1              # H4 の抜き取りの数(資料ごと。案。取りまとめ役が決める。§14.7)
MARGIN = 0.01            # 画像の切り出しの余白(ページの幅と高さの割合。§14.8)
GAZO_MAX_BYTES = 150 * 1024
GAZO_MAX_W = 1200
YAJIRUSHI = re.compile(r"^\s*矢印の字\s*[:：]\s*")
YOMITE = ("a", "b", "hito")   # yajirushi の読み手。hito は依頼者が原典の表の画像で確かめた読み(§14.2)
YAJIRUSHI_HITO = re.compile(r"^矢印の字：(.+)（([^（）]+)）$")   # hito の ji の形(§14.2)

TOP_KEYS = ["schema", "id", "file", "page", "hyo", "sonota"]
HYO_KEYS = ["n", "shurui", "kihyo", "dai", "ue_no_midashi", "tani", "midashi_gyo", "midashi_retsu", "masu", "ketsugo",
            "chu", "ichi", "tsuzuku", "tsuzuki", "yomenai", "kakushin", "note", "kiridashi"]
HYO_REQ = [k for k in HYO_KEYS if k != "kiridashi"]
NOTE_KEYS = {"wakare": {"gyo", "retsu", "a", "b", "saiyo"}, "moji_nashi": {"gyo", "retsu", "ji"},
             "ketsugo": {"a", "b"}, "katachi": {"a", "b"}, "ji": {"ran", "a", "b", "saiyo"}, "yajirushi": {"ji", "yomite"},
             "kime": {"ran", "ji"}}
H1_NOTES = ("wakare", "moji_nashi")   # 分かれた欄(§14.7。結合・見出しの数・題などの字は記録だけ)
FOCUS = "要人確認:"
KIME_HEAD = ["key", "n", "ran", "ji", "kimeta", "hi", "konkyo"]
KIME_RAN = ("chu",)   # 決めた扱いで入れてよい欄(§14.10)

LEDGER_HEAD = ["key", "tab", "block_no", "btype", "block_label", "label", "value", "unit", "source",
               "checked", "reviewer", "date", "note"]
LEDGER_COMMENT = ("# 資料の表の台帳(PLAN_SCHEMA §14.7)。1表1行。auto:ai は「読み手2人がページの画像と文字を読み、読みが同じで、"
                  "字が原典の文字にある」の意。人の確認は reviewer が人の名前の行だけ。")
LEDGER_NOTE = "2人の読みが同じで、欄の字が原典の文字にある。人の確認は未了"
ICHIRAN_HEAD = ["id", "file", "pages", "hyo", "graph", "zu", "atai_ari", "zenbu_icchi", "wakare_ran", "moji_nashi_ran",
                "yojin", "h1", "h2", "h4"]


class Stop(Exception):
    pass


# ---------------------------------------------------------------- 字

def norm(s):
    """照合の正規化(§13.4 と同じ): NFKC と、空白(改行・改ページ・全角の空白を含む)を除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def nospace(s):
    return re.sub(r"\s+", "", s or "")


class PageText:
    """そのページの原典の文字(data/text と data/text_raw)。in_text は正規化して入っているか。"""

    def __init__(self, text, text_raw):
        self.text, self.text_raw = text, text_raw
        self.n = norm(text) + "\x00" + norm(text_raw)
        self.lit = nospace(text) + "\x00" + nospace(text_raw)

    def has(self, s):
        v = norm(s)
        return bool(v) and v in self.n

    def has_literal(self, s):
        v = nospace(s)
        return bool(v) and v in self.lit


# ---------------------------------------------------------------- 台帳・ページ

def load_index():
    with open(SOURCES_INDEX, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f, delimiter="\t")]


def stem(file):
    return file[:-4] if file.lower().endswith(".pdf") else file


def page_key(pid, file, page):
    return f"{pid}__{stem(file)}__p{page}"


def parse_key(key):
    m = re.fullmatch(r"([a-z0-9][a-z0-9_-]*?)__([A-Za-z0-9_.-]+?)__p(\d+)", key)
    if not m:
        raise Stop(f"ページのキーの形でない: {key}")
    return m.group(1), m.group(2) + ".pdf", int(m.group(3))


def hyo_path(pid, file, page):
    return HYO / pid / f"{stem(file)}-p{page}.json"


def read_pages_tsv(path=PAGES_TSV):
    rows = []
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    if not lines or lines[0].split("\t") != ["id", "file", "page", "irai"]:
        raise Stop(f"{path}: 見出しが id file page irai でない")
    for i, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        c = line.split("\t")
        if len(c) != 4 or not c[2].isdigit() or not re.fullmatch(r"\d{4}-\d\d-\d\d", c[3]):
            raise Stop(f"{path}:{i}: 行の形が違う: {line}")
        rows.append({"id": c[0], "file": c[1], "page": int(c[2]), "irai": c[3]})
    keys = [page_key(r["id"], r["file"], r["page"]) for r in rows]
    dup = [k for k, n in Counter(keys).items() if n > 1]
    if dup:
        raise Stop(f"{path}: 同じページが2行ある: {dup}")
    return rows


_TEXT_CACHE = {}


def page_texts(pid, file):
    k = (pid, file)
    if k not in _TEXT_CACHE:
        p1 = TEXT / pid / f"{stem(file)}.txt"
        p2 = TEXT_RAW / pid / f"{stem(file)}.txt"
        if not p1.exists() or not p2.exists():
            raise Stop(f"原典の文字が無い: {p1.relative_to(ROOT)} か {p2.relative_to(ROOT)}")
        t1 = p1.read_text(encoding="utf-8").split("\f")
        t2 = p2.read_text(encoding="utf-8").split("\f")
        _TEXT_CACHE[k] = (t1, t2)
    return _TEXT_CACHE[k]


def page_text(pid, file, page):
    t1, t2 = page_texts(pid, file)
    if not 1 <= page <= min(len(t1), len(t2)) - (1 if t1 and t1[-1] == "" else 0):
        raise Stop(f"{pid}/{file} p.{page}: 原典の文字の中に無いページ")
    return PageText(t1[page - 1], t2[page - 1])


def check_pages_rows(rows, index):
    pdfs = {(r["id"], r["file"]) for r in index if r["file"].lower().endswith(".pdf")}
    errs = []
    for r in rows:
        if (r["id"], r["file"]) not in pdfs:
            errs.append(f"pages.tsv: 台帳に無い PDF: {r['id']}/{r['file']}")
            continue
        try:
            page_text(r["id"], r["file"], r["page"])
        except Stop as e:
            errs.append(f"pages.tsv: {e}")
    return errs


# ---------------------------------------------------------------- 読みの形

def check_yomi(d, key):
    """読み手の出力の形。誤りの文の並び(直さずに止めるため)。"""
    errs = []
    if not isinstance(d, dict) or not isinstance(d.get("hyo"), list):
        return [f"{key}: hyo の並びが無い"]
    if d.get("page") != key:
        errs.append(f"{key}: page が {d.get('page')!r}")
    for i, h in enumerate(d["hyo"]):
        w = f"{key} 表{i + 1}"
        if not isinstance(h, dict):
            errs.append(f"{w}: 要素が辞書でない")
            continue
        if h.get("shurui") not in SHURUI:
            errs.append(f"{w}: shurui が {h.get('shurui')!r}")
        m = h.get("masu", [])
        if not isinstance(m, list) or any(not isinstance(r, list) or any(not isinstance(c, str) for c in r) for r in m):
            errs.append(f"{w}: masu が字の並びの並びでない")
        for k in ("dai", "tani", "ue_no_midashi"):
            if not isinstance(h.get(k, ""), str):
                errs.append(f"{w}: {k} が字でない")
        for k in ("chu", "yomenai", "ketsugo"):
            if not isinstance(h.get(k, []), list):
                errs.append(f"{w}: {k} が並びでない")
    if not isinstance(d.get("sonota", []), list):
        errs.append(f"{key}: sonota が並びでない")
    return errs


# ---------------------------------------------------------------- 照合(§14.3)

def _ichi(h):
    v = h.get("ichi")
    if (isinstance(v, list) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)
            and all(0 <= x <= 1 for x in v) and v[0] < v[2] and v[1] < v[3]):
        return [float(x) for x in v]
    return None


def iou(p, q):
    if not p or not q:
        return 0.0
    w = min(p[2], q[2]) - max(p[0], q[0])
    h = min(p[3], q[3]) - max(p[1], q[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1]) - inter
    return inter / union if union > 0 else 0.0


def pair_tables(A, B):
    """組の並び [(a か None, b か None)](§14.3 の1)。"""
    if len(A) == len(B):
        return list(zip(A, B))
    cand = sorted(((iou(_ichi(a), _ichi(b)), i, j) for i, a in enumerate(A) for j, b in enumerate(B)), reverse=True)
    ua, ub, pairs = set(), set(), {}
    for v, i, j in cand:
        if v < IOU_MIN:
            break
        if i in ua or j in ub:
            continue
        ua.add(i); ub.add(j); pairs[i] = j
    out = []
    for i, a in enumerate(A):
        out.append((a, B[pairs[i]] if i in pairs else None))
    for j, b in enumerate(B):
        if j not in ub:
            out.append((None, b))
    # ページの上からの順(位置があれば上、無ければ読みの順)に並べる
    def top(pr):
        ic = _ichi(pr[0] or pr[1])
        return (ic[1] if ic else 2.0)
    return sorted(out, key=top) if all(_ichi(p[0] or p[1]) for p in out) else out


def pick(a, b, pt):
    """2人の字から1つを採る(§14.3 の3・4)。戻り値 (採った字, 分かれたか, 原典の文字に無いか)。"""
    a, b = a or "", b or ""
    if norm(a) == norm(b):
        if norm(a) == "":
            return a if a == b else "", False, False
        v = a if (pt.has_literal(a) or not pt.has_literal(b)) else b
        return (v, False, False) if pt.has(v) else ("", False, True)
    if not norm(a) or not norm(b):
        return "", True, False   # 一方だけが空: 欄の位置が分かれたとみなし、どちらも採らない(§14.3 の3)
    ina, inb = pt.has(a), pt.has(b)
    if ina and not inb:
        return a, True, False
    if inb and not ina:
        return b, True, False
    return "", True, False


def pick_one(v, pt):
    """読みが1人だけのときの字(原典の文字にあれば採る)。"""
    v = v or ""
    return v if (not norm(v) or pt.has(v)) else ""


def shape(m):
    if not m:
        return (0, 0)
    w = {len(r) for r in m}
    return (len(m), w.pop()) if len(w) == 1 else (len(m), -1)


def shape_ja(h):
    if h is None:
        return "(この読みに無い)"
    r, c = shape(h.get("masu") or [])
    s = f"{h.get('shurui')}・{r}行×{c}列" if c >= 0 else f"{h.get('shurui')}・{r}行(行ごとの欄の数がそろっていない)"
    return s + f"・見出し{h.get('midashi_gyo')}行{h.get('midashi_retsu')}列"


def ketsugo_ok(k, r, c):
    if not isinstance(k, list):
        return False
    for e in k:
        if not (isinstance(e, list) and len(e) == 4 and all(isinstance(x, int) for x in e)):
            return False
        if e[0] < 0 or e[1] < 0 or e[2] < 1 or e[3] < 1 or e[0] + e[2] > r or e[1] + e[3] > c:
            return False
    return True


def merge_list(xs):
    out, seen = [], set()
    for x in xs:
        if isinstance(x, str) and norm(x) and norm(x) not in seen:
            seen.add(norm(x)); out.append(x)
    return out


def compare_table(a, b, pt):
    """組にした2人の読みから、表の要素を作る(n は呼ぶ側が付ける)。"""
    notes = []
    ref = a if a is not None else b
    both = a is not None and b is not None
    h = {"shurui": ref.get("shurui"), "kihyo": "ai2"}

    def fld(k):
        if not both:
            return pick_one(ref.get(k, ""), pt)
        v, wk, nashi = pick(a.get(k, ""), b.get(k, ""), pt)
        if wk:
            notes.append({"shu": "ji", "ran": k, "a": a.get(k, ""), "b": b.get(k, ""), "saiyo": v})
        elif nashi:
            notes.append({"shu": "ji", "ran": k, "a": a.get(k, ""), "b": b.get(k, ""), "saiyo": ""})
        return v

    h["dai"] = fld("dai")
    h["ue_no_midashi"] = fld("ue_no_midashi")
    h["tani"] = fld("tani")
    for k in ("midashi_gyo", "midashi_retsu"):
        va = a.get(k) if a is not None else None
        vb = b.get(k) if b is not None else None
        h[k] = va if (both and va == vb and isinstance(va, int)) else None
    h["masu"], h["ketsugo"] = [], []
    ca = [c for c in (a.get("chu", []) if a else []) if isinstance(c, str)]
    cb = [c for c in (b.get("chu", []) if b else []) if isinstance(c, str)]
    if both and len(ca) == len(cb):
        chu = []
        for x, y in zip(ca, cb):
            v, wk, nashi = pick(x, y, pt)
            if wk or nashi:
                notes.append({"shu": "ji", "ran": "chu", "a": x, "b": y, "saiyo": v})
            if norm(v):
                chu.append(v)
        h["chu"] = chu
    elif both:
        notes.append({"shu": "ji", "ran": "chu", "a": " / ".join(ca), "b": " / ".join(cb), "saiyo": ""})
        h["chu"] = []
    else:
        h["chu"] = [c for c in (ca or cb) if norm(c) and pt.has(c)]
    ia, ib = (_ichi(a) if a else None), (_ichi(b) if b else None)
    if ia and ib:
        h["ichi"] = [round(min(ia[0], ib[0]), 4), round(min(ia[1], ib[1]), 4), round(max(ia[2], ib[2]), 4), round(max(ia[3], ib[3]), 4)]
    else:
        h["ichi"] = [round(x, 4) for x in (ia or ib)] if (ia or ib) else None
    for k in ("tsuzuku", "tsuzuki"):
        va = bool(a.get(k)) if a else False
        vb = bool(b.get(k)) if b else False
        h[k] = va and vb
        if both and va != vb:
            notes.append({"shu": "ji", "ran": k, "a": "true" if va else "false", "b": "true" if vb else "false", "saiyo": "false"})
    yom = []
    for who, x in (("a", a), ("b", b)):
        for y in (x.get("yomenai", []) if x else []):
            if isinstance(y, str) and YAJIRUSHI.match(y):
                notes.append({"shu": "yajirushi", "ji": y, "yomite": who})
            else:
                yom.append(y)
    h["yomenai"] = merge_list(yom)
    h["kakushin"] = [(a.get("kakushin") if a else "") or "", (b.get("kakushin") if b else "") or ""]

    # 種類と形(§14.3 の2・§14.5)
    if not both:
        h["kihyo"] = "yojin"
        notes.insert(0, {"shu": "katachi", "a": shape_ja(a), "b": shape_ja(b)})
    elif a.get("shurui") != b.get("shurui"):
        h["kihyo"] = "yojin"
        notes.insert(0, {"shu": "katachi", "a": shape_ja(a), "b": shape_ja(b)})
    else:
        ma, mb = a.get("masu") or [], b.get("masu") or []
        sa, sb = shape(ma), shape(mb)
        if h["shurui"] == "zu":
            pass
        elif h["shurui"] == "graph" and (not ma or not mb):
            pass   # 値を持たない(§14.5)
        elif sa != sb or sa[1] < 0 or sa == (0, 0):
            h["kihyo"] = "yojin"
            notes.insert(0, {"shu": "katachi", "a": shape_ja(a), "b": shape_ja(b)})
        else:
            masu = []
            for r, (ra, rb) in enumerate(zip(ma, mb)):
                row = []
                for c, (x, y) in enumerate(zip(ra, rb)):
                    v, wk, nashi = pick(x, y, pt)
                    if wk:
                        notes.append({"shu": "wakare", "gyo": r, "retsu": c, "a": x, "b": y, "saiyo": v})
                    elif nashi:
                        notes.append({"shu": "moji_nashi", "gyo": r, "retsu": c, "ji": x})
                    row.append(v)
                masu.append(row)
            h["masu"] = masu
            ka, kb = a.get("ketsugo") or [], b.get("ketsugo") or []
            ok_a, ok_b = ketsugo_ok(ka, *sa), ketsugo_ok(kb, *sb)
            if ok_a and ok_b and sorted(map(tuple, ka)) == sorted(map(tuple, kb)):
                h["ketsugo"] = sorted([list(e) for e in ka])
            else:
                h["ketsugo"] = None
                notes.append({"shu": "ketsugo", "a": ka, "b": kb})
            if any(x != y for x, y in ((a.get(k), b.get(k)) for k in ("midashi_gyo", "midashi_retsu"))):
                notes.append({"shu": "katachi", "a": shape_ja(a), "b": shape_ja(b)})
    if h["kihyo"] == "yojin":
        h["masu"], h["ketsugo"] = [], []
    h["note"] = notes
    return h


def compare_page(ra, rb, pt):
    """1ページの2人の読みから、data/hyo のページの中身(hyo・sonota)を作る。"""
    hyo = []
    for n, (a, b) in enumerate(pair_tables(ra.get("hyo", []), rb.get("hyo", [])), 1):
        t = compare_table(a, b, pt)
        hyo.append({"n": n, **{k: t[k] for k in HYO_REQ if k != "n"}})
    sonota = merge_list(list(ra.get("sonota", [])) + list(rb.get("sonota", [])))
    return hyo, sonota


def h_rule(h):
    """表の H1・H2 の理由(§14.7)。無ければ None。"""
    shu = [x["shu"] for x in h.get("note", []) if x["shu"] in H1_NOTES]
    if h["kihyo"] == "yojin" or shu:
        why = []
        if h["kihyo"] == "yojin":
            why.append("採っていない")
        c = Counter(shu)
        why += [f"{k} {c[k]}" for k in H1_NOTES if c[k]]
        return "H1 " + "・".join(why)
    if h["shurui"] == "zu" or not h["masu"]:
        return None
    k = [x or "-" for x in h.get("kakushin", [])]
    if any(x != "takai" for x in k):
        return f"H2 自信 a={k[0]} b={k[1]}"
    return None


# ---------------------------------------------------------------- 書式の検査(§14.9)

def validate(d, pid, file, page, pt):
    errs = []
    w = f"{pid}/{stem(file)}-p{page}"
    if list(d.keys()) != TOP_KEYS:
        errs.append(f"{w}: 欄の並びが {TOP_KEYS} でない: {list(d.keys())}")
    if d.get("schema") != SCHEMA or d.get("id") != pid or d.get("file") != file or d.get("page") != page:
        errs.append(f"{w}: schema・id・file・page がファイルの場所と合わない")
    if not isinstance(d.get("sonota"), list) or any(not isinstance(x, str) for x in d.get("sonota", [])):
        errs.append(f"{w}: sonota が字の並びでない")
    for i, h in enumerate(d.get("hyo") or []):
        e = f"{w} 表{i + 1}"
        if not isinstance(h, dict):
            errs.append(f"{e}: 辞書でない"); continue
        unknown = set(h) - set(HYO_KEYS)
        missing = [k for k in HYO_REQ if k not in h]
        if unknown or missing:
            errs.append(f"{e}: 知らない欄 {sorted(unknown)}・無い欄 {missing}"); continue
        if h["n"] != i + 1:
            errs.append(f"{e}: n が {h['n']}")
        if h["shurui"] not in SHURUI or h["kihyo"] not in KIHYO:
            errs.append(f"{e}: shurui か kihyo が違う")
        m = h["masu"]
        sh = shape(m)
        if not isinstance(m, list) or sh[1] < 0 or any(not isinstance(c, str) for r in m for c in r):
            errs.append(f"{e}: masu の行の欄の数がそろっていないか、字でない")
            sh = (0, 0)
        if h["kihyo"] == "yojin" and m:
            errs.append(f"{e}: yojin の表が masu を持つ")
        if h["shurui"] == "zu" and m:
            errs.append(f"{e}: zu が masu を持つ")
        if h["ketsugo"] is not None and not ketsugo_ok(h["ketsugo"], *sh):
            errs.append(f"{e}: ketsugo が masu の中に無い")
        if h["ketsugo"] and not m:
            errs.append(f"{e}: masu が無いのに ketsugo がある")
        if h["ichi"] is not None and _ichi(h) is None:
            errs.append(f"{e}: ichi が [左, 上, 右, 下] の 0〜1 でない")
        for k in ("midashi_gyo", "midashi_retsu"):
            if h[k] is not None and not isinstance(h[k], int):
                errs.append(f"{e}: {k} が整数か null でない")
        for k in ("tsuzuku", "tsuzuki"):
            if not isinstance(h[k], bool):
                errs.append(f"{e}: {k} が true・false でない")
        if "kiridashi" in h and (h["kiridashi"] is not True or h["shurui"] != "zu"):
            errs.append(f"{e}: kiridashi は zu の true だけ")
        if not (isinstance(h["kakushin"], list) and len(h["kakushin"]) == 2 and all(x in KAKUSHIN + ("",) for x in h["kakushin"])):
            errs.append(f"{e}: kakushin が [a, b] でない")
        for x in h["note"]:
            if not isinstance(x, dict) or x.get("shu") not in NOTE_KEYS or set(x) - {"shu"} != NOTE_KEYS[x["shu"]]:
                errs.append(f"{e}: note の形が違う: {x}")
            elif x["shu"] == "yajirushi":
                errs += [f"{e}: {m}" for m in check_yajirushi(x, m)]
            elif x["shu"] == "kime" and (x["ran"] not in KIME_RAN or x["ji"] not in h.get(x["ran"], [])):
                errs.append(f"{e}: kime の字が {x['ran']} に無い: {x}")
        for k in ("dai", "ue_no_midashi", "tani"):
            if not isinstance(h[k], str):
                errs.append(f"{e}: {k} が字でない")
            elif norm(h[k]) and not pt.has(h[k]):
                errs.append(f"{e}: {k}「{h[k]}」が原典の文字に無い")
        for c in h["chu"]:
            if not isinstance(c, str) or not pt.has(c):
                errs.append(f"{e}: 注「{c}」が原典の文字に無い")
        bad = [(r, c, v) for r, row in enumerate(m) for c, v in enumerate(row) if norm(v) and not pt.has(v)]
        if bad:
            errs.append(f"{e}: 原典の文字に無い欄 {len(bad)}: {bad[:3]}")
    return errs


def check_yajirushi(x, masu):
    """note の yajirushi の yomite と、hito の ji の形(§14.2)。誤りの文の並び。"""
    if x["yomite"] not in YOMITE:
        return [f"yajirushi の yomite が {x['yomite']!r}(a・b・hito のどれか)"]
    if x["yomite"] != "hito":
        return []
    m = YAJIRUSHI_HITO.match(x["ji"] if isinstance(x["ji"], str) else "")
    if not m:
        return [f"hito の yajirushi の ji が「矢印の字：<字>（<年度>から<年度>）」の形でない: {x['ji']!r}"]
    nendo = m.group(2).split("から")
    ran = {c for r in (masu or []) for c in r}
    if len(nendo) > 2 or any(not v or v not in ran for v in nendo):
        return [f"hito の yajirushi の年度の字が、表の masu の欄に無い: {x['ji']!r}"]
    return []


def load_all():
    """data/hyo/ の全部のページ [(pid, file, page, d)]。"""
    out = []
    if not HYO.exists():
        return out
    for p in sorted(HYO.glob("*/*.json")):
        m = re.fullmatch(r"(.+)-p(\d+)", p.stem)
        if not m:
            raise Stop(f"ファイルの名前が <ファイル名>-p<ページ>.json でない: {p.relative_to(ROOT)}")
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append((p.parent.name, m.group(1) + ".pdf", int(m.group(2)), d))
    return out


# ---------------------------------------------------------------- 台帳(§14.7)

def masu_hash(m):
    return hashlib.sha256(json.dumps(m, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()[:16] if m else ""


def ran_count(h):
    return sum(len(r) for r in h["masu"])


def ledger_rows(pid, pages):
    """計画の台帳の行(人の確認の印は、決まりで決まる値。人の行は呼ぶ側で残す)。pages は [(file, page, d)]。"""
    rows = []
    for file, page, d in sorted(pages, key=lambda x: (x[0], x[1])):
        for h in d["hyo"]:
            r, c = shape(h["masu"])
            r_ = {"tab": "hyo", "block_no": f"{stem(file)}-p{page}#{h['n']}", "btype": f"hyo.{h['shurui']}",
                  "block_label": (h["dai"] or h["ue_no_midashi"]).replace("\t", " ").replace("\n", " "),
                  "label": f"{r}行×{c}列" if h["masu"] else "欄なし", "value": masu_hash(h["masu"]),
                  "unit": h["tani"].replace("\t", " ").replace("\n", " "), "source": f"{file} p.{page}"}
            raw = "\x1f".join(r_[k] for k in ("tab", "block_no", "btype", "block_label", "label", "value", "unit", "source"))
            r_["key"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
            r_["_h"], r_["_file"] = h, file
            rows.append(r_)
    # H4: 資料(file)ごとに、H1・H2 でない ai2 の値のある表から、欄の数が最も多い表(同じなら key の小さい表)
    h4 = set()
    byfile = defaultdict(list)
    for r_ in rows:
        h = r_["_h"]
        if h["kihyo"] == "ai2" and h["masu"] and h_rule(h) is None:
            byfile[r_["_file"]].append(r_)
    for lst in byfile.values():
        for r_ in sorted(lst, key=lambda x: (-ran_count(x["_h"]), x["key"]))[:H4_KAZU]:
            h4.add(r_["key"])
    for r_ in rows:
        h = r_["_h"]
        why = h_rule(h)
        if why:
            r_.update(checked="", reviewer="", note=FOCUS + why)
        elif r_["key"] in h4:
            r_.update(checked="✓", reviewer="auto:ai", note=f"{FOCUS}H4 欄 {ran_count(h)}")
        else:
            r_.update(checked="✓", reviewer="auto:ai", note=LEDGER_NOTE)
    return rows


def read_ledger(pid):
    path = LEDGER_DIR / f"{pid}.tsv"
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].split("\t") != LEDGER_HEAD:
        raise Stop(f"台帳 {path.relative_to(ROOT)} の見出しが違う")
    return [dict(zip(LEDGER_HEAD, line.split("\t"))) for line in lines[2:] if line]


def is_hito(o):
    return bool(o and o.get("reviewer") and not o["reviewer"].startswith("auto:"))


def write_ledger(pid, pages, date):
    old = {o["key"]: o for o in (read_ledger(pid) or [])}
    out = ["\t".join(LEDGER_HEAD), LEDGER_COMMENT]
    for r_ in ledger_rows(pid, pages):
        o = old.get(r_["key"])
        if is_hito(o):
            r_.update(checked=o["checked"], reviewer=o["reviewer"], date=o["date"], note=o["note"])
        elif o and (o["checked"], o["reviewer"], o["note"]) == (r_["checked"], r_["reviewer"], r_["note"]):
            r_["date"] = o["date"]
        else:
            r_["date"] = date
        out.append("\t".join(r_[c] for c in LEDGER_HEAD))
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    (LEDGER_DIR / f"{pid}.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")


def check_ledger(pid, pages):
    have = read_ledger(pid)
    want = ledger_rows(pid, pages)
    if have is None:
        return [f"台帳 data/audit_log/hyo/{pid}.tsv が無い(表 {len(want)})"] if want else []
    errs = []
    hk = [o["key"] for o in have]
    wk = {r_["key"]: r_ for r_ in want}
    if len(hk) != len(set(hk)) or set(hk) != set(wk):
        errs.append(f"{pid}: 台帳の行と表が合わない(台帳 {len(hk)} 行、表 {len(wk)}。台帳だけ {len(set(hk) - set(wk))}、"
                    f"表だけ {len(set(wk) - set(hk))})")
        return errs
    for o in have:
        r_ = wk[o["key"]]
        h = r_["_h"]
        if is_hito(o):
            if h["kihyo"] != "hito":
                errs.append(f"{pid} {o['block_no']}: 台帳は人の確認があるのに kihyo が {h['kihyo']}")
        else:
            if h["kihyo"] == "hito":
                errs.append(f"{pid} {o['block_no']}: kihyo が hito なのに台帳に人の確認が無い")
            elif (o["checked"], o["reviewer"], o["note"]) != (r_["checked"], r_["reviewer"], r_["note"]):
                errs.append(f"{pid} {o['block_no']}: 台帳の印が決まり(§14.7)と違う: {o['note']!r} / {r_['note']!r}")
    return errs


# ---------------------------------------------------------------- 取り込み

def find_yomi(folder):
    found = defaultdict(list)
    for p in Path(folder).rglob("*.json"):
        found[p.stem].append(p)
    dup = {k: v for k, v in found.items() if len(v) > 1}
    if dup:
        raise Stop(f"{folder}: 同じページの読みが2つ以上ある: {sorted(dup)[:5]}")
    return {k: v[0] for k, v in found.items()}


def keep_hito(new_hyo, old):
    """前のファイルの hito の表を残す(n が同じ位置に)。hito でない表の、yomite が hito の yajirushi(依頼者が確かめた
    矢印の読み)は、取り込み直した同じ n の表の note の終わりに残す(§14.6)。"""
    if not old:
        return new_hyo
    oh = {h["n"]: h for h in old.get("hyo", []) if h.get("kihyo") == "hito"}
    oy = {h["n"]: [x for x in h.get("note", []) if x.get("shu") == "yajirushi" and x.get("yomite") == "hito"]
          for h in old.get("hyo", []) if h.get("kihyo") != "hito"}
    oy = {n: v for n, v in oy.items() if v}
    if not oh and not oy:
        return new_hyo
    top = max(list(oh) + list(oy))
    if top > len(new_hyo):
        raise Stop(f"{old['id']}/{old['file']} p.{old['page']}: 人の確認の表か矢印の読みの番号 {top} が、取り込み直した表の数を超える")
    out = []
    for h in new_hyo:
        if h["n"] in oh:
            out.append(oh[h["n"]])
            continue
        if h["n"] in oy:
            h = {**h, "note": [x for x in h["note"] if not (x["shu"] == "yajirushi" and x["yomite"] == "hito")] + oy[h["n"]]}
        out.append(h)
    return out


def read_kime(path=None):
    """決めた扱いの表(§14.10)の行 [dict]。無ければ []。形が違えば止まる。"""
    path = path or KIME_TSV
    if not path.exists():
        return []
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    if not lines or lines[0].split("\t") != KIME_HEAD:
        raise Stop(f"{path.relative_to(ROOT)}: 見出しの行が {KIME_HEAD} でない")
    out, errs = [], []
    for i, l in enumerate(lines[1:], 2):
        v = l.split("\t")
        if len(v) != len(KIME_HEAD):
            errs.append(f"{i}行め: 列の数が {len(v)}"); continue
        x = dict(zip(KIME_HEAD, v))
        if not x["n"].isdigit() or x["ran"] not in KIME_RAN or not norm(x["ji"]) or not x["kimeta"] \
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", x["hi"]) or not x["konkyo"]:
            errs.append(f"{i}行め: n・ran・ji・kimeta・hi・konkyo のどれかが違う: {l}"); continue
        try:
            parse_key(x["key"])
        except Exception:
            errs.append(f"{i}行め: key がページのキーでない: {x['key']}"); continue
        x["n"] = int(x["n"])
        out.append(x)
    if errs:
        raise Stop(f"{path.relative_to(ROOT)}:\n  " + "\n  ".join(errs))
    return out


def apply_kime(hyo, key, ra, rb, pt, kime):
    """決めた扱いの表の行を、取り込んだ表に当てる(§14.10)。hito の表には当てない。"""
    rows = [x for x in kime if x["key"] == key]
    if not rows:
        return hyo
    ta, tb = ra.get("hyo") or [], rb.get("hyo") or []
    for x in rows:
        w = f"{key} 表{x['n']}"
        if x["n"] > len(hyo):
            raise Stop(f"決めた扱いの表: {w} が無い")
        h = hyo[x["n"] - 1]
        if h["kihyo"] == "hito":
            continue
        if len(ta) != len(hyo) or len(tb) != len(hyo):
            raise Stop(f"決めた扱いの表: {w} のページは、表の数が2人で違うので当てない")
        yomi = [str(y) for t in (ta[x["n"] - 1], tb[x["n"] - 1]) for k in ("chu", "yomenai") for y in (t.get(k) or [])]
        if not any(nospace(x["ji"]) in nospace(y) for y in yomi):
            raise Stop(f"決めた扱いの表: {w} の字「{x['ji']}」が、読み手のその表の chu・yomenai に無い")
        if not pt.has(x["ji"]):
            raise Stop(f"決めた扱いの表: {w} の字「{x['ji']}」が、そのページの原典の文字に無い")
        if x["ji"] not in h[x["ran"]]:
            h[x["ran"]] = h[x["ran"]] + [x["ji"]]
        h["note"] = [n for n in h["note"] if not (n["shu"] == "kime" and n["ran"] == x["ran"] and n["ji"] == x["ji"])] \
            + [{"shu": "kime", "ran": x["ran"], "ji": x["ji"]}]
    return hyo


def check_kime(alld, kime):
    """決めた扱いの表と data/hyo/ の表の対応(§14.9)。誤りの文の並び。"""
    errs = []
    tbl = {}
    for pid, file, page, d in alld:
        for h in d["hyo"]:
            tbl[(page_key(pid, file, page), h["n"])] = h
    want = set()
    for x in kime:
        h = tbl.get((x["key"], x["n"]))
        w = f"決めた扱いの表 {x['key']} 表{x['n']}"
        if h is None:
            errs.append(f"{w}: 当たる表が無い"); continue
        if h["kihyo"] == "hito":
            continue
        want.add((x["key"], x["n"], x["ran"], x["ji"]))
        if x["ji"] not in h.get(x["ran"], []):
            errs.append(f"{w}: {x['ran']} に「{x['ji']}」が無い")
        if not any(n["shu"] == "kime" and n["ran"] == x["ran"] and n["ji"] == x["ji"] for n in h["note"]):
            errs.append(f"{w}: note に kime が無い")
    for (k, n), h in tbl.items():
        for nt in h["note"]:
            if nt["shu"] == "kime" and (k, n, nt["ran"], nt["ji"]) not in want:
                errs.append(f"{k} 表{n}: note の kime に当たる行が決めた扱いの表に無い")
    return errs


def dump(d):
    return json.dumps(d, ensure_ascii=False, indent=1) + "\n"


def cmd_torikomi(adir, bdir, yomi, date):
    rows = read_pages_tsv()
    want = {page_key(r["id"], r["file"], r["page"]): r for r in rows}
    fa, fb = find_yomi(adir), find_yomi(bdir)
    keys = sorted(set(fa) & set(fb))
    if not keys:
        raise Stop("両方の読みがそろったページが無い")
    outside = [k for k in keys if k not in want]
    if outside:
        raise Stop(f"pages.tsv に無いページの読み {len(outside)}: {outside[:5]}")
    errs, loaded = [], {}
    for k in keys:
        ra = json.loads(fa[k].read_text(encoding="utf-8"))
        rb = json.loads(fb[k].read_text(encoding="utf-8"))
        errs += check_yomi(ra, k) + [e + "(b)" for e in check_yomi(rb, k)]
        loaded[k] = (ra, rb)
    if errs:
        raise Stop("読み手の出力の形が違う(直さずに止める):\n  " + "\n  ".join(errs[:30]))
    kime = read_kime()
    touched = set()
    wk_rows = []
    for k in keys:
        pid, file, page = parse_key(k)
        pt = page_text(pid, file, page)
        hyo, sonota = compare_page(*loaded[k], pt)
        path = hyo_path(pid, file, page)
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        hyo = keep_hito(hyo, old)
        hyo = apply_kime(hyo, k, *loaded[k], pt, kime)
        d = {"schema": SCHEMA, "id": pid, "file": file, "page": page, "hyo": hyo, "sonota": sonota}
        errs = validate(d, pid, file, page, pt)
        if errs:
            raise Stop("取り込んだ結果が §14 の形にならない(道具の誤り):\n  " + "\n  ".join(errs[:20]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump(d), encoding="utf-8")
        touched.add(pid)
    all_pages = defaultdict(list)
    for pid, file, page, d in load_all():   # 分かれた所の一覧は、data/hyo の全部のページから作る
        all_pages[pid].append((file, page, d))
        for h in d["hyo"]:
            for x in h["note"]:
                wk_rows.append([page_key(pid, file, page), str(h["n"]), h["shurui"], h["kihyo"], x["shu"],
                                *[json.dumps(x.get(f), ensure_ascii=False) if not isinstance(x.get(f), str) else x.get(f)
                                  for f in ("gyo", "retsu", "ran", "a", "b", "saiyo", "ji", "yomite")]])
    for pid in sorted(touched):
        write_ledger(pid, all_pages[pid], date)
    yomi.mkdir(parents=True, exist_ok=True)
    head = ["key", "n", "shurui", "kihyo", "shu", "gyo", "retsu", "ran", "a", "b", "saiyo", "ji", "yomite"]
    clean = lambda v: ("" if v in (None, "null") else str(v)).replace("\t", " ").replace("\n", " ")
    (yomi / "wakare.tsv").write_text("\n".join(["\t".join(head)] + ["\t".join(clean(v) for v in r) for r in wk_rows]) + "\n",
                                     encoding="utf-8")
    print(f"取り込んだページ {len(keys)}(計画 {len(touched)})。a だけ {len(set(fa) - set(fb))}、b だけ {len(set(fb) - set(fa))}。"
          f"分かれた所の一覧 {yomi / 'wakare.tsv'}({len(wk_rows)} 行)")
    return 0


# ---------------------------------------------------------------- 検査・一覧

def cmd_kensa():
    errs = []
    if not PAGES_TSV.exists() and not load_all():
        print("資料の表の検査: data/hyo/pages.tsv も資料の表も無い")
        return 0
    rows = read_pages_tsv()
    errs += check_pages_rows(rows, load_index())
    want = {page_key(r["id"], r["file"], r["page"]) for r in rows}
    pages = defaultdict(list)
    alld = load_all()
    for pid, file, page, d in alld:
        if page_key(pid, file, page) not in want:
            errs.append(f"{pid}/{stem(file)}-p{page}: pages.tsv に無いページ")
            continue
        try:
            pt = page_text(pid, file, page)
        except Stop as e:
            errs.append(str(e)); continue
        errs += validate(d, pid, file, page, pt)
        pages[pid].append((file, page, d))
    for pid in sorted(set(pages) | {p.stem for p in LEDGER_DIR.glob("*.tsv")}):
        errs += check_ledger(pid, pages.get(pid, []))
    try:
        errs += check_kime(alld, read_kime())
    except Stop as e:
        errs.append(str(e))
    # 画像は表の要素に当たる(§14.8)
    elems = {}
    for pid, file, page, d in alld:
        for h in d["hyo"]:
            elems[f"{pid}/{stem(file)}-p{page}-{h['n']}"] = h
    for p in sorted(GAZO.glob("*/*.png")) if GAZO.exists() else []:
        h = elems.get(f"{p.parent.name}/{p.stem}")
        if h is None:
            errs.append(f"画像 {p.relative_to(ROOT)} に当たる表が無い")
        elif not ((h["shurui"] in ("hyo", "graph") or h.get("kiridashi")) and h["ichi"]):
            errs.append(f"画像 {p.relative_to(ROOT)} は切り出さない表(zu か ichi が無い)")
    if errs:
        print(f"資料の表の検査: 誤り {len(errs)}")
        for e in errs[:60]:
            print("  " + e)
        return 1
    nh = sum(len(d["hyo"]) for *_, d in alld)
    print(f"資料の表の検査: 誤り 0(pages.tsv {len(rows)} ページ、data/hyo {len(alld)} ページ、表とグラフと図 {nh})")
    return 0


def ichiran_rows():
    led = {}
    for p in LEDGER_DIR.glob("*.tsv") if LEDGER_DIR.exists() else []:
        for o in read_ledger(p.stem):
            led[(p.stem, o["block_no"])] = o
    agg = defaultdict(Counter)
    for pid, file, page, d in load_all():
        c = agg[(pid, file)]
        c["pages"] += 1
        for h in d["hyo"]:
            c[h["shurui"]] += 1
            shu = Counter(x["shu"] for x in h["note"])
            if h["masu"]:
                c["atai_ari"] += 1
                if not shu["wakare"] and not shu["moji_nashi"]:
                    c["zenbu_icchi"] += 1
            c["wakare_ran"] += shu["wakare"]
            c["moji_nashi_ran"] += shu["moji_nashi"]
            if h["kihyo"] == "yojin":
                c["yojin"] += 1
            o = led.get((pid, f"{stem(file)}-p{page}#{h['n']}"))
            if o and o["note"].startswith(FOCUS):
                c[o["note"][len(FOCUS):len(FOCUS) + 2].lower()] += 1
    return [[pid, file] + [str(agg[(pid, file)][k]) for k in ICHIRAN_HEAD[2:]] for pid, file in sorted(agg)]


def cmd_ichiran():
    rows = ichiran_rows()
    BUILD.mkdir(parents=True, exist_ok=True)
    tot = ["(計)", ""] + [str(sum(int(r[i]) for r in rows)) for i in range(2, len(ICHIRAN_HEAD))]
    (BUILD / "ichiran.tsv").write_text("\n".join("\t".join(r) for r in [ICHIRAN_HEAD] + rows + [tot]) + "\n", encoding="utf-8")
    print("\t".join(ICHIRAN_HEAD))
    print("\t".join(tot))
    return 0


# ---------------------------------------------------------------- 材料(§14.6)

SHIJI = """# 読み手への指示：計画のページの画像から、表を起こす

あなたは読み手です。別の読み手が、同じページを、あなたとは別に読みます。相手の結果は見られません。相談もしません。ほかの人の結果を探さないでください（{yomi}/out/ の a/ と b/ のうち、自分の出力先でないほうを開かない）。

## 材料（読むだけ）

- ページの画像：{yomi}/gazo/<キー>.png（キーは、束のファイル {yomi}/taba-TT.txt の1行に1つ）。Read で画像を見る
- そのページからプログラムが取り出した文字：{yomi}/moji/<キー>.text.txt（並びが表の形に近いもの）と <キー>.text_raw.txt（PDF の中の順）。字（漢字、数、記号の全角と半角）は、ここから写す。行と列の形は、画像で決める
- ほかの資料、インターネット、自分の知識で、値を補わない

## 起こすもの

ページにある表とグラフを、上から順に全部。1つにつき、次の JSON の要素を1つ。

```
{
 "shurui": "hyo" か "graph" か "zu"（工程の図、地図、写真など。値を起こさない）,
 "dai": 題（ページにある字のまま。無ければ ""）,
 "tani": 単位の字（「（単位：人）」など。無ければ ""）,
 "midashi_gyo": 見出しの行の数（列の見出しが2段なら 2）,
 "midashi_retsu": 見出しの列の数（行の見出しの列。まとまりの列と項目の列があれば 2）,
 "masu": 行の並び。1行は、欄の字の並び。全部の行で、欄の数を同じにする。
         結合した欄は、左上の欄に字を書き、残りの欄は "" にする。
         空欄は ""。「－」「―」「-」などの記号が書いてある欄は、その記号を書く,
 "ketsugo": 結合した欄の並び。1つは [行, 列, 行の数, 列の数]（0 から数える）,
 "chu": 表の下の注の字（あれば。並び）。表の上や右上にある時点の字（「（令和７年４月１日現在）」など）も、ここに入れる,
 "yomenai": 読めなかった欄や、決められなかった所の説明（並び。無ければ []）,
 "kakushin": "takai" か "chu" か "hikui"（行と列の形と値に、どれだけ自信があるか）
}
```

- 字は、ページの字のまま。言い換えない、単位をそろえない、計算しない、数の桁区切りや全角・半角を変えない（取り出した文字のファイルの字に合わせる）
- 欄の中で改行している字は、改行を除いてつなぐ（つなぐと意味が変わるときは空白を1つ入れる）
- 色（欄の塗り）は起こさない
- グラフ（"graph"）：グラフの中に数が書いてあり、どの系列・どの項目の数かが画像で決まるときだけ、系列を行、項目を列にした "masu" を書く。決まらないとき、目盛りから読むしかないときは、"masu" を [] にし、"yomenai" に理由を書く。目盛りから値を見積もらない
- 表か文か迷うもの（箇条書きを枠で囲んだだけのもの）は、起こさずに、最後の "sonota" に1行で書く
- 画像で読めない字、取り出した文字のファイルに無い字、行と列のどちらか決められない値は、推測で埋めず、"yomenai" に書く

## 出力

ページごとに1つのファイル：{出力先}/<キー>.json。中身は

```
{"page": "<キー>", "hyo": [ …上の要素の並び… ], "sonota": [ …1行の説明の並び… ]}
```

束の全部のページを書く。表もグラフも無いページは "hyo": []。最後に、ページごとに、起こした表とグラフの数、自信が "takai" でないものと理由を、短く報告する。ファイルを書く場所は {出力先} だけ。

## 追加の決まり（試しの結果から）

- "ichi"：表やグラフの、ページの画像の中のおよその位置を、[左, 上, 右, 下] の割合（0〜1。ページの左上が 0,0）で書く。題と注を含める
- 工程の表の矢印：矢印だけの欄は "" にする。矢印の中や上に字がある場合、その字は、どの欄にも書かず、"yomenai" に「矢印の字：…（○年度から○年度のあたり）」と書く
- 斜線の欄は "" にし、"yomenai" に「斜線の欄：行○列○」と書く
- 表に題が無いときは、"dai" は "" にする（上の見出しの字を題にしない。代わりに "ue_no_midashi" に、すぐ上の見出しの字を書く）
- 表がページの下で切れていて、次のページに続くようなら、"tsuzuku": true を足す。前のページからの続きのようなら "tsuzuki": true
- 1つのページに時間をかけすぎない。大きすぎて読み切れない表（欄が 1,500 を超える）は、"masu" を [] にして "yomenai" に理由を書く
- 最後の報告は5行以内（ページの数、表とグラフの数、自信が takai でないものの数）
"""


def cmd_zairyo(pages_tsv, yomi):
    rows = read_pages_tsv(Path(pages_tsv))
    index = load_index()
    errs = check_pages_rows(rows, index)
    if errs:
        raise Stop("\n".join(errs))
    sha = {(r["id"], r["file"]): r["sha256"] for r in index}
    yomi.mkdir(parents=True, exist_ok=True)
    (yomi / "moji").mkdir(exist_ok=True)
    keys = [page_key(r["id"], r["file"], r["page"]) for r in rows]
    (yomi / "pages.txt").write_text("\n".join(f"{r['id']}/{stem(r['file'])}/{r['page']}" for r in rows) + "\n", encoding="utf-8")
    for r, k in zip(rows, keys):
        t1, t2 = page_texts(r["id"], r["file"])
        for suf, t in (("text", t1), ("text_raw", t2)):
            p = yomi / "moji" / f"{k}.{suf}.txt"
            if not p.exists() or p.read_text(encoding="utf-8") != t[r["page"] - 1]:
                p.write_text(t[r["page"] - 1], encoding="utf-8")
    # 束: 前の束は残し、まだ束に入っていない・取り込んでいないページを新しい束にする
    old = {}
    for p in sorted(yomi.glob("taba-*.txt")):
        for k in p.read_text(encoding="utf-8").split():
            old[k] = p.stem[5:]
    done = {page_key(pid, file, page) for pid, file, page, _ in load_all()}
    new = sorted(k for k in keys if k not in old and k not in done)
    start = max([int(t) for t in old.values()] + [0]) + 1
    made = []
    for i in range(0, len(new), TABA_SIZE):
        t = f"{start + i // TABA_SIZE:02d}"
        (yomi / f"taba-{t}.txt").write_text("\n".join(new[i:i + TABA_SIZE]) + "\n", encoding="utf-8")
        made.append(t)
    (yomi / "shiji-yomite.md").write_text(SHIJI.replace("{yomi}", str(yomi)), encoding="utf-8")
    sh = ["set -e", "# ページの画像を作る(原典の PDF のある PC で動かす。PLAN_SCHEMA §14.6)",
          'SRC=${1:-$HOME/mnt/sources_raw}; O=${2:-$HOME/mnt/Downloads/hyo-gazo}; mkdir -p "$O"; cd "$SRC"']
    for (pid, file) in sorted({(r["id"], r["file"]) for r in rows}):
        sh.append(f'[ "$(shasum -a 256 {pid}/{file} | cut -d" " -f1)" = "{sha[(pid, file)]}" ] || {{ echo "NG sha256 {pid}/{file}"; exit 1; }}')
    for r, k in zip(rows, keys):
        sh.append(f'[ -f "$O/{k}.png" ] || pdftoppm -r 130 -png -f {r["page"]} -l {r["page"]} -singlefile {r["id"]}/{r["file"]} '
                  f'"$O/{k}" 2>/dev/null || echo NG {r["id"]}/{stem(r["file"])}/{r["page"]}')
    (yomi / "render.sh").write_text("\n".join(sh) + "\n", encoding="utf-8")
    print(f"材料: {yomi}(ページ {len(rows)}、新しい束 {len(made)}: {' '.join(made) or 'なし'}、"
          f"前の束に入ったページ {len([k for k in keys if k in old])}、取り込み済み {len([k for k in keys if k in done])})")
    return 0


# ---------------------------------------------------------------- 画像(§14.8)

def cmd_gazo(folder):
    try:
        from PIL import Image
    except ImportError:
        raise Stop("Pillow が要る(python3 -m pip install Pillow)。切り出しは、Pillow のある PC で行う")
    folder = Path(folder)
    made, nashi, ooki = 0, [], []
    for pid, file, page, d in load_all():
        k = page_key(pid, file, page)
        src = folder / f"{k}.png"
        targets = [h for h in d["hyo"] if (h["shurui"] in ("hyo", "graph") or h.get("kiridashi")) and h["ichi"]]
        if not targets:
            continue
        if not src.exists():
            nashi.append(k); continue
        im = Image.open(src).convert("RGB")
        W, H = im.size
        for h in targets:
            l, t, r, b = h["ichi"]
            box = (max(0, math.floor((l - MARGIN) * W)), max(0, math.floor((t - MARGIN) * H)),
                   min(W, math.ceil((r + MARGIN) * W)), min(H, math.ceil((b + MARGIN) * H)))
            c = im.crop(box)
            if c.width > GAZO_MAX_W:
                c = c.resize((GAZO_MAX_W, round(c.height * GAZO_MAX_W / c.width)))
            out = GAZO / pid / f"{stem(file)}-p{page}-{h['n']}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            c.save(out, optimize=True)
            if out.stat().st_size > GAZO_MAX_BYTES:
                c.quantize(colors=64).save(out, optimize=True)
            if out.stat().st_size > GAZO_MAX_BYTES:
                ooki.append(f"{out.relative_to(ROOT)} {out.stat().st_size // 1024}KB")
            made += 1
    print(f"切り出した画像 {made}。ページの画像が無い {len(nashi)}: {nashi[:5]}。150KB を超える {len(ooki)}: {ooki[:5]}")
    return 0 if not nashi else 1


# ---------------------------------------------------------------- 計画の JSON の table ブロックとの比較

def nums(v):
    if isinstance(v, dict):
        v = v.get("v")
    if isinstance(v, bool) or v is None:
        return []
    if isinstance(v, (int, float)):
        s = [repr(abs(v))]
    else:
        s = re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", str(v)).replace(",", ""))
    out = []
    for x in s:
        try:
            q = Decimal(x).normalize()
        except InvalidOperation:
            continue
        out.append(format(q, "f"))
    return out


def cmd_hikaku(yomi):
    pages = defaultdict(list)
    for pid, file, page, d in load_all():
        for h in d["hyo"]:
            if h["masu"]:
                pages[(pid, file, page)].append(h)
    sys.path.insert(0, str(ROOT / "tools"))
    import pdf_pages
    out, stats = [], Counter()
    for pid in sorted({k[0] for k in load_all_keys()}):
        pj = PLANS / f"{pid}.json"
        lp = AUDIT_LOG / f"{pid}.tsv"
        if not pj.exists() or not lp.exists():
            continue
        plan = json.loads(pj.read_text(encoding="utf-8"))
        srcs = {s["id"]: s for s in plan.get("sources", [])}
        led = defaultdict(list)
        for line in lp.read_text(encoding="utf-8").splitlines()[2:]:
            c = line.split("\t")
            if len(c) >= 10:
                led[(c[1], c[2])].append(c)
        for tab in plan.get("tabs", []):
            for bi, b in enumerate(tab.get("blocks", [])):
                if b.get("type") != "table" or not b.get("source"):
                    continue
                sid = b["source"].split()[0]
                s = srcs.get(sid)
                if not s:
                    continue
                pp = [pdf_pages.pdf_page(p, s.get("pdf_page_offset", 0), s.get("pdf_page_offsets")) for p in pdf_pages.page_list(b["source"])]
                hs = [h for p in pp if p for h in pages.get((pid, f"{sid}.pdf", p), [])]
                have = {(k[0], k[1], k[2]) for k in load_all_keys()}
                inn = [p for p in pp if p and (pid, f"{sid}.pdf", p) in have]
                if not inn:
                    continue
                if len(inn) != len(pp):
                    stats["出典のページの一部だけが資料の表にある"] += 1
                    continue
                rows = led.get((tab["id"], str(bi)), [])
                if not rows or any(r[9] != "✓" for r in rows):
                    stats["照合済みでない"] += 1
                    continue
                bn = [x for c in b.get("head", []) for x in nums(c)] + [x for r in b.get("rows", []) for c in r for x in nums(c)]
                if not bn:
                    stats["数の無いブロック"] += 1
                    continue
                hn = Counter(x for h in hs for r in h["masu"] for c in r for x in nums(c))
                miss = [x for x in bn if x not in hn]
                where = f"{pid} {tab['id']}#{bi} {b['source']}(PDF p.{','.join(str(p) for p in pp)})"
                if not hs:
                    stats["同じページに値を持つ資料の表が無い"] += 1
                    out.append([where, "資料の表なし", str(len(bn)), "", b.get("title", "")])
                elif miss:
                    # 欄を空にした所(分かれた欄・原典の文字に無い欄)の2人の字に出る数か
                    ns = Counter(x for h in hs for n in h["note"] if n["shu"] in ("wakare", "moji_nashi")
                                 for f in ("a", "b", "ji") for x in nums(n.get(f, "")))
                    kind = "合わない(空にした欄の字に出る数だけ)" if all(x in ns for x in miss) else "合わない"
                    stats[kind] += 1
                    out.append([where, kind, str(len(bn)), " ".join(miss[:20]), b.get("title", "")])
                else:
                    stats["合う"] += 1
    yomi.mkdir(parents=True, exist_ok=True)
    (yomi / "hikaku.tsv").write_text("\n".join("\t".join(r) for r in [["block", "kekka", "block_no_kazu", "shiryo_ni_nai_kazu", "title"]] + out) + "\n",
                                     encoding="utf-8")
    print("比べた table ブロック: " + "、".join(f"{k} {v}" for k, v in stats.items()) + f"。一覧 {yomi / 'hikaku.tsv'}")
    return 0


_KEYS = None


def load_all_keys():
    global _KEYS
    if _KEYS is None:
        _KEYS = [(pid, file, page) for pid, file, page, _ in load_all()]
    return _KEYS


# ---------------------------------------------------------------- 道具の検査

def selftest():
    ng, kazu = [], [0]

    def ok(cond, what):
        kazu[0] += 1
        if not cond:
            ng.append(what)

    text = "表の題\n（単位：人）\n区分 R5 R6\n利用人数 121 119\n合計 254 250\n注：各年度4月1日\n５強\n"
    pt = PageText(text, text)
    base = {"shurui": "hyo", "dai": "表の題", "tani": "（単位：人）", "midashi_gyo": 1, "midashi_retsu": 1,
            "masu": [["区分", "R5", "R6"], ["利用人数", "121", "119"], ["合計", "254", "250"]],
            "ketsugo": [], "chu": ["注：各年度4月1日"], "yomenai": [], "kakushin": "takai", "ichi": [0.1, 0.1, 0.9, 0.4]}
    cp = lambda: json.loads(json.dumps(base))
    # 1 同じ読み → 採る
    h = compare_table(cp(), cp(), pt)
    ok(h["kihyo"] == "ai2" and h["masu"] == base["masu"] and h["note"] == [] and h_rule(h) is None, "1 同じ読みを採る")
    # 2 字の違う欄で、b だけが原典の文字にある → b を採り、分かれたと記録
    a = cp(); a["masu"][1][1] = "112"
    h = compare_table(a, cp(), pt)
    ok(h["masu"][1][1] == "121" and h["note"][0]["shu"] == "wakare" and h["note"][0]["saiyo"] == "121"
       and h_rule(h).startswith("H1"), "2 原典の文字にあるほうを採る")
    # 3 両方とも原典の文字にある → 空にする
    a = cp(); a["masu"][1][1] = "119"
    h = compare_table(a, cp(), pt)
    ok(h["masu"][1][1] == "" and h["note"][0]["saiyo"] == "", "3 両方あれば空")
    # 3b 一方だけが空(結合した欄の字を置いた位置が分かれた) → 両方とも空
    a, b = cp(), cp(); a["masu"][1][1] = ""; b["masu"][1][2] = ""
    h = compare_table(a, b, pt)
    ok(h["masu"][1][1] == "" and h["masu"][1][2] == "" and len(h["note"]) == 2, "3b 一方だけが空")
    # 4 行と列の数が違う → 採らない
    a = cp(); a["masu"] = a["masu"][:2]
    h = compare_table(a, cp(), pt)
    ok(h["kihyo"] == "yojin" and h["masu"] == [] and h["note"][0]["shu"] == "katachi", "4 形が違えば採らない")
    # 5 種類が違う → 採らない
    a = cp(); a["shurui"] = "graph"
    ok(compare_table(a, cp(), pt)["kihyo"] == "yojin", "5 種類が違えば採らない")
    # 6 2人が同じでも原典の文字に無い欄 → 空にして記録
    a, b = cp(), cp(); a["masu"][2][2] = b["masu"][2][2] = "999"
    h = compare_table(a, b, pt)
    ok(h["masu"][2][2] == "" and h["note"][0]["shu"] == "moji_nashi", "6 原典の文字に無い欄")
    # 7 結合が違う → 値は採り、結合は null
    a = cp(); a["ketsugo"] = [[0, 0, 1, 2]]
    h = compare_table(a, cp(), pt)
    ok(h["kihyo"] == "ai2" and h["ketsugo"] is None and h["masu"] == base["masu"] and h["note"][0]["shu"] == "ketsugo", "7 結合が違う")
    ok(h_rule(h) is None, "7 結合だけが違う表は H1 にしない")
    # 8 グラフで一方が masu を書かない → 値を持たず、人の確認に回さない
    a, b = cp(), cp(); a["shurui"] = b["shurui"] = "graph"; b["masu"] = []
    h = compare_table(a, b, pt)
    ok(h["kihyo"] == "ai2" and h["masu"] == [] and h_rule(h) is None, "8 グラフの値を持たない")
    # 9 矢印の字は note に
    a = cp(); a["yomenai"] = ["矢印の字：実施（R5年度から R6年度のあたり）", "斜線の欄：行1列2"]
    h = compare_table(a, cp(), pt)
    ok(h["yomenai"] == ["斜線の欄：行1列2"] and any(x["shu"] == "yajirushi" for x in h["note"]), "9 矢印の字")
    # 10 全角半角だけが違う → 原典の文字にそのまま出ている字
    a, b = cp(), cp(); a["masu"][2][0] = "合計"; b["masu"][1][1] = "１２１"
    h = compare_table(a, b, pt)
    ok(h["masu"][1][1] == "121" and h["note"] == [], "10 全角半角")
    # 11 表の数が違う → 位置で組にし、一方にだけある表は採らない
    z = {"shurui": "zu", "dai": "", "masu": [], "ichi": [0.1, 0.5, 0.9, 0.9], "kakushin": "takai"}
    hy, _ = compare_page({"hyo": [cp(), z]}, {"hyo": [cp()]}, pt)
    ok(len(hy) == 2 and hy[0]["kihyo"] == "ai2" and hy[1]["kihyo"] == "yojin" and [x["n"] for x in hy] == [1, 2], "11 表の数が違う")
    # 12 自信が takai でない → H2
    a = cp(); a["kakushin"] = "chu"
    ok((h_rule(compare_table(a, cp(), pt)) or "").startswith("H2"), "12 H2")
    # 13 題が分かれ、片方だけ原典の文字にある
    a = cp(); a["dai"] = "表の題名"
    h = compare_table(a, cp(), pt)
    ok(h["dai"] == "表の題" and h["note"][0]["shu"] == "ji", "13 題")
    # 14 検査: 作った結果は §14 の形を通り、壊した結果は止まる
    hy, so = compare_page({"hyo": [cp()]}, {"hyo": [cp()]}, pt)
    d = {"schema": 1, "id": "x", "file": "f.pdf", "page": 1, "hyo": hy, "sonota": so}
    ok(validate(d, "x", "f.pdf", 1, pt) == [], "14 検査を通る")
    d2 = json.loads(json.dumps(d)); d2["hyo"][0]["masu"][0][0] = "無い字"
    ok(validate(d2, "x", "f.pdf", 1, pt) != [], "14 原典の文字に無い字で止まる")
    d3 = json.loads(json.dumps(d)); d3["hyo"][0]["masu"][1].append("")
    ok(validate(d3, "x", "f.pdf", 1, pt) != [], "14 欄の数がそろわないと止まる")
    # 15 台帳: H4 は資料ごとに欄の数が最も多い表
    big = cp(); big["masu"] = [r + [r[2]] for r in big["masu"]]
    hy, _ = compare_page({"hyo": [cp(), big]}, {"hyo": [cp(), big]}, pt)
    rows = ledger_rows("x", [("f.pdf", 1, {"hyo": hy})])
    ok([r_["note"].startswith(FOCUS + "H4") for r_ in rows] == [False, True], "15 H4")
    # 16 依頼者が確かめた矢印の読み(yomite hito): 形が合えば通り、年度の字が masu に無いか yomite が違えば止まる
    tm = [["スケジュール", "令和６年度", "令和 10 年度"], ["", "", ""]]
    ok(check_yajirushi({"shu": "yajirushi", "ji": "矢印の字：再編（継続）（令和６年度から令和 10 年度）", "yomite": "hito"}, tm) == []
       and check_yajirushi({"shu": "yajirushi", "ji": "矢印の字：検討（令和６年度）", "yomite": "hito"}, tm) == [], "16 hito の矢印を通す")
    ok(check_yajirushi({"shu": "yajirushi", "ji": "矢印の字：検討（令和10年度）", "yomite": "hito"}, tm) != []
       and check_yajirushi({"shu": "yajirushi", "ji": "矢印の字：検討", "yomite": "hito"}, tm) != []
       and check_yajirushi({"shu": "yajirushi", "ji": "矢印の字：検討（令和６年度）", "yomite": "c"}, tm) != [], "16 形の違う矢印で止まる")
    # 17 取り込み直し: hito の表は残し、ai2 の表の hito の矢印の読みは同じ n の表に残す
    hy, _ = compare_page({"hyo": [cp(), cp()]}, {"hyo": [cp(), cp()]}, pt)
    old = {"id": "x", "file": "f.pdf", "page": 1, "hyo": json.loads(json.dumps(hy))}
    old["hyo"][0]["kihyo"] = "hito"; old["hyo"][0]["masu"][0][0] = "人"
    hy_y = {"shu": "yajirushi", "ji": "矢印の字：検討（R5）", "yomite": "hito"}
    old["hyo"][1]["note"].append(hy_y)
    new = keep_hito(json.loads(json.dumps(hy)), old)
    ok(new[0]["kihyo"] == "hito" and new[0]["masu"][0][0] == "人" and new[1]["kihyo"] == "ai2" and new[1]["note"] == [hy_y],
       "17 取り込み直しで人の確認を残す")
    # 18 決めた扱い(§14.10): 一方が chu、もう一方が yomenai に同じ字 → chu に入れて kime を記録。読み手に無い字で止まる
    pt2 = PageText(text + "（令和７年４月１日現在）\n", text + "（令和７年４月１日現在）\n")
    a = cp(); a["chu"] = []; a["yomenai"] = ["表の右上の字「（令和７年４月１日現在）」は時点の字なので書かない"]
    b = cp(); b["chu"] = ["（令和７年４月１日現在）"]
    hy, _ = compare_page({"hyo": [a]}, {"hyo": [b]}, pt2)
    km = [{"key": "x__f__p1", "n": 1, "ran": "chu", "ji": "（令和７年４月１日現在）", "kimeta": "t", "hi": "2026-12-13", "konkyo": "t"}]
    hy = apply_kime(hy, "x__f__p1", {"hyo": [a]}, {"hyo": [b]}, pt2, km)
    d = {"schema": 1, "id": "x", "file": "f.pdf", "page": 1, "hyo": hy, "sonota": []}
    ok(hy[0]["chu"] == ["（令和７年４月１日現在）"] and hy[0]["note"][-1]["shu"] == "kime" and hy[0]["kihyo"] == "ai2"
       and validate(d, "x", "f.pdf", 1, pt2) == [] and check_kime([("x", "f.pdf", 1, d)], km) == [], "18 決めた扱いを当てる")
    try:
        apply_kime(compare_page({"hyo": [cp()]}, {"hyo": [cp()]}, pt2)[0], "x__f__p1", {"hyo": [cp()]}, {"hyo": [cp()]}, pt2, km)
        ok(False, "18 読み手に無い字で止まる")
    except Stop:
        ok(True, "18 読み手に無い字で止まる")
    ok(check_kime([("x", "f.pdf", 1, d)], []) != [], "18 表に無い行の kime で止まる")
    if ng:
        print("selftest: 合わない " + "、".join(ng))
        return 1
    print(f"selftest: {kazu[0]} 項目すべて合う")
    return 0


# ----------------------------------------------------------------

def main(argv):
    yomi = YOMI_DEFAULT
    if "--yomi" in argv:
        i = argv.index("--yomi"); yomi = Path(argv[i + 1]); argv = argv[:i] + argv[i + 2:]
    date = None
    if "--date" in argv:
        i = argv.index("--date"); date = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    if not date:
        import datetime
        date = datetime.date.today().isoformat()
    try:
        if len(argv) == 3 and argv[1] == "--zairyo":
            return cmd_zairyo(argv[2], yomi)
        if len(argv) == 4 and argv[1] == "--torikomi":
            return cmd_torikomi(argv[2], argv[3], yomi, date)
        if len(argv) == 2 and argv[1] == "--kensa":
            return cmd_kensa()
        if len(argv) == 2 and argv[1] == "--ichiran":
            return cmd_ichiran()
        if len(argv) == 3 and argv[1] == "--gazo":
            return cmd_gazo(argv[2])
        if len(argv) == 2 and argv[1] == "--hikaku":
            return cmd_hikaku(yomi)
        if len(argv) == 2 and argv[1] == "--selftest":
            return selftest()
    except Stop as e:
        print(f"止めた: {e}", file=sys.stderr)
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
