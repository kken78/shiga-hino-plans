#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""keikaku_meta.py — 計画のメタデータ data/meta/<id>.json(PLAN_SCHEMA §13・DESIGN.md ADR-19)

計画のメタデータは、計画が自分について述べていること(根拠の法令、自分の位置、ほかの計画との関係、版、策定の経過)を、
計画の本文(原典の文字 data/text・data/text_raw のページ)を出典にし、原文の引用を付けて持つ。manifest とは別のファイル。
計画ページ(docs/)には出さない。原典の文字だけを照合の相手にする(原典の PDF とページの画像は使わない)。

使い方:
  python3 tools/keikaku_meta.py --init                 # manifest の全計画について、まだ無い data/meta/<id>.json の骨組みを作る
                                                       #   (読むファイルの一覧 files と、原典の状態 genten。項目は空)
  python3 tools/keikaku_meta.py --ichiran              # 照合の一覧 build/meta/*.tsv を作る(計画どうしの関係・ID の無い相手・
                                                       #   食い違い・計画期間と manifest の照合)。CI でも作り直す
  python3 tools/keikaku_meta.py --zairyo [--yomi DIR]  # 読み手に渡す材料・束・指示の文を DIR(既定 /home/claude/yomi/meta)に作る
  python3 tools/keikaku_meta.py --check-out <出力.json> # 読み手の出力の形と引用を確かめる(読み手が自分で使う。何も書かない)
  python3 tools/keikaku_meta.py --torikomi <束> <a.json> <b.json> [--yomi DIR] [--date YYYY-MM-DD]
                                                       # 2人の読みを照合し、同じ項目だけを data/meta/<id>.json と台帳に書く。
                                                       #   違う項目は DIR/chigai-<束>.tsv に出す
  python3 tools/keikaku_meta.py --sogo [<id>] [--date YYYY-MM-DD]
                                                       # 総合計画の関連する個別計画(sogo)を、検収の完了した data/plans/<id>.json の
                                                       #   intro から写し、メタデータと台帳を書く(§13.8。既定 sogo6。検収が未完了なら止まる)
  python3 tools/keikaku_meta.py --selftest             # 道具の検査(見本 data/meta/_metatest.json と、作った字で。原典は使わない)
  検証は python3 tools/validate_schema.py data/meta/<id>.json(validate_schema.py はここの validate を呼ぶ)。
"""
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
META_DIR = ROOT / "data" / "meta"
LEDGER_DIR = ROOT / "data" / "audit_log" / "meta"
BUILD = ROOT / "build" / "meta"
MANIFEST = ROOT / "data" / "manifest.json"
SOURCES_INDEX = ROOT / "data" / "sources_index.tsv"
TEXT = ROOT / "data" / "text"
TEXT_RAW = ROOT / "data" / "text_raw"
YOMI_DEFAULT = Path("/home/claude/yomi/meta")

SCHEMA = 1
GENTEN = ("あり", "文字なし", "文書なし")
KIHYO = ("ai2", "hito", "dash", "mihon")   # dash は sogo だけ(§13.8)
HAKKO = ("町", "県", "国", "その他")
INYO_MAX = 200   # 引用の長さの上限(正規化した字の数)

# 項目の並び(PLAN_SCHEMA §13.1)。名前・台帳の btype・値の欄
LISTS = ["konkyo", "hotei", "jiko", "kankei", "sakutei", "kikan", "zengo", "keika", "sogo"]
LIST_JA = {"konkyo": "根拠の法令", "hotei": "法定か任意か", "jiko": "自分の位置", "kankei": "ほかの計画との関係",
           "sakutei": "策定・改定の年月", "kikan": "計画期間", "zengo": "前の計画・次の計画", "keika": "策定の体制と経過",
           "sogo": "総合計画の関連する個別計画"}

# 関係の種類(§13.5)。原文の言葉 go に含まれる字で決める(上から順に見て、最初に当たったもの)。道具が付け、読み手は書かない
KANKEI_GO = [("上位・関連", "joui_kanren"), ("上位関連", "joui_kanren"), ("最上位", "saijoui"), ("上位", "joui"), ("下位", "kai"), ("一体", "ittai"), ("勘案", "kanan"),
             ("即", "sokusu"), ("適合", "tekigo"), ("整合", "seigo"), ("連携", "renkei"), ("基づ", "motozuku"),
             ("基本と", "motozuku"), ("踏まえ", "fumaeru"), ("ふまえ", "fumaeru"), ("継承", "keisho"),
             ("引き継", "keisho"), ("関連", "kanren")]
KANKEI_JA = {"joui_kanren": "上位・関連(区別なし)", "saijoui": "最上位計画と述べる", "joui": "上位計画", "kai": "下位の計画", "ittai": "一体的に策定・推進",
             "kanan": "勘案", "sokusu": "即する", "tekigo": "適合", "seigo": "整合", "renkei": "連携",
             "motozuku": "基づく", "fumaeru": "踏まえる", "keisho": "継承", "kanren": "関連計画", "sonota": "その他"}
MUKI = ("aite", "jibun")   # 上位・下位の言葉が、相手の位置を述べるか、自分の位置を述べるか
# 策定の経過の種類(§13.7)。名前 na に含まれる字で決める(上から順に)
KEIKA_NA = [("gikai", r"(?<![協審評])議会|全員協議会|常任委員会|議員"),
            ("ikenboshu", r"パブリック・?コメント|意見募集|意見公募|意見提出"),
            ("chosa", r"アンケート|調査|ヒアリング"),
            ("ws", r"ワークショップ|意見交換会|説明会|懇談会|講演会|座談会|フォーラム|タウンミーティング"),
            ("kaigi", r"会議|協議会|委員会|審議会|懇話会|部会|検討会")]
KEIKA_JA = {"gikai": "議会", "ikenboshu": "意見募集", "chosa": "調査", "ws": "住民との場", "kaigi": "会議・組織", "sonota": "その他"}

# 読まないファイル(計画の本文でない・前の版・概要版。§13.2)。--init が files の yomu を決めるのに使う。値は理由
NOT_READ = {
    ("jisshi", "r7-r9jissikeikaku.pdf"): "前の版(過去の実施計画)",
    ("jisshi", "jissikeikaku_r6-r8.pdf"): "前の版(過去の実施計画)",
    ("jisshi", "r5-r7.pdf"): "前の版(過去の実施計画)",
    ("jisshi", "x2.pdf"): "前の版(過去の実施計画)",
    ("jisshi", "x1.pdf"): "前の版(過去の実施計画)",
    ("senryaku2", "r6-3taisyouhyou.pdf"): "新旧対照表",
    ("senryaku2", "sougousenryaku2_r4-12ver.pdf"): "前の版(改訂前)",
    ("senryaku2", "x1.pdf"): "前の版(改訂前)",
    ("shasi-jyutaku", "zizencyekkushito.pdf"): "事前評価チェックシート",
    ("shasi-jyutaku", "zumenn.pdf"): "位置図",
    ("taishin", "actionprogram2025.pdf"): "別の文書(アクションプログラム)",
    ("shasi-jishin", "seibikeikaku4.pdf"): "前の計画",
    ("shasi-jishin", "seibi3.pdf"): "前の計画",
    ("shasi-jishin", "zigo723.pdf"): "前の計画の事後評価書",
    ("shasi-koen", "seibikeikaku.pdf"): "前の計画",
    ("shasi-koen", "jizennhyouka.pdf"): "前の計画の事前評価チェックシート",
    ("shasi-koen", "jigohyoukasho.pdf"): "前の計画の事後評価書",
    ("shasi-koen", "r3jizenhyouka.pdf"): "事前評価チェックシート",
    ("shasi-koutsu", "r07shikkou.pdf"): "交付金の執行状況",
    ("kyoryo", "tyoujumyoukakeikakur6-4.pdf"): "文字化け(取り出した文字が読めない)",
    ("kyoryo", "tenkenkekka202603.pdf"): "橋梁点検結果",
    ("youho", "honpen-202503.pdf"): "前の版(令和7年3月策定の版)",
    ("kyojin", "kokudokyoujinnkatiikikeikaku.pdf"): "前の版(令和2年6月策定)",
    ("nogyo-tamen", "bessikuikizu1gou3gou.pdf"): "別紙(区域図)",
    ("nogyo-tamen", "bessikuikizu2gou.pdf"): "別紙(区域図)",
    ("bunkazai", "hino-bunkazaikeikaku_ppt.pdf"): "報道発表資料",
}
NOT_READ_ALL_BUT_HONPEN = {"nogyo-tamen": "年度ごとの計画の概要", "tokutei-jigyo": "公表の資料(計画の本文でない)"}

# 材料のページを選ぶ語(§13.10)。正規化した字で探す
ZAIRYO_KEY = re.compile(
    r"位置付け|位置づけ|上位計画|上位の計画|最上位|関連計画|関連する計画|個別計画|計画の期間|計画期間|策定の経過|策定経過|"
    r"策定の経緯|策定経緯|作成の経緯|策定体制|策定の体制|策定の過程|策定の流れ|パブリックコメント|パブリック・コメント|意見募集|"
    r"意見公募|法令の根拠|根拠法|法的位置|策定委員会|策定協議会|審議会|懇話会|に基づく計画|に基づき策定|規定する|規定された|定める計画")
ZAIRYO_KEIKA = re.compile(r"策定の経過|策定経過|策定の経緯|策定経緯|作成の経緯|策定体制|策定の体制|策定の過程|策定の流れ")
# 材料の決まりの2(束10 から。§13.10): 開催概要の表と、本文の「上位・関連計画」の章(見出しのページから8ページ)を足す
ZAIRYO_KEY2 = re.compile(r"開催概要|開催経過|開催状況|協議会|上位・関連|上位関連|関連計画の整理")
ZAIRYO_SHO = re.compile(r"上位・関連|上位関連|関連計画の整理")
ZAIRYO_SHO_PAGES = 8
ZAIRYO_WHOLE = 12000    # 計画の読むファイルの字の計がこれ以下なら、全部のページを材料にする
ZAIRYO_HEAD = 10        # それより多い計画は、読むファイルの頭から数えたこのページ数と、語のあるページを材料にする
TABA_MAX = 60000        # 束の材料の字の数の目安(束0 は計画を名指しで決める)
TABA0 = ["bunkazai", "kyoiku4", "kodomo", "kaigo9", "suido2", "kokyo-kanri"]

LEDGER_HEAD = ["key", "tab", "block_no", "btype", "block_label", "label", "value", "unit", "source",
               "checked", "reviewer", "date", "note"]
LEDGER_COMMENT = ("# 計画のメタデータの台帳(PLAN_SCHEMA §13.9)。auto:ai は「読み手2人の読みが同じで、引用が原典の文字にある」の意。"
                  "原典の画像とは照らしていない。人の確認は未了(reviewer が人の名前の行だけが人の確認)。")
LEDGER_NOTE = "原典の文字で照合(ページの画像は見ていない)。人の確認は未了"


# ---------------------------------------------------------------- 字

def norm(s):
    """照合の正規化(§13.4): NFKC と、空白(改行・改ページ・全角の空白を含む)を除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


ERA = {"令和": 2018, "平成": 1988, "昭和": 1925, "R": 2018, "H": 1988, "S": 1925}
ERA_RE = re.compile(r"(令和|平成|昭和|R|H|S)(元|\d{1,2})(?=年|\(|\.|\D|$)")


def years_in(s):
    """字の中の年(西暦)の集まり。和暦は西暦に換え、4桁の数(1900〜2099)はそのまま。"""
    n = unicodedata.normalize("NFKC", s or "")
    n = re.sub(r"\s+", "", n)
    ys = set()
    for era, y in ERA_RE.findall(n):
        ys.add(ERA[era] + (1 if y == "元" else int(y)))
    for y in re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", n):
        ys.add(int(y))
    return ys


def nums_in(s):
    n = unicodedata.normalize("NFKC", s or "")
    return {int(x) for x in re.findall(r"\d+", n)} | ({1} if "元" in n else set())


def check_date_parts(machine, ji):
    """機械で読める形 machine(YYYY・YYYY-MM・YYYY-MM-DD、範囲は「/」でつなぐ)が、原文の字 ji と合うか。合わない理由を返す。"""
    if not machine:
        return None
    ys, ns = years_in(ji), nums_in(ji)
    for part in machine.split("/"):
        m = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", part)
        if not m:
            return f"形が YYYY・YYYY-MM・YYYY-MM-DD(範囲は「/」)でない: {part!r}"
        y, mo, da = m.groups()
        if int(y) not in ys:
            return f"年 {y} が原文の字 {ji!r} に無い(和暦は西暦に換えて比べる)"
        for v, what in ((mo, "月"), (da, "日")):
            if v and int(v) not in ns:
                return f"{what} {int(v)} が原文の字 {ji!r} に無い"
            if v and what == "月" and not 1 <= int(v) <= 12:
                return f"月が 1〜12 でない: {v}"
    return None


# 年・年度・年月日の読み(§13.6)。原文の字から道具が読む。読み手の値は使わない
YEAR_NOTE = re.compile(r"\((?:\d{4}|令和(?:元|\d{1,2})|平成(?:元|\d{1,2})|昭和\d{1,2})(?:年度|年)?\)")
DATE_TOK = re.compile(r"(?:(令和|平成|昭和)?(元|\d{1,4})年(?!間|後)(度)?)?(?:(\d{1,2})月(?:(\d{1,2})日)?)?")
KIKAN_GO = ["基準年次", "目標年次", "目標年度", "開始年度", "始期", "終期"]


def _prep_date(s):
    n = re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))
    n = re.sub(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", r"\1年\2月\3日", n)       # 2022.8.22
    n = re.sub(r"(?<=[~〜～\-])(\d{1,2})\.(\d{1,2})", r"\1月\2日", n)          # ～12.31
    return YEAR_NOTE.sub("", n)                                                 # 令和5年度(2023年度)・令和7(2025)年度・令和6年(2024年)度


def date_tokens(s, inherit_year=None):
    """字の中の年・年度・年月・年月日を、出てくる順に読む。[{y, do, m, d, gengo}]。
    元号の無い2桁までの年は、前の元号を引き継ぐ(gengo に印)。年の無い月は、前の年か inherit_year を引き継ぐ。"""
    n = _prep_date(s)
    out, era, year = [], None, inherit_year
    for m in DATE_TOK.finditer(n):
        e, y, do, mo, d = m.groups()
        if y is None and mo is None:
            continue
        note = ""
        if y is not None:
            if e:
                era, yv = e, ERA[e] + (1 if y == "元" else int(y))
            elif len(y) == 4:
                era, yv = None, int(y)
            elif era:
                yv, note = ERA[era] + int(y), "gengo"
            else:
                continue
            year = yv
        else:
            if year is None:
                continue
            yv, note = year, "nen"
        out.append({"y": yv, "do": bool(do), "m": int(mo) if mo else None, "d": int(d) if d else None, "hiki": note,
                    "end": m.end()})
    return out


def _fmt(t):
    return f"{t['y']}" + (f"-{t['m']:02d}" if t["m"] else "") + (f"-{t['d']:02d}" if t["d"] else "")


def read_kikan(ji):
    """計画期間の字 ji から {tani, start, end, go, dogu_yomi}。読めなければ None。"""
    toks = date_tokens(ji)
    if not toks:
        return None
    n = _prep_date(ji)
    if any(t["m"] for t in toks):
        tani, val = "年月日", _fmt
    elif all(t["do"] for t in toks):
        tani, val = "年度", (lambda t: t["y"])
    else:
        tani, val = "年", (lambda t: t["y"])
    if len(toks) >= 2:
        start, end = val(toks[0]), val(toks[-1])
    else:
        tail = n[toks[0]["end"]:]
        if any(w in tail[:6] for w in ("目標年次", "目標年度", "まで", "終期")) or "至" in n[:n.find(tail) if tail else len(n)]:
            start, end = None, val(toks[0])
        else:
            start, end = val(toks[0]), None
    notes = []
    if any(t["hiki"] == "gengo" for t in toks):
        notes.append("元号の無い年を、前の元号で読んだ")
    go = sorted((w for w in KIKAN_GO if w in n), key=n.find)
    return {"tani": tani, "start": start, "end": end, **({"go": go} if go else {}), **({"dogu_yomi": notes} if notes else {})}


def read_ym(ji):
    toks = date_tokens(ji)
    return _fmt({**toks[0], "d": None}) if toks else None


HEAD_NOTE = "時期の字を引用の頭から取った"
NA_NOTE = "名前を見出しの会議の名前と引用の回の字から作った"
# 開催の表の見出しから会議の名前を取る(§13.7): 頭の番号と、終わりの「開催概要」などを除き、会議の語で終わるときだけ
MIDASHI_HEAD = re.compile(r"^\s*(?:[\(（]\s*[0-9０-９]+\s*[\)）]|[0-9０-９]+\s*[\.．、]?)\s*")
MIDASHI_TAIL = re.compile(r"\s*の?\s*(?:開催概要|開催経過|開催状況|経緯|経過)\s*$")
KAIGI_END = re.compile(r"(?:会議|協議会|委員会|審議会|懇話会|部会|検討会)$")
KAI_RE = re.compile(r"第\s*[0-9０-９]+\s*回")
# 上の行から引き継ぐ年の字。年度の字(「令和4年度」)は見ない(§13.7)
NEN_RE = re.compile(r"(?:令和|平成|昭和)(?:元|\d{1,2})年(?!度)|(?<!\d)(?:19|20)\d\d(?:年(?!度)|\.)")


def read_keika_jiki(it, pid, pages):
    """経過の時期。jiki_ji が空で、引用の頭が月日なら jiki_ji を引用の頭から取る。年の無い時期は、出典のページで引用より前にある
    最後の年の字を引き継ぐ(nen_hikitsugi)。(jiki_ji, jiki, nen_hikitsugi, dogu_yomi)"""
    ji, notes = it.get("jiki_ji", ""), []
    q = norm(it.get("inyo", ""))
    if ji and HEAD_NOTE in (it.get("dogu_yomi") or []):   # 前に道具が引用の頭から取った字(検証で読み直すとき)
        m = re.match(r"\d{1,2}月(?:\d{1,2}日)?", q)
        if m and m.group(0) == ji:
            notes.append(HEAD_NOTE)
    if not ji:
        m = re.match(r"\d{1,2}月(?:\d{1,2}日)?", q)
        if not m:
            return "", "", None, []
        ji = m.group(0)
        notes.append(HEAD_NOTE)
    toks = date_tokens(ji)
    nen = None
    if not toks and pages is not None:
        s = it.get("shutten") or {}
        for t in pages.joined(pid, s.get("file"), s.get("page"), s.get("page_end", s.get("page"))) \
                if _s(s.get("file")) and isinstance(s.get("page"), int) and pages.count(pid, s["file"]) >= s.get("page_end", s["page"]) else []:
            i = t.find(q)
            if i < 0:
                continue
            found = NEN_RE.findall(t[:i])
            if found:
                nen = found[-1].rstrip(".")
                if nen.isdigit():
                    nen += "年"
                toks = date_tokens(ji, inherit_year=date_tokens(nen)[0]["y"])
                notes.append("年の字が行に無く、上の行の年を引き継いだ")
            break
    if not toks:
        return ji, "", None, notes
    return ji, "/".join(_fmt(t) for t in toks[:2]), nen, notes


def keika_na(it):
    """見出しに会議の名前がある開催の表の行の名前(§13.7)。作れなければ None。"""
    m = it.get("midashi")
    if not isinstance(m, dict) or not _s(m.get("inyo")):
        return None
    na = MIDASHI_TAIL.sub("", MIDASHI_HEAD.sub("", m["inyo"])).strip()
    if not na or not KAIGI_END.search(norm(na)):
        return None
    k = KAI_RE.search(it.get("inyo", "") or "")
    return f"{na} {k.group(0)}" if k else na


def kankei_shurui(go, muki):
    for w, k in KANKEI_GO:
        if w in go:
            if k == "joui":
                return "joui" if muki == "aite" else "kai"
            if k == "kai":
                return "kai" if muki == "aite" else "joui"
            return k
    return "sonota"


def keika_shurui(na):
    n = unicodedata.normalize("NFKC", na or "")
    for k, pat in KEIKA_NA:
        if re.search(pat, n):
            return k
    return "sonota"


# ---------------------------------------------------------------- 入力

def load_manifest():
    return {p["id"]: p for p in json.loads(MANIFEST.read_text(encoding="utf-8"))["plans"]}


def load_index():
    with open(SOURCES_INDEX, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def pdf_rows(index, pid):
    return [r for r in index if r["id"] == pid and r["file"].lower().endswith(".pdf")]


class Pages:
    """原典の文字のページ(改ページで区切る。n 番目の区切りの前が PDF の n ページ目。PLAN_SCHEMA §10.1)。"""

    def __init__(self, fake=None):
        self.fake = fake   # 検査用: {(pid, file, layer): [ページの字, ...]}
        self.cache = {}

    def get(self, pid, file, layer):
        k = (pid, file, layer)
        if k not in self.cache:
            if self.fake is not None:
                self.cache[k] = self.fake.get(k)
            else:
                p = (TEXT if layer == "text" else TEXT_RAW) / pid / (file[:-4] + ".txt")
                self.cache[k] = p.read_text(encoding="utf-8").split("\f") if p.exists() else None
        return self.cache[k]

    def count(self, pid, file):
        pg = self.get(pid, file, "text_raw")
        return len(pg) if pg is not None else 0

    def joined(self, pid, file, a, b):
        """ページ a〜b を、層ごとに正規化してつないだ字の組。"""
        out = []
        for layer in ("text", "text_raw"):
            pg = self.get(pid, file, layer)
            if pg is None or b > len(pg):
                continue
            out.append(norm("".join(pg[a - 1:b])))
        return out


def default_files(pid, index):
    out = []
    for r in pdf_rows(index, pid):
        f = r["file"]
        why = NOT_READ.get((pid, f))
        if why is None and f.startswith("gaiyo"):
            why = "概要版"
        if why is None and pid in NOT_READ_ALL_BUT_HONPEN and f != "honpen.pdf":
            why = NOT_READ_ALL_BUT_HONPEN[pid]
        out.append({"file": f, "yomu": why is None, **({"riyu": why} if why else {})})
    return out


def default_genten(files, index, pid):
    rows = {r["file"]: r for r in pdf_rows(index, pid)}
    yomu = [f for f in files if f["yomu"]]
    if not yomu:
        return "文書なし"
    if all("OCRが必要" in rows[f["file"]]["note"] for f in yomu):
        return "文字なし"
    return "あり"


# ---------------------------------------------------------------- 検証(§13.4)

def _s(v):
    return isinstance(v, str)


def validate(d, path, pages=None, manifest=None, index=None, ctx=None):
    """data/meta/<id>.json の検証。誤りを (where, msg) の並びで返す。"""
    errs = []

    def e(w, m):
        errs.append((w, m))

    manifest = manifest if manifest is not None else load_manifest()
    index = index if index is not None else load_index()
    pages = pages if pages is not None else Pages()
    pid = d.get("id")
    if d.get("schema") != SCHEMA:
        e("$.schema", f"schema は {SCHEMA}")
    if not _s(pid) or Path(path).stem != pid:
        e("$.id", f"id はファイル名と同じ: {pid!r}")
        return errs
    mihon = pid.startswith("_")
    if not mihon and pid not in manifest:
        e("$.id", f"manifest に無い計画の id: {pid!r}")
    # 読むファイル
    rows = {r["file"]: r for r in pdf_rows(index, pid)}
    files = d.get("files")
    if not isinstance(files, list):
        e("$.files", "files は配列")
        files = []
    seen = set()
    for i, f in enumerate(files):
        w = f"$.files[{i}]"
        if not isinstance(f, dict) or not _s(f.get("file")) or not isinstance(f.get("yomu"), bool):
            e(w, "file(文字列)と yomu(true・false)が要る")
            continue
        if f["file"] in seen:
            e(w, f"同じファイルが2回: {f['file']}")
        seen.add(f["file"])
        if f["file"] not in rows:
            e(w, f"台帳 sources_index.tsv に、id {pid} の PDF の行として無い: {f['file']}")
        if not f["yomu"] and not (_s(f.get("riyu")) and f["riyu"]):
            e(w, "読まないファイル(yomu が false)には riyu(理由)が要る")
        if f["yomu"] and "riyu" in f:
            e(w, "読むファイルに riyu は書かない")
    if set(rows) - seen:
        e("$.files", f"台帳の PDF の行が files に無い: {sorted(set(rows) - seen)}")
    yomu = {f["file"] for f in files if isinstance(f, dict) and f.get("yomu") is True}
    # 原典の状態
    g = d.get("genten")
    if g not in GENTEN:
        e("$.genten", f"genten は {GENTEN} のどれか: {g!r}")
    elif not mihon:
        want = default_genten([f for f in files if isinstance(f, dict) and "yomu" in f], index, pid)
        if g != want:
            e("$.genten", f"genten は {want!r}(読むファイルと台帳の note から決まる。§13.2): {g!r}")
    z = d.get("zu_yomenai", 0)
    if not isinstance(z, int) or isinstance(z, bool) or z < 0:
        e("$.zu_yomenai", f"0 以上の整数: {z!r}")
    for k in d:
        if k not in {"schema", "id", "genten", "files", "zu_yomenai", "keifu", "betsumei", *LISTS}:
            e(f"$.{k}", "知らない項目")
    for w, m in check_keifu(d):
        e(w, m)
    for lst in LISTS:
        items = d.get(lst, [])
        if not isinstance(items, list):
            e(f"$.{lst}", "配列")
            continue
        if items and g != "あり" and lst != "sogo":   # sogo は原典の文字でなくダッシュボードのデータから写す(§13.8)
            e(f"$.{lst}", f"genten が {g!r} の計画には項目を書かない")
        keys = set()
        for i, it in enumerate(items):
            w = f"$.{lst}[{i}]"
            for msg in check_item(lst, it, pid, yomu, pages, manifest, mihon):
                e(w, msg)
            k = item_key(lst, it) if isinstance(it, dict) else None
            if k in keys:
                e(w, "同じ項目が2回(値・出典・引用が同じ)")
            keys.add(k)
    # 相手の id の当て方(§13.13): 道具が当て直した値と同じか
    if ctx is None:
        metas = load_all_meta()
        metas[pid] = d
        ctx = AteCtx(manifest, metas)
    # 総合計画の関連する個別計画(§13.8): 検収の完了と、ダッシュボードのデータの intro と1対1で同じか
    if d.get("sogo") and isinstance(d["sogo"], list):
        for w, m in check_sogo(d, ctx):
            e(w, m)
    import copy
    d2 = ate_all(copy.deepcopy(d), ctx)
    for lst in ("kankei", "zengo", "sogo"):
        for i, (it, it2) in enumerate(zip(d.get(lst, []), d2.get(lst, []))):
            if isinstance(it, dict) and it.get("aite") != it2.get("aite"):
                e(f"$.{lst}[{i}].aite", f"道具が当てた相手と違う(--ate で当て直す): {it.get('aite')} / {it2.get('aite')}")
    return errs


DEDOKORO = "hino-ronten の依頼者が確定した表"


def check_keifu(d):
    """版のつながり(keifu)と別名(betsumei)の形(§13.13)。値は hino-ronten の表から道具が写したもので、引用は無い。"""
    errs = []
    for i, k in enumerate(d.get("keifu", [])):
        w = f"$.keifu[{i}]"
        if not isinstance(k, dict) or not _s(k.get("series")) or not _s(k.get("edition")) or not _s(k.get("dedokoro")):
            errs.append((w, "keifu は {series, edition, dedokoro, mae_han?, start_fy?, end_fy?}"))
            continue
        for j, mh in enumerate(k.get("mae_han", [])):
            if not isinstance(mh, dict) or not _s(mh.get("edition")) or not _s(mh.get("name")):
                errs.append((f"{w}.mae_han[{j}]", "mae_han は {edition, name, start_fy, end_fy, source}"))
    for i, b in enumerate(d.get("betsumei", [])):
        if not isinstance(b, dict) or not _s(b.get("go")) or b.get("kind") not in ("正式名", "略称") \
                or not _s(b.get("series")) or not _s(b.get("dedokoro")):
            errs.append((f"$.betsumei[{i}]", "betsumei は {go, kind(正式名・略称), series, dedokoro}"))
    return errs


def _need_str(it, k, errs, allow_empty=False):
    v = it.get(k)
    if not _s(v) or (not allow_empty and not v):
        errs.append(f"{k} は{'文字列' if allow_empty else '空でない文字列'}: {v!r}")
        return False
    return True


def _in_inyo(it, k, val, errs, midashi=False):
    m = it.get("midashi") if midashi and isinstance(it.get("midashi"), dict) else {}
    if val and norm(val) not in norm(it.get("inyo", "")) and norm(val) not in norm(m.get("inyo", "")):
        errs.append(f"{k} の字 {val!r} が引用{'と見出し' if midashi else ''}に無い")


def check_aite(it, manifest, errs, mihon, inyo=True):
    a = it.get("aite")
    if not isinstance(a, dict):
        errs.append("aite(相手)は {yobikata, id?, hakko?}")
        return
    for k in a:
        if k not in ("yobikata", "id", "hakko", "ate"):
            errs.append(f"aite の知らない項目: {k}")
    if _need_str(a, "yobikata", errs) and inyo:
        _in_inyo(it, "aite.yobikata", a["yobikata"], errs)
    if "id" in a and (not _s(a["id"]) or a["id"] not in manifest):
        errs.append(f"aite.id が manifest に無い: {a['id']!r}")
    if "hakko" in a and a["hakko"] not in HAKKO:
        errs.append(f"aite.hakko は {HAKKO} のどれか: {a['hakko']!r}")


def check_item(lst, it, pid, yomu, pages, manifest, mihon):
    errs = []
    if not isinstance(it, dict):
        return ["項目はオブジェクト"]
    # 出典と引用(§13.4)
    s = it.get("shutten")
    page_txt = []
    if not isinstance(s, dict) or not _s(s.get("file")) or not isinstance(s.get("page"), int):
        errs.append("shutten は {file, page, page_end?}(page は PDF のページの整数)")
    else:
        a, b = s["page"], s.get("page_end", s["page"])
        if s["file"] not in yomu:
            errs.append(f"shutten.file が files の読むファイルに無い: {s['file']}")
        elif not isinstance(b, int) or b < a or b > a + 1:
            errs.append(f"page_end は page か page+1: {b!r}")
        else:
            n = pages.count(pid, s["file"])
            if not 1 <= a <= n or b > n:
                errs.append(f"ページ {a}〜{b} が原典の文字に無い(ページの数 {n})")
            else:
                page_txt = pages.joined(pid, s["file"], a, b)
    inyo = it.get("inyo")
    if lst == "sogo":   # 引用を持たない(原典の文字と照らせない。§13.8)。ページが原典の文字の中にあることだけ確かめた
        if "inyo" in it:
            errs.append("sogo の項目は引用(inyo)を持たない(§13.8)")
    elif _need_str(it, "inyo", errs):
        q = norm(inyo)
        if len(q) > INYO_MAX:
            errs.append(f"引用が長い(正規化して {len(q)} 字。上限 {INYO_MAX})")
        if page_txt and not any(q in t for t in page_txt):
            errs.append(f"引用が出典のページの原典の文字(data/text・data/text_raw)に無い: {inyo[:40]!r}")
    if it.get("kihyo") not in KIHYO:
        errs.append(f"kihyo は {KIHYO} のどれか: {it.get('kihyo')!r}")
    elif (it["kihyo"] == "dash") != (lst == "sogo"):
        errs.append("kihyo の dash は sogo だけに使い、sogo はすべて dash(§13.8)")
    elif lst != "sogo" and (it["kihyo"] == "mihon") != mihon:
        errs.append("kihyo の mihon は見本(id が _ で始まる)だけに使い、見本はすべて mihon")
    # 見出しの引用(§13.4): 一覧の見出し(「３）関連計画」など)の下に並ぶ項目は、関係の言葉が見出しにある。見出しの字を別に持つ
    mid = it.get("midashi")
    if mid is not None:
        if lst not in ("kankei", "keika") or not isinstance(mid, dict) or not isinstance(mid.get("page"), int) \
                or not _s(mid.get("inyo")) or not mid["inyo"]:
            errs.append("midashi は kankei・keika だけに、{page, inyo} の形で書く")
        elif isinstance(s, dict) and s.get("file") in yomu:
            mp = mid["page"]
            if not (1 <= mp <= pages.count(pid, s["file"])) or mp > s.get("page", 0):
                errs.append(f"midashi.page は出典と同じファイルの、出典のページより前か同じページ: {mp}")
            elif not any(norm(mid["inyo"]) in t for t in pages.joined(pid, s["file"], mp, mp)):
                errs.append(f"midashi の引用がそのページの原典の文字に無い: {mid['inyo'][:40]!r}")
    allowed = {"shutten", "inyo", "kihyo", "midashi"} | set(FIELDS[lst])
    for k in it:
        if k not in allowed:
            errs.append(f"知らない項目: {k}")
    # 値(§13.1・§13.5〜§13.8)
    if lst == "konkyo":
        if _need_str(it, "horei", errs):
            if page_txt and not any(norm(it["horei"]) in t for t in page_txt):
                errs.append(f"horei の字 {it['horei']!r} が出典のページに無い")
        if _need_str(it, "jo", errs, allow_empty=True):
            _in_inyo(it, "jo", it["jo"], errs)
        if "hojo_na" in it and _need_str(it, "hojo_na", errs):   # 書かれていなければ欄を省く(空の字は道具が除く)
            _in_inyo(it, "hojo_na", it["hojo_na"], errs)
    elif lst == "hotei":
        if _need_str(it, "go", errs):
            _in_inyo(it, "go", it["go"], errs)
    elif lst == "jiko":
        go = it.get("go")
        if not isinstance(go, list) or not go or not all(_s(x) and x for x in go):
            errs.append(f"go は空でない文字列の配列: {go!r}")
        else:
            for x in go:
                _in_inyo(it, "go", x, errs)
    elif lst == "kankei":
        if _need_str(it, "go", errs):
            _in_inyo(it, "go", it["go"], errs, midashi=True)
            need_muki = kankei_shurui(it["go"], "aite") in ("joui", "kai")
            if need_muki and it.get("muki") not in MUKI:
                errs.append(f"go に「上位」「下位」があるときは muki({MUKI} のどれか)が要る: {it.get('muki')!r}")
            if not need_muki and "muki" in it:
                errs.append("muki は go に「上位」「下位」があるときだけ書く")
            want = kankei_shurui(it["go"], it.get("muki"))
            if it.get("shurui") != want:
                errs.append(f"shurui は {want!r}(go と muki から道具が付ける。§13.5): {it.get('shurui')!r}")
        check_aite(it, manifest, errs, mihon)
        a = it.get("aite")
        if isinstance(a, dict) and a.get("id") == pid:
            errs.append("aite.id が自分の計画")
    elif lst == "sakutei":
        if _need_str(it, "shu", errs, allow_empty=True):
            _in_inyo(it, "shu", it["shu"], errs)
        if _need_str(it, "ji", errs):
            _in_inyo(it, "ji", it["ji"], errs)
            want = read_ym(it["ji"])
            if want is None:
                errs.append(f"ji {it['ji']!r} から年月が読めない")
            elif it.get("ym") != want:
                errs.append(f"ym は {want!r}(ji から道具が読む。§13.6): {it.get('ym')!r}")
    elif lst == "kikan":
        if _need_str(it, "ji", errs):
            _in_inyo(it, "ji", it["ji"], errs)
            want = read_kikan(it["ji"])
            if want is None:
                errs.append(f"ji {it['ji']!r} から期間が読めない")
            else:
                for k in ("start", "end", "tani", "go", "dogu_yomi"):
                    if it.get(k) != want.get(k):
                        errs.append(f"{k} は {want.get(k)!r}(ji から道具が読む。§13.6): {it.get(k)!r}")
    elif lst == "zengo":
        if it.get("mae_tsugi") not in ("mae", "tsugi"):
            errs.append(f"mae_tsugi は mae か tsugi: {it.get('mae_tsugi')!r}")
        if "ji" in it:   # 前の計画の策定の年月(任意。§13.6)
            if _need_str(it, "ji", errs):
                _in_inyo(it, "ji", it["ji"], errs)
                want = read_ym(it["ji"])
                if want is None or it.get("ym") != want:
                    errs.append(f"ym は {want!r}(ji から道具が読む。§13.6): {it.get('ym')!r}")
        elif "ym" in it:
            errs.append("ym は ji があるときだけ")
        check_aite(it, manifest, errs, mihon)
    elif lst == "keika":
        na_dogu = keika_na(it)
        if _need_str(it, "na", errs):
            if na_dogu:
                if it["na"] != na_dogu:
                    errs.append(f"na は {na_dogu!r}(見出しの会議の名前と引用の回の字から道具が作る。§13.7): {it['na']!r}")
            else:
                _in_inyo(it, "na", it["na"], errs, midashi=True)
            want = keika_shurui(it["na"])
            if it.get("shurui") != want:
                errs.append(f"shurui は {want!r}(na から道具が付ける。§13.7): {it.get('shurui')!r}")
        if _need_str(it, "jiki_ji", errs, allow_empty=True):
            _in_inyo(it, "jiki_ji", it["jiki_ji"], errs)
            ji, jk, nen, notes = read_keika_jiki(it, pid, pages)
            notes = ([NA_NOTE] if na_dogu else []) + notes
            if it["jiki_ji"] and not jk:
                errs.append(f"jiki_ji {it['jiki_ji']!r} から時期が読めない")
            for k, v in (("jiki_ji", ji), ("jiki", jk), ("nen_hikitsugi", nen), ("dogu_yomi", notes or None)):
                if it.get(k) != v:
                    errs.append(f"{k} は {v!r}(道具が原文の字から読む。§13.7): {it.get(k)!r}")
    elif lst == "sogo":   # 値の字はダッシュボードのデータの intro と照らす(check_sogo。§13.8)
        for k in ("bunya_no", "bunya"):
            _need_str(it, k, errs)
        check_aite(it, manifest, errs, mihon, inyo=False)
        ks = it.get("kenshu")
        if not isinstance(ks, dict) or set(ks) != {"intro", "jigyosu"} or not _s(ks.get("intro")) \
                or not (ks["jigyosu"] is None or isinstance(ks["jigyosu"], dict)):
            errs.append(f"kenshu は {{intro, jigyosu}}(道具が写す。§13.8): {ks!r}")
    return errs


FIELDS = {"konkyo": ["horei", "jo", "hojo_na"], "hotei": ["go"], "jiko": ["go"],
          "kankei": ["go", "muki", "shurui", "aite"], "sakutei": ["shu", "ji", "ym"],
          "kikan": ["ji", "start", "end", "tani", "go", "dogu_yomi"], "zengo": ["mae_tsugi", "aite", "ji", "ym"],
          "keika": ["na", "jiki_ji", "jiki", "shurui", "nen_hikitsugi", "dogu_yomi"], "sogo": ["bunya_no", "bunya", "aite", "kenshu"]}
# 道具が原文の字から付ける欄(読み手の値は上書きする。2人の読みの照合にも使わない。§13.1)
DERIVED = {"kankei": ["shurui"], "keika": ["shurui", "jiki", "nen_hikitsugi", "dogu_yomi"], "sakutei": ["ym"], "zengo": ["ym"],
           "kikan": ["start", "end", "tani", "go", "dogu_yomi"]}


def _cmp_val(v):
    if isinstance(v, str):
        return norm(v)
    if isinstance(v, list):
        return tuple(_cmp_val(x) for x in v)
    if isinstance(v, dict):
        return tuple(sorted((k, _cmp_val(x)) for k, x in v.items()))
    return v


def item_key(lst, it):
    """2人の読みを照らす鍵(§13.9): 値の欄・出典・引用を正規化したもの。道具が付ける欄と kihyo は入れない。"""
    s = it.get("shutten") or {}
    vals = tuple((k, _cmp_val(_aite_yomite(it.get(k)) if k == "aite" else it.get(k)))
                 for k in FIELDS[lst] if k not in DERIVED.get(lst, []))
    m = it.get("midashi") or {}
    return (lst, vals, s.get("file"), s.get("page"), s.get("page_end", s.get("page")), norm(it.get("inyo", "")),
            m.get("page"), norm(m.get("inyo", "")))


def _aite_yomite(a):
    """相手のうち、読み手が書いた欄だけ(道具が当てた id と当て方 ate を除く)。"""
    if not isinstance(a, dict):
        return a
    a = dict(a)
    ate = a.pop("ate", None)
    if isinstance(ate, dict) and ate.get("dan") != "yomite":
        a.pop("id", None)
    return a


# ---------------------------------------------------------------- 相手の計画を id で指す(§13.13)

ITAIJI = str.maketrans({"靱": "靭", "髙": "高", "﨑": "崎", "德": "徳", "邉": "辺", "邊": "辺", "濵": "浜", "冨": "富"})


def seiki(s):
    """名前の正規化(§13.13 の段1): NFKC・異体字の表・空白と「」『』の除去。"""
    n = unicodedata.normalize("NFKC", s or "").translate(ITAIJI)
    return re.sub(r"[\s「」『』]", "", n)


ED_RE = re.compile(r"[(]?第(\d+)[期次][)]?")


class AteCtx:
    """当てるための材料: manifest の名前、メタデータの別名(betsumei)と版のつながり(keifu)、計画期間。"""

    def __init__(self, manifest, metas):
        self.manifest, self.metas = manifest, metas
        self.names = {seiki(m["name"]): pid for pid, m in manifest.items()}
        self.alias = {}
        self.eds = defaultdict(list)    # series -> [{edition, id, lin, name, start, end}]
        for pid, d in metas.items():
            for b in d.get("betsumei", []):
                self.alias.setdefault(seiki(b["go"]), b["series"])
            for k in d.get("keifu", []):
                st, en, src = self.period(pid, k)
                self.eds[k["series"]].append({"edition": k["edition"], "id": pid, "lin": "", "name": manifest[pid]["name"],
                                              "start": st, "end": en, "kikan_kara": src})
                for mh in k.get("mae_han", []):
                    self.eds[k["series"]].append({"edition": mh["edition"], "id": "", "lin": f"{k['series']}/{mh['edition']}",
                                                  "name": mh["name"], "start": mh.get("start_fy"), "end": mh.get("end_fy"),
                                                  "kikan_kara": "keifu"})

    def period(self, pid, k):
        """版の計画期間(西暦の年度): 計画のメタデータの kikan(年度) → manifest の start・end → 版のつながりの値。"""
        for it in self.metas.get(pid, {}).get("kikan", []):
            if it.get("tani") == "年度" and isinstance(it.get("start"), int) and isinstance(it.get("end"), int):
                return it["start"], it["end"], "kikan"
        m = self.manifest.get(pid, {})
        if isinstance(m.get("start"), int) and isinstance(m.get("end"), int):
            return 2018 + m["start"], 2018 + m["end"], "manifest"
        return k.get("start_fy"), k.get("end_fy"), "keifu"


def kijun_fy(d):
    """述べている側の計画の策定の年月(年月の項目のうち、いちばん新しいもの)と、その年度。"""
    yms = sorted(it["ym"] for it in d.get("sakutei", []) if _s(it.get("ym")))
    if not yms:
        return None, None
    ym = yms[-1]
    y = int(ym[:4])
    fy = y - 1 if len(ym) >= 7 and int(ym[5:7]) <= 3 else y
    return ym, fy


KIRI_RIYU = "策定の年月の年度が、相手の系列の版の切り替わり(前の版の終わりの年度か、次の版の初めの年度の前の年度)と重なり、版を決めない"


def kirikawari(eds, fy, pid):
    """版の切り替わり(§13.13): 策定の年月の年度 fy が、隣り合う2つの版の、前の版の終わりの年度か、次の版の初めの年度の前の年度に
    当たれば (前の版, 次の版)。系列のいちばん古い版の初めの年度の前の年度なら (None, その版)。述べている計画がどちらかの版なら None。"""
    han = sorted([e for e in eds if isinstance(e["start"], int)], key=lambda e: e["start"])
    if not han:
        return None
    pairs = [(None, han[0])] + list(zip(han, han[1:]))
    for v, n in pairs:
        if (v is not None and fy == v["end"]) or fy == n["start"] - 1:
            if pid in ((v or {}).get("id"), n["id"]):
                return None
            return v, n
    return None


def ate_aite(a, pid, d, ctx, lst=None, mae=False):
    """相手に id を当てる。(id か None, ate)。読み手が id を書いていれば、それを使う(dan yomite)。"""
    if a.get("id"):
        return a["id"], {"dan": "yomite"}
    if a.get("hakko") in ("国", "県"):
        return None, None
    y = seiki(a.get("yobikata", ""))
    if y in ctx.names and ctx.names[y] != pid:
        return ctx.names[y], {"dan": "seiki"}
    m = ED_RE.search(y)
    base = ED_RE.sub("", y)
    series = ctx.alias.get(base) or ctx.alias.get(base.replace("日野町", "", 1))
    if not series:
        return None, None
    eds = ctx.eds.get(series, [])
    if m:
        for e in eds:
            if e["edition"] == m.group(1):
                return (e["id"] or None), {"dan": "betsumei", "series": series, **({"lin": e["lin"]} if e["lin"] else {})}
        return None, {"dan": "betsumei", "series": series, "kekka": f"第{m.group(1)}の版が版のつながりに無い"}
    if len(eds) == 1 and not eds[0]["edition"]:
        e = eds[0]
        if e["id"] == pid:
            return None, None
        return (e["id"] or None), {"dan": "betsumei", "series": series}
    # 期の無い呼び方: 述べている側の策定の年月の時点で期間の中にある版、無ければその前でいちばん新しい版(段3)
    ym, fy = kijun_fy(d)
    cand = [e for e in eds if e["id"] != pid and isinstance(e["start"], int)]
    if mae:   # 前の計画: 自分より前に始まる版のうち、いちばん新しいもの
        own = [e for e in eds if e["id"] == pid]
        st = own[0]["start"] if own and isinstance(own[0]["start"], int) else fy
        cand = [e for e in cand if st is not None and e["start"] < st]
        pick = max(cand, key=lambda e: e["start"]) if cand else None
        why = "自分の計画期間より前に始まる版のうち、いちばん新しい版"
    else:
        if fy is None:
            return None, {"dan": "ki", "series": series, "kekka": "述べている側の策定の年月が無い"}
        kiri = kirikawari(eds, fy, pid)
        if kiri:
            mae_e, tsugi_e = kiri
            han = [e for e in (mae_e, tsugi_e) if e]
            riyu = KIRI_RIYU + ("。前の版は版のつながりに無い" if mae_e is None else "")
            return None, {"dan": "keiretsu", "series": series, "kijun": ym or "",
                          "kouho": [e["id"] or e["lin"] for e in han],
                          "kouho_kikan": [f"{e['start']}-{e['end'] if e['end'] is not None else ''}" for e in han],
                          "riyu": riyu}
        inn = [e for e in cand if e["start"] <= fy and (e["end"] is None or fy <= e["end"])]
        if inn:
            pick, why = max(inn, key=lambda e: e["start"]), "策定の年月の時点で計画期間の中にある版"
        else:
            bef = [e for e in cand if e["start"] <= fy]
            pick = max(bef, key=lambda e: e["start"]) if bef else None
            why = "策定の年月の時点で期間の中の版が無く、それより前でいちばん新しい版"
    if not pick:
        return None, {"dan": "ki", "series": series, "kekka": "当たる版が無い"}
    ate = {"dan": "ki", "series": series, "kijun": ym or "", "aite_kikan": f"{pick['start']}-{pick['end'] or ''}",
           "riyu": why, **({"lin": pick["lin"]} if pick["lin"] else {})}
    return (pick["id"] or None), ate


def ate_all(d, ctx):
    """メタデータの相手すべてに id を当て直す(読み手が書いた id はそのまま)。"""
    pid = d.get("id")
    for it in d.get("sogo", []):   # 総合計画の関連する個別計画は、版を決めず系列で持つ当て方(§13.8・§13.13 の最後の項)
        a = it.get("aite") if isinstance(it, dict) else None
        if isinstance(a, dict) and _s(a.get("yobikata")):
            a2 = ate_sogo(a["yobikata"], pid, ctx)
            a.clear()
            a.update(a2)
    for lst in ("kankei", "zengo"):
        for it in d.get(lst, []):
            a = it.get("aite")
            if not isinstance(a, dict):
                continue
            a2 = _aite_yomite(a)
            i, ate = ate_aite(a2, pid, d, ctx, lst, mae=(lst == "zengo" and it.get("mae_tsugi") == "mae"))
            a.clear()
            a.update(a2)
            if i:
                a["id"] = i
            if ate:
                a["ate"] = ate
    return d


def fill_derived(lst, it, pid=None, pages=None):
    """道具が原文の字から付ける欄(§13.1 の表の「道具」)。読み手の値は上書きする。"""
    if not isinstance(it, dict):
        return it
    if lst == "kankei" and _s(it.get("go")):
        it["shurui"] = kankei_shurui(it["go"], it.get("muki"))
    na_dogu = keika_na(it) if lst == "keika" else None
    if na_dogu:
        it["na"] = na_dogu
    if lst == "keika" and _s(it.get("na")):
        it["shurui"] = keika_shurui(it["na"])
    if lst == "konkyo" and it.get("hojo_na") == "":
        it.pop("hojo_na")    # 空の字は、欄を省いたのと同じ(§13.1)
    if lst in ("sakutei", "zengo") and _s(it.get("ji")):
        ym = read_ym(it["ji"])
        if ym:
            it["ym"] = ym
    if lst == "kikan" and _s(it.get("ji")):
        for k in ("start", "end", "tani", "go", "dogu_yomi"):
            it.pop(k, None)
        r = read_kikan(it["ji"])
        if r:
            it.update(r)
    if lst == "keika" and _s(it.get("inyo")):
        ji, jk, nen, notes = read_keika_jiki(it, pid, pages)
        it["jiki_ji"], it["jiki"] = ji, jk
        it.pop("nen_hikitsugi", None)
        it.pop("dogu_yomi", None)
        if nen:
            it["nen_hikitsugi"] = nen
        notes = ([NA_NOTE] if na_dogu else []) + notes
        if notes:
            it["dogu_yomi"] = notes
    return it


# ---------------------------------------------------------------- 台帳(§13.9)

def ledger_rows(d):
    rows = []
    for lst in LISTS:
        for i, it in enumerate(d.get(lst, [])):
            s = it["shutten"]
            src = f"{s['file']} p.{s['page']}" + (f"-{s['page_end']}" if s.get("page_end", s["page"]) != s["page"] else "")
            label, value = item_label(lst, it)
            r = {"tab": "meta", "block_no": str(i), "btype": f"meta.{lst}", "block_label": LIST_JA[lst],
                 "label": label, "value": value, "unit": "", "source": src}
            raw = "\x1f".join(r[c] for c in ("tab", "btype", "block_label", "label", "value", "unit", "source"))
            r["key"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
            r["_item"] = it
            rows.append(r)
    return rows


def item_label(lst, it):
    """台帳の label(項目の要点)と value(照らすもの = 原文の引用。見出しがあれば「見出し｜引用」)。"""
    a = it.get("aite") or {}
    aite = f"{a.get('id') or '-'}:{a.get('yobikata', '')}"
    if lst == "konkyo":
        label = f"{it['horei']}{it['jo']}" + (f"/{it['hojo_na']}" if it.get("hojo_na") else "")
    elif lst in ("hotei",):
        label = it["go"]
    elif lst == "jiko":
        label = "・".join(it["go"])
    elif lst == "kankei":
        label = f"{KANKEI_JA[it['shurui']]}/{it['go']}/{aite}"
    elif lst == "sakutei":
        label = f"{it['shu'] or '年月'}/{it['ji']}/{it['ym']}"
    elif lst == "kikan":
        label = f"{it['ji']}/{it.get('start') or ''}-{it.get('end') or ''}{it['tani']}"
    elif lst == "zengo":
        label = f"{'前の計画' if it['mae_tsugi'] == 'mae' else '次の計画'}/{aite}"
    elif lst == "keika":
        label = f"{KEIKA_JA[it['shurui']]}/{it['na']}/{it['jiki']}"
    elif lst == "sogo":
        label = f"{it['bunya_no']}{it['bunya']}/{aite}"
    else:
        raise ValueError(lst)
    m = it.get("midashi")
    if lst == "sogo":   # 引用を持たない。写した名前の字(intro の字)を照らすものにする(§13.9)
        value = it["aite"]["yobikata"]
    else:
        value = (f"{m['inyo']}｜" if isinstance(m, dict) else "") + it["inyo"]
    return label, value.replace("\t", " ").replace("\n", " ")


def write_ledger(pid, d, date):
    path = LEDGER_DIR / f"{pid}.tsv"
    old = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines()[2:]:
            c = line.split("\t")
            old[c[0]] = dict(zip(LEDGER_HEAD, c))
    out = ["\t".join(LEDGER_HEAD), LEDGER_COMMENT]
    for r in ledger_rows(d):
        o = old.get(r["key"])
        it = r.pop("_item")
        if o and o["reviewer"] and not o["reviewer"].startswith("auto:"):
            r.update(checked=o["checked"], reviewer=o["reviewer"], date=o["date"], note=o["note"])
        elif it.get("kihyo") == "dash":   # 原典との照合は未了。checked と reviewer は空(§13.9)
            same = o and o["note"] == dash_note(pid, it)
            r.update(checked="", reviewer="", date=o["date"] if same else date, note=dash_note(pid, it))
        elif o:
            r.update(checked=o["checked"], reviewer=o["reviewer"], date=o["date"], note=o["note"])
        else:
            r.update(checked="✓", reviewer="auto:ai", date=date, note=LEDGER_NOTE)
        out.append("\t".join(r[c] for c in LEDGER_HEAD))
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def check_ledger(pid, d):
    """台帳の行がメタデータの項目と1対1か(§13.9)。誤りの文の並び。"""
    path = LEDGER_DIR / f"{pid}.tsv"
    want = {r["key"] for r in ledger_rows(d)}
    if not path.exists():
        return [] if not want else [f"台帳 {path.relative_to(ROOT)} が無い(項目 {len(want)})"]
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].split("\t") != LEDGER_HEAD:
        return [f"台帳の見出しが {LEDGER_HEAD} でない"]
    have = [line.split("\t")[0] for line in lines[2:] if line]
    errs = []
    if set(have) != want or len(have) != len(want):
        errs.append(f"台帳の行とメタデータの項目が合わない(台帳 {len(have)} 行、項目 {len(want)}。"
                    f"台帳だけ {len(set(have) - want)}、項目だけ {len(want - set(have))})")
    return errs


# ---------------------------------------------------------------- 照合の一覧(§13.11)

def load_all_meta():
    out = {}
    for p in sorted(META_DIR.glob("*.json")):
        if p.stem.startswith("_"):
            continue
        out[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    return out


def _src(pid, it):
    s = it["shutten"]
    return f"{pid}/{s['file']} p.{s['page']}" + (f"-{s['page_end']}" if s.get("page_end", s["page"]) != s["page"] else "")


def ichiran(metas, manifest):
    """照合の一覧の行(ファイル名 → 行の並び)。"""
    rel = []   # (kara, shurui, go, aite_id, yobikata, hakko, shutten)
    for pid, d in metas.items():
        for it in d.get("kankei", []):
            a = it["aite"]
            rel.append((pid, it["shurui"], it["go"], a.get("id", ""), a["yobikata"], a.get("hakko", ""), _src(pid, it)))
        for it in d.get("zengo", []):
            a = it["aite"]
            rel.append((pid, it["mae_tsugi"], "", a.get("id", ""), a["yobikata"], a.get("hakko", ""), _src(pid, it)))
        for it in d.get("sogo", []):
            a = it["aite"]
            rel.append((pid, "sogo:" + it["bunya_no"], it["bunya"], a.get("id", ""), a["yobikata"], a.get("hakko", ""), _src(pid, it)))
    by_pair = defaultdict(set)
    for r in rel:
        if r[3]:
            by_pair[(r[0], r[3])].add(r[1])
    kankei = [["kara", "shurui", "shurui_ja", "go", "aite_id", "aite_yobikata", "hakko", "gyaku", "shutten"]]
    for r in sorted(rel):
        gy = ""
        if r[3] and r[3] in metas:
            back = sorted(by_pair.get((r[3], r[0]), set()))
            g = metas[r[3]].get("genten")
            gy = ",".join(back) if back else ("(相手は述べていない)" if g == "あり" else f"(相手の原典は{g})")
        ja = KANKEI_JA.get(r[1], {"mae": "前の計画", "tsugi": "次の計画"}.get(r[1], "総合計画の分野"))
        kankei.append([r[0], r[1], ja, r[2], r[3], r[4], r[5], gy, r[6]])
    nashi = [["kara", "shurui", "aite_yobikata", "hakko", "shutten"]]
    for r in sorted(rel):
        if not r[3]:
            nashi.append([r[0], r[1], r[4], r[5], r[6]])
    mujun = [["a", "b", "a_no_noberikata", "b_no_noberikata", "riyu"]]
    done = set()
    for (a, b), ks in sorted(by_pair.items()):
        if (b, a) in done or (b, a) not in by_pair:
            continue
        done.add((a, b))
        kb = by_pair[(b, a)]
        why = []
        for k in ks:
            if k in ("joui", "kai") and k in kb:
                why.append(f"両方が相手を{KANKEI_JA[k]}と述べる")
            if k in ("mae", "tsugi") and k in kb:
                why.append(f"両方が相手を{'前の計画' if k == 'mae' else '次の計画'}と述べる")
        if why:
            mujun.append([a, b, ",".join(sorted(ks)), ",".join(sorted(kb)), "・".join(sorted(set(why)))])
    kikan = [["id", "keikaku_ji", "keikaku_start", "keikaku_end", "tani", "manifest_start", "manifest_end", "periodNote", "hantei", "shutten"]]
    for pid in manifest:
        m = manifest[pid]
        ms = 2018 + m["start"] if isinstance(m.get("start"), int) else ""
        me = 2018 + m["end"] if isinstance(m.get("end"), int) else ""
        d = metas.get(pid, {})
        its = d.get("kikan", [])
        if not its:
            why = {"文字なし": "原典の文字なし", "文書なし": "原典の文書なし"}.get(d.get("genten"), "計画の文字に記載を見つけていない")
            kikan.append([pid, "", "", "", "", ms, me, m.get("periodNote", ""), why, ""])
            continue
        for it in its:
            if ms == "" and me == "":
                h = "manifest に start・end が無い"
            elif it["tani"] == "年月日":
                h = "計画は年月日で書いている(比べない)"
            elif it["tani"] != "年度":
                h = "計画は「年」で書いている(比べない)"
            elif it.get("end") is None or it.get("start") is None:
                k, v = ("start", ms) if it.get("end") is None else ("end", me)
                h = f"計画は{'初め' if k == 'start' else '終わり'}の年度だけを述べている(" + ("一致" if it.get(k) == (v or None) else "不一致") + ")"
            else:
                h = "一致" if (it.get("start"), it.get("end")) == (ms or None, me or None) else "不一致"
            kikan.append([pid, it["ji"], it.get("start") or "", it.get("end") or "", it["tani"], ms, me,
                          m.get("periodNote", ""), h, _src(pid, it)])
    return {"kankei.tsv": kankei, "aite-nashi.tsv": nashi, "mujun.tsv": mujun, "kikan.tsv": kikan}


def name_key(s):
    """計画の名前を当てるための字(§13.8): NFKC・空白を除く・「日野町」と期(第N期・第N次)と「」を除く。"""
    n = re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))
    n = re.sub(r"\(?第\d+[期次]\)?", "", n.replace("日野町", ""))
    return n.replace("「", "").replace("」", "")


# ---------------------------------------------------------------- 総合計画の関連する個別計画(§13.8)

SOGO_H = "関連する個別計画"     # programs の intro の見出し
SOGO_PLANS = ("sogo6",)          # 写す決まりがある計画(§13.8)。ほかの計画では止まる
SOGO_INTRO_NASHI = "照合表に行なし"
FOCUS = "要人確認:"              # audit_autocheck.py と同じ


def kenshu_jotai(pid):
    """計画の検収が完了しているか(§13.8)。audit_autocheck.py <id> --status と同じ判定を、照合表 build/audit/<id>.tsv・
    台帳 data/audit_log/<id>.tsv・段3の記録 data/source_issues/<id>.tsv から行う。(完了か, 状態の文)。"""
    sys.path.insert(0, str(ROOT / "tools"))
    import audit_worksheet as aw  # noqa: E402
    try:
        rows = aw.read_audit(pid)
        led = {r["key"]: r for r in aw.read_ledger(pid)}
    except Exception as ex:   # 照合表か台帳が無い
        return False, f"{pid}: {ex}"
    un = [r for r in rows if r["key"] not in led or led[r["key"]]["checked"] != "✓"]
    focus = [led[r["key"]] for r in rows if r["key"] in led and led[r["key"]]["note"].startswith(FOCUS)]
    pending = [L for L in focus if L["checked"] != "✓" or L["reviewer"].startswith("auto:")]
    issues = ROOT / "data" / "source_issues" / f"{pid}.tsv"
    undecided = None
    if issues.exists():
        undecided = sum(1 for ln in issues.read_text(encoding="utf-8").splitlines()[1:] if ln.split("\t")[7] == "未判断")
    done = not un and not pending and undecided == 0
    msg = (f"{pid}: 照合表 {len(rows)} 行 / 未検収 {len(un)} / 要人確認 {len(focus)}(うち未了 {len(pending)}) / 段3の未判断 "
           + (f"{undecided} 件" if undecided is not None else "(記録なし)") + (" / 完了" if done else " / 未完了"))
    return done, msg


def ate_sogo(name, pid, ctx):
    """関連する個別計画の名前の相手(§13.8): 段1(seiki)・段2(betsumei)で当て、期の無い呼び方で版が2つ以上ある系列は、
    版を決めず系列(dan keiretsu)とし、いまの版の id を候補(kouho)に添える。当たらなければ呼び方だけ。"""
    a = {"yobikata": name}
    y = seiki(name)
    if y in ctx.names and ctx.names[y] != pid:
        a.update(id=ctx.names[y], ate={"dan": "seiki"})
        return a
    m = ED_RE.search(y)
    base = ED_RE.sub("", y)
    ser = ctx.alias.get(base) or ctx.alias.get(base.replace("日野町", "", 1))
    if not ser:
        return a
    eds = ctx.eds.get(ser, [])
    if m:
        hit = [e for e in eds if e["edition"] == m.group(1)]
        if not hit:
            a["ate"] = {"dan": "betsumei", "series": ser, "kekka": f"第{m.group(1)}の版が版のつながりに無い"}
            return a
        e = hit[0]
    elif len(eds) == 1 and not eds[0]["edition"]:
        e = eds[0]
    else:
        cur = [e for e in eds if e["id"]]
        a["ate"] = {"dan": "keiretsu", "series": ser}
        if cur:
            a["ate"]["kouho"] = max(cur, key=lambda e: int(e["edition"] or 0))["id"]
        return a
    if e["id"] and e["id"] != pid:
        a["id"] = e["id"]
    a["ate"] = {"dan": "betsumei", "series": ser, **({"lin": e["lin"]} if e["lin"] else {})}
    return a


def sogo_items(pid, ctx):
    """ダッシュボードのデータ data/plans/<id>.json の programs の intro「関連する個別計画」から、sogo の項目を写す(§13.8)。
    [(項目, 分野の中の順, ブロックの source)]。intro の並びのまま。"""
    sys.path.insert(0, str(ROOT / "tools"))
    import pdf_pages  # noqa: E402
    plan = json.loads((ROOT / "data" / "plans" / f"{pid}.json").read_text(encoding="utf-8"))
    srcs = {x["id"]: x for x in plan.get("sources", [])}
    led = []
    lp = ROOT / "data" / "audit_log" / f"{pid}.tsv"
    for line in lp.read_text(encoding="utf-8").splitlines()[2:]:
        c = line.split("\t")
        if len(c) == len(LEDGER_HEAD):
            led.append(dict(zip(LEDGER_HEAD, c)))
    out = []
    for t in plan["tabs"]:
        for bno, b in enumerate(t["blocks"]):
            if b.get("type") != "programs":
                continue
            same = [r for r in led if r["tab"] == t["id"] and r["block_no"] == str(bno) and r["source"] == b["source"]]
            jig = [r for r in same if r["btype"] == "programs" and r["label"] == "事業数"]
            for g in b["groups"]:
                for x in [g] + g.get("subgroups", []):
                    for e in x.get("intro", []) or []:
                        if e.get("h") != SOGO_H:
                            continue
                        sid = b["source"].split(" ")[0]
                        src = srcs.get(sid)
                        pl = pdf_pages.page_list(b["source"])
                        if not src or not pl:
                            raise ValueError(f"{pid} {t['id']} ブロック {bno}: 出典 {b['source']!r} が sources に無いかページが無い")
                        pp = [pdf_pages.pdf_page(n, src.get("pdf_page_offset", 0), src.get("pdf_page_offsets")) for n in pl]
                        if None in pp or len(pp) > 2 or pp != list(range(pp[0], pp[0] + len(pp))):
                            raise ValueError(f"{pid} {t['id']} ブロック {bno}: 出典 {b['source']!r} を PDF の1〜2ページに換えられない")
                        shutten = {"file": Path(src["pdf"]).name if src.get("pdf") else f"{sid}.pdf", "page": pp[0]}
                        if len(pp) == 2:
                            shutten["page_end"] = pp[1]
                        for j, name in enumerate(e["b"].split("／"), 1):
                            ari = [r for r in same if SOGO_H in r["label"] or e["b"] in (r["value"], r["label"])]
                            intro = SOGO_INTRO_NASHI if not ari else \
                                "照合表に行あり(" + ",".join(f"{r['checked'] or '未'}{r['reviewer']}" for r in ari) + ")"
                            ken = {"intro": intro,
                                   "jigyosu": {"checked": jig[0]["checked"], "reviewer": jig[0]["reviewer"], "date": jig[0]["date"]}
                                   if jig else None}
                            it = {"bunya_no": g["no"], "bunya": g["name"], "aite": ate_sogo(name, pid, ctx),
                                  "shutten": shutten, "kihyo": "dash", "kenshu": ken}
                            out.append((it, j, b["source"]))
    return out


def kenshu_ji(ken):
    """kenshu を一覧と台帳の note の字にする。"""
    j = ken.get("jigyosu")
    rv = (j or {}).get("reviewer", "")
    jj = ("人の確認 " + rv + (f" {j['date']}" if j.get("date") else "")) if rv and not rv.startswith("auto:") \
        else ((f"{j.get('checked') or '未検収'} {rv}".strip()) if j else "台帳に行なし")
    return ken["intro"], jj


def dash_note(pid, it):
    intro, jj = kenshu_ji(it["kenshu"])
    k = "に行が無く" if intro == SOGO_INTRO_NASHI else f"では {intro}"
    return (f"{pid}.json の intro の字を写した(kihyo dash)。intro の字は計画の照合表{k}、原典の字との照合は未了。"
            f"同じブロックの事業数の行は{jj}")


def check_sogo(d, ctx):
    """sogo の項目の検証(§13.8・§13.4 の4): 写すもとの計画の検収が完了していること、項目が intro から写したものと1対1で同じこと。"""
    pid = d.get("id")
    if pid not in SOGO_PLANS:
        return [("$.sogo", f"sogo を写す決まりがあるのは {SOGO_PLANS} だけ(§13.8): {pid}")]
    done, msg = kenshu_jotai(pid)
    if not done:
        return [("$.sogo", f"検収が完了していない計画からは sogo を写さない(§13.8): {msg}")]
    want = [it for it, _, _ in sogo_items(pid, ctx)]
    have = d["sogo"]
    errs = []
    if len(have) != len(want):
        errs.append(("$.sogo", f"項目の数 {len(have)} が、{pid}.json の intro から写したもの {len(want)} と違う(--sogo で写し直す)"))
    for i, (h, w) in enumerate(zip(have, want)):
        if h != w:
            diff = sorted(k for k in set(h) | set(w) if h.get(k) != w.get(k)) if isinstance(h, dict) else ["項目"]
            errs.append((f"$.sogo[{i}]", f"{pid}.json の intro から写したものと違う({','.join(diff)}。--sogo で写し直す)"))
    return errs


def sogo6_kobetsu(manifest, metas):
    """第６次日野町総合計画の分野ごとの「関連する個別計画」の表(§13.8)。メタデータの sogo と同じ決まりで、sogo6.json の intro から作る。"""
    rows = [["bunya_no", "bunya", "jun", "yobikata", "id", "dan", "series", "kouho", "shutten", "kenshu"]]
    for it, j, src in sogo_items("sogo6", AteCtx(manifest, metas)):
        a = it["aite"]
        at = a.get("ate") or {}
        intro, jj = kenshu_ji(it["kenshu"])
        rows.append([it["bunya_no"], it["bunya"], j, a["yobikata"], a.get("id", ""), at.get("dan", ""), at.get("series", ""),
                     at.get("kouho", ""), f"sogo6.json {src}", f"{intro}(同じブロックの事業数の行は{jj})"])
    return rows


def cmd_sogo(pid, date):
    """§13.8: 検収の完了した計画のダッシュボードのデータから sogo を写し、メタデータと台帳を書く。"""
    done, msg = kenshu_jotai(pid)
    print(msg)
    if not done:
        print(f"止める: {pid} の検収が完了していないので、ダッシュボードのデータから写さない(§13.8)")
        return 1
    if pid not in SOGO_PLANS:
        print(f"止める: {pid} には写す決まりが無い(いまの決まりは {SOGO_PLANS} の intro「{SOGO_H}」だけ。§13.8)")
        return 1
    manifest, metas = load_manifest(), load_all_meta()
    d = metas[pid]
    d["sogo"] = [it for it, _, _ in sogo_items(pid, AteCtx(manifest, metas))]
    errs = validate(d, META_DIR / f"{pid}.json", None, manifest, None, AteCtx(manifest, metas))
    if errs:
        for w, m in errs:
            print(f"NG {pid} {w}: {m}")
        return 1
    (META_DIR / f"{pid}.json").write_text(dump(order(d)), encoding="utf-8")
    write_ledger(pid, d, date)
    its = d["sogo"]
    c = Counter("id" if it["aite"].get("id") else ("keiretsu" if (it["aite"].get("ate") or {}).get("dan") == "keiretsu"
                else ("lin" if (it["aite"].get("ate") or {}).get("lin") else "nashi")) for it in its)
    print(f"{pid}: sogo {len(its)} 項目を写した(分野 {len({it['bunya_no'] for it in its})}。id が当たった {c['id']}、"
          f"系列だけ {c['keiretsu']}、前の版 {c['lin']}、当たらない {c['nashi']})")
    return 0


def machi_nashi(metas, sogo_rows):
    """id も版(lin)も当たらない、町の計画の呼び方の一覧(§13.13 の段4)。計画の台帳に足す候補として人が見る。
    発行者が県・国・その他のもの、名前に「県」「国」「滋賀県」「東近江」を含むもの、条例、系列まで当てたもの(dan keiretsu)は除く。"""
    by = defaultdict(lambda: {"kara": set(), "shutten": []})
    skip = re.compile(r"県|国の|全国|国土交通|厚生労働|総務省|東近江|条例|大綱|憲章|区域の整備|法$")
    ctx = AteCtx(load_manifest(), metas)
    own = {pid: {k["series"] for k in d.get("keifu", [])} for pid, d in metas.items()}
    for pid, d in metas.items():
        for lst in ("kankei", "zengo"):
            for it in d.get(lst, []):
                a = it["aite"]
                at = a.get("ate") or {}
                if a.get("id") or at.get("lin") or at.get("dan") == "keiretsu" or a.get("hakko") in ("国", "県", "その他"):
                    continue
                if skip.search(a["yobikata"]):
                    continue
                k = seiki(a["yobikata"])
                ser = ctx.alias.get(ED_RE.sub("", k))
                if ser and ser in own.get(pid, set()):
                    k += "(前の版)"
                    by[k]["shu"] = "述べている計画の系列の前の版(版のつながりに無い)"
                by[k]["kara"].add(pid)
                by[k]["shutten"].append(_src(pid, it))
                by[k].setdefault("yobikata", a["yobikata"])
    for r in sogo_rows[1:]:
        if r[4] or r[5] or skip.search(r[3]):
            continue
        k = seiki(r[3])
        by[k]["kara"].add("sogo6(関連する個別計画)")
        by[k]["shutten"].append(r[8])
        by[k].setdefault("yobikata", r[3])
    rows = [["yobikata", "kazu", "kara", "shu", "shutten"]]
    for k, v in sorted(by.items(), key=lambda x: (bool(x[1].get("shu")), -len(x[1]["shutten"]), x[0])):
        rows.append([v["yobikata"], len(v["shutten"]), ",".join(sorted(v["kara"])), v.get("shu", ""), " ".join(v["shutten"])])
    return rows


def cmd_ichiran():
    tables = ichiran(load_all_meta(), load_manifest())
    tables["sogo6-kobetsu.tsv"] = sogo6_kobetsu(load_manifest(), load_all_meta())
    tables["machi-nashi.tsv"] = machi_nashi(load_all_meta(), tables["sogo6-kobetsu.tsv"])
    BUILD.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        (BUILD / name).write_text("".join("\t".join(str(c) for c in r) + "\n" for r in rows), encoding="utf-8")
        print(f"{(BUILD / name).relative_to(ROOT)}: {len(rows) - 1} 行")
    return 0


# ---------------------------------------------------------------- 骨組み

def cmd_hino_ronten(src):
    """hino-ronten の版のつながり(ref/lineage.tsv)と別名の辞書(ref/aliases.tsv)のうち、依頼者が確定した行を、計画のメタデータの
    keifu と betsumei に、出どころの印を付けて入れる(§13.13)。除外の語と文脈語は入れない。"""
    import subprocess
    sha = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()[:7]
    with open(src / "ref" / "lineage.tsv", encoding="utf-8") as f:
        lin = list(csv.DictReader(f, delimiter="\t"))
    with open(src / "ref" / "aliases.tsv", encoding="utf-8") as f:
        ali = list(csv.DictReader(f, delimiter="\t"))
    manifest, metas = load_manifest(), load_all_meta()
    edn = lambda e: int(e) if e.isdigit() else 0
    owner = {}   # series -> いちばん新しい版の計画の id
    for r in lin:
        if r["plan"] and (r["series"] not in owner or edn(r["edition"]) >= edn(owner[r["series"]][1])):
            owner[r["series"]] = (r["plan"], r["edition"])
    fy = lambda v: int(v) if v.strip().isdigit() else None
    for pid, d in metas.items():
        d["keifu"], d["betsumei"] = [], []
    for r in lin:
        if not r["plan"] or r["plan"] not in metas:
            continue
        k = {"series": r["series"], "edition": r["edition"], "name": r["name"], "start_fy": fy(r["start_fy"]),
             "end_fy": fy(r["end_fy"]), "dedokoro": f"hino-ronten ref/lineage.tsv {sha}({DEDOKORO})"}
        if owner.get(r["series"], (None,))[0] == r["plan"] and owner[r["series"]][1] == r["edition"]:
            k["mae_han"] = [{"edition": x["edition"], "name": x["name"], "start_fy": fy(x["start_fy"]), "end_fy": fy(x["end_fy"]),
                             "source": x["source"]} for x in lin if x["series"] == r["series"] and not x["plan"]]
        metas[r["plan"]]["keifu"].append(k)
    for a in ali:
        if a["kind"] not in ("正式名", "略称") or a["series"] not in owner:
            continue
        metas[owner[a["series"]][0]]["betsumei"].append({"go": a["term"], "kind": a["kind"], "series": a["series"],
                                                          "dedokoro": f"hino-ronten ref/aliases.tsv {sha}({DEDOKORO})"})
    for pid, d in metas.items():
        if not d["keifu"]:
            d.pop("keifu")
        if not d["betsumei"]:
            d.pop("betsumei")
        (META_DIR / f"{pid}.json").write_text(dump(order(d)), encoding="utf-8")
    print(f"hino-ronten {sha}: 版のつながり {sum(len(d.get('keifu', [])) for d in metas.values())}、"
          f"別名 {sum(len(d.get('betsumei', [])) for d in metas.values())} を入れた")
    return 0


TOP_ORDER = ["schema", "id", "genten", "files", "zu_yomenai", "keifu", "betsumei", *LISTS]


def order(d):
    return {k: d[k] for k in TOP_ORDER if k in d} | {k: v for k, v in d.items() if k not in TOP_ORDER}


def cmd_ate(date):
    """全部の計画のメタデータの相手に id を当て直し、台帳を作り直す(§13.13)。"""
    manifest, metas = load_manifest(), load_all_meta()
    ctx = AteCtx(manifest, metas)
    n = 0
    for pid, d in metas.items():
        before = dump(d)
        ate_all(d, ctx)
        if dump(d) != before:
            (META_DIR / f"{pid}.json").write_text(dump(order(d)), encoding="utf-8")
            if any(d.get(l) for l in LISTS):
                write_ledger(pid, d, date)
            n += 1
    print(f"当て直した計画: {n}")
    return 0


def cmd_init():
    manifest, index = load_manifest(), load_index()
    META_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for pid in manifest:
        p = META_DIR / f"{pid}.json"
        if p.exists():
            continue
        files = default_files(pid, index)
        d = {"schema": SCHEMA, "id": pid, "genten": default_genten(files, index, pid), "files": files,
             "zu_yomenai": 0, **{k: [] for k in LISTS}}
        p.write_text(dump(d), encoding="utf-8")
        n += 1
    print(f"骨組みを作った: {n} 計画")
    return 0


def dump(d):
    return json.dumps(d, ensure_ascii=False, indent=1) + "\n"


# ---------------------------------------------------------------- 材料と束と指示の文(§13.10)

def zairyo_pages(pid, d, pages, kimari=1):
    """材料にするページ: [(file, [ページ番号])]。kimari は材料の決まりの番号(材料の記録 zairyo.tsv の kimari)。"""
    fl = [f["file"] for f in d["files"] if f["yomu"]]
    raws = {f: pages.get(pid, f, "text_raw") or [] for f in fl}
    whole = sum(len(norm(x)) for r in raws.values() for x in r) <= ZAIRYO_WHOLE
    left, out = ZAIRYO_HEAD, []
    for f in fl:
        raw = raws[f]
        if whole:
            sel = set(range(1, len(raw) + 1))
        else:
            head = set(range(1, min(left, len(raw)) + 1))
            left -= len(head)
            hit = {i + 1 for i, t in enumerate(raw) if ZAIRYO_KEY.search(norm(t))}
            nxt = {i + 2 for i, t in enumerate(raw) if ZAIRYO_KEIKA.search(norm(t))}   # 経過の表は次のページへ続くことがある
            sel = head | hit | nxt | {1}
            if kimari >= 2:
                sel |= {i + 1 for i, t in enumerate(raw) if ZAIRYO_KEY2.search(norm(t))}
                sel |= {i + 2 for i, t in enumerate(raw) if re.search(r"開催概要|開催経過|開催状況", norm(t))}
                for i, t in enumerate(raw):
                    if ZAIRYO_SHO.search(norm(t)[:400]):
                        sel |= set(range(i + 1, i + 2 + ZAIRYO_SHO_PAGES))
        out.append((f, sorted(q for q in sel if 1 <= q <= len(raw))))
    return out


def zairyo_text(pid, d, manifest, pages, kimari=1):
    m = manifest[pid]
    lines = [f"########## 計画 {pid} 「{m['name']}」", "読むファイル(この材料に入れたページ):"]
    sel = zairyo_pages(pid, d, pages, kimari)
    for f, ps in sel:
        lines.append(f"  {f}: {len(ps)} / {pages.count(pid, f)} ページ")
    for f in d["files"]:
        if not f["yomu"]:
            lines.append(f"  (読まない) {f['file']}: {f['riyu']}")
    for f, ps in sel:
        raw = pages.get(pid, f, "text_raw")
        for q in ps:
            lines.append(f"========== {pid} / {f} p.{q} (data/text_raw)")
            lines.append(raw[q - 1].rstrip("\n"))
    return "\n".join(lines) + "\n"


def make_taba(metas, manifest, pages):
    sizes = {}
    for pid in manifest:
        d = metas.get(pid)
        if not d or d["genten"] != "あり":
            continue
        sizes[pid] = len(zairyo_text(pid, d, manifest, pages))
    taba = [[p for p in TABA0 if p in sizes]]
    cur, n = [], 0
    for pid in manifest:
        if pid not in sizes or pid in TABA0:
            continue
        if cur and n + sizes[pid] > TABA_MAX:
            taba.append(cur)
            cur, n = [], 0
        cur.append(pid)
        n += sizes[pid]
    if cur:
        taba.append(cur)
    return taba, sizes


def plan_table(manifest):
    rows = ["| id | 名前 |", "| --- | --- |"]
    for pid, m in manifest.items():
        rows.append(f"| {pid} | {m['name']} |")
    return "\n".join(rows)


SHIJI = """# 計画のメタデータの読み取り(束 {taba}・読み手 {yomite})

あなたは、滋賀県日野町の計画の原典の文字から、計画が自分について述べていることを、決まった形で取り出す読み手です。
同じ材料を、別の読み手がもう1人、別々に読みます。2人の読みが同じ項目だけが使われます。推し量って埋めないでください。
やりとりと出力の字は日本語です。

## 読むもの
- 材料: `{zairyo}`(sha256 `{sha}`)。計画ごとに、原典の文字(`data/text_raw`)の、選んだページを並べたものです。
  見出しの `========== <id> / <ファイル> p.<n>` の n が、出典に書く PDF のページです。
- 文が切れて読みにくいときは、同じページを `{root}/data/text/<id>/<ファイル名の .pdf を .txt にしたもの>` でも読んでかまいません
  (改ページ `\\f` で区切られ、n 番目の区切りの前が n ページ目)。材料に無いページは読まないでください。
- この指示の文。

## 開かないもの
- もう1人の読み手の出力(`{yomi}/out/` の、あなたのもの以外)と、一時フォルダ `{yomi}/tmp-{other}-{taba}/`。{mae}
- `{root}/data/meta/`、`{root}/data/plans/`、`{root}/build/`、`{yomi}/chigai-*`。
- インターネット。

## 書き出す先と形
- 書き出す先: `{out}`(JSON。UTF-8)。作業の途中のファイルは `{tmp}/` に置いてかまいません。
- 書いたら、次の命令で形と引用を確かめ、誤りが0になるまで直してください(何も書き換えない命令です)。
  `python3 {root}/tools/keikaku_meta.py --check-out {out}`

```json
{{
  "taba": "{taba}", "yomite": "{yomite}", "zairyo_sha256": "{sha}",
  "keikaku": {{
    "<計画の id>": {{
      "zu_yomenai": 0,
      "konkyo": [], "hotei": [], "jiko": [], "kankei": [], "sakutei": [], "kikan": [], "zengo": [], "keika": [], "sogo": [],
      "memo": "迷ったこと(無ければ空)"
    }}
  }}
}}
```
束の計画はすべて書いてください(項目が無い計画も、空の配列で)。束の計画: {plans}

## どの項目にも付けるもの
- `"shutten": {{"file": "<ファイル名(.pdf まで)>", "page": <PDF のページの整数>}}`。文がページをまたぐときだけ `"page_end": <page+1>`。
- `"inyo": "<原文の引用>"`: その項目を述べている文を、材料の字のまま写す。改行は除いてつなぐ。字は直さない(全角・半角・空白もそのまま
  でよい。照合では NFKC と空白の除去をしてから比べる)。
  - 文(「。」まで)1つを、文の頭から「。」まで写す。1つの文が長くて 200 字を超えるときは、その項目の字を含む、読点(、)で区切った部分を
    頭から写し、200 字以内にする。
  - 表(策定の経過の表など)の行は、その行の字を、材料の並びのまま(日付・名前・内容の順で出ているなら、その順)写す。
  - 引用は、出典のページの字に、正規化してそのまま入っていなければならない(確かめの命令が調べる)。
- 値の欄の字は、引用の中の字のまま写す(言い換えない。「第６次」を「第6次」にしない)。

## 取り出す項目
計画が**自分について**述べていることと、計画が名前を挙げたほかの計画をどう述べているかを取ります。原典が述べていないことは書きません。
- 取る文は、計画の冒頭の節(はじめに・策定の背景や趣旨・計画の位置付け・計画の期間・策定の体制・計画の推進や見直し)、
  本文の「上位・関連計画」の章(見出しが「上位・関連計画」「上位計画」「関連計画の整理」など)、資料編の策定の経過の表と、
  策定委員会・協議会などの開催の表にあるものです。施策・事業の中で、ほかの計画に触れた文(「〇〇計画に基づき施設を改修します」)は取りません。
- 図の中の字は、材料の字に出ていても、どの相手にどの言葉が掛かるかが字の並びだけで決まらないときは取りません。
  取らなかった図の中の相手の名前の数を `zu_yomenai` に書きます(参考の値で、2人の読みの照合には使いません)。

1. `konkyo`(根拠の法令): 計画を作る根拠として計画が挙げる法令と条。
   `{{"horei": "法令の名前", "jo": "条(原文の字。項まで書かれていれば項まで。例「第 117 条第１項」。条が無ければ \"\")", "hojo_na": "法令の上での計画の名前(書かれていれば。無ければ欄を書かない)"}}`
   - 取るのは、計画を作る根拠の条だけ。基本指針や大綱の根拠の条、計画の中の会議を置く根拠の条は取らない。
   - 1つの文に法令が2つ以上あれば、法令ごとに1項目(同じ引用でよい)。同じ法令の同じ条を、同じ文から2回取らない。
   - 「同法第60条」のように名前が前の文にあるときは、horei に前の文の名前を書く(同じページにあること)。
2. `hotei`(法定か任意か): 計画が自分を「法定計画」「任意の計画」などと述べている字。`{{"go": "字"}}`。
3. `jiko`(自分の位置): 計画が自分の位置や性格を述べた文。「〇〇として位置付けます」「〇〇計画です」「〇〇に該当する」のほか、
   「〇〇として策定します」「〇〇として作成します」「〇〇の指針となるものです」「〇〇の計画となります」も取る。
   `{{"go": ["位置を述べた言葉", ...]}}`。go には、「として位置付け」「として策定」「です」「に該当する」「となる」などの直前にある、
   計画・プラン・方針・指針などで終わる言葉を、その前の最も近い読点(、)の後から写す(例「当町の文化財行政に係る総合的かつ最上位の計画」)。
4. `kankei`(ほかの計画との関係): 計画が、名前を挙げた相手(計画・大綱・指針・方針・ビジョン・条例・憲章、計画が「連携した計画とする」と
   述べた目標(MLGs など))との関係を述べた文。協定は相手にしない。
   `{{"go": "関係の言葉", "muki": "aite|jibun", "aite": {{...}}}}`
   - go には、次の表の字のどれかを、引用に出ているとおりに、表の字の分だけ書く:
     上位・関連・最上位・上位・下位・一体・勘案・即・適合・整合・連携・基づ・基本と・踏まえ・ふまえ・継承・引き継・関連。
     表の字が無い言葉(「尊重」「参酌」「準拠」「沿っ」「考慮」「調和」「踏襲」「該当」「包含」など)は、その言葉の漢字の部分を書く。
   - 「上位・関連計画」の章の見出しのように、上位と関連をまとめて書いてあるときは、種類を分けず go を「上位・関連」とする(muki は書かない)。
     冒頭の位置付けの節の文で同じ相手を述べていれば、その文からも別の項目として取る(両方を持つ)。
   - 1つの文に相手や言葉が2つ以上あれば、相手と言葉の組ごとに1項目にする(同じ引用でよい)。「連携・整合を図る」は「連携」と「整合」の2項目。
     「最上位計画である〇〇との整合を図った」は、「最上位」と「整合」の2項目。
   - ほかの計画の性格を述べた文(「町の最上位計画である「第６次日野町総合計画」では、…」)も、その相手を計画がどう述べたかとして取る
     (この例は go「最上位」)。
   - `muki` は、go が「上位」か「下位」のときだけ書く。言葉が相手の位置を述べるなら `aite`(例「〇〇を上位計画とし」「上位計画である〇〇」)、
     自分の位置を述べるなら `jibun`(例「〇〇の上位計画とし」)。
   - 見出し(例「２）上位計画」「３）関連計画」「（2）日野町の上位・関連計画」)の下に相手が並び、関係の言葉が見出しにしかないときは、
     `"midashi": {{"page": <見出しのあるページ>, "inyo": "見出しの字"}}` を足し、inyo には相手の行(例「②第３期 日野町教育振興基本計画」)を写す。
   - 名前を挙げない相手(「関連する計画」「各分野の個別計画」だけ)は取らない。
5. `sakutei`(策定・改定の年月): `{{"shu": "年月に付いた字(策定・改定・改訂・一部改正・作成など。表紙の年月だけで字が無ければ \"\")", "ji": "年月の原文の字(例「令和７年３月」。日まで書かれていても年月まで)"}}`
   - 表紙(読むファイルの最初のファイルの p.1)の年月を取る。表紙に策定と改定の2つがあれば2項目。inyo は、その年月の字と、続く「策定」などの字だけ。
   - 表紙に無い年月で、本文が「この計画を〇年〇月に策定」と述べるものも取る(あいさつ文の日付は取らない)。
   - 前の期の計画の策定の年月(「平成31年に策定した〇〇」)は、ここではなく zengo に書く。
   - 年月の数は道具が ji から読みます。書かなくてよい。
6. `kikan`(計画期間): 計画が自分の期間を述べた文。`{{"ji": "期間の原文の字(例「令和７年度～令和 11 年度の５年間」)"}}`
   - ji は、初めの年の字から、期間の長さの字(「の５年間」など)まで。基準年次・目標年次の書き方なら、その言葉まで(「令和3年を基準年次とし、令和13年を目標年次」)。
   - 年の数・年度か年か・年月日は、道具が ji から読みます(終わりの年に元号が無い「令和６年度～11 年度」も読めます)。書かなくてよい。
   - 期間を述べた文が2つ以上あれば、最初に「計画の期間」の節にある文だけ。inyo は、その文の頭から ji を含む読点までか、「。」まで。
7. `zengo`(前の計画・次の計画): 計画が自分の前の計画・次の計画として名前を挙げるもの。`{{"mae_tsugi": "mae|tsugi", "aite": {{...}}, "ji": "前の計画の策定の年月の原文の字(書かれていれば。無ければ欄を書かない)"}}`
   - 「〇〇を継承」「今回の計画のもととなる〇〇」「〇〇を策定し、これに基づき進めてきました」「平成31年に策定した〇〇」のように、自分の前の計画だと分かる文。
   - 「次期計画」のように名前が無いものは取らない。
8. `keika`(策定の体制と経過): 策定の体制・経過を述べた節と表、策定委員会・協議会などの開催の表(見出しが「開催概要」などで「策定」「経過」の字が無くても取る)。
   本文の記述は、節の見出しか文に「策定」「作成」の字があるときだけ取る。会議・組織、意見募集(パブリックコメント)、アンケート・調査、
   ワークショップ・説明会・意見交換会、議会への報告など。`{{"na": "名前(原文の字)", "jiki_ji": "時期の原文の字(無ければ \"\")"}}`
   - na は、会議・組織・調査・意見募集の名前の字。前の記号(◆★●など)と、後に付く「の実施」「実施」「を設置」などの字は入れない。
     名前の前の年度の字(「令和５年度 日野町文化財保護審議会」の「令和５年度」)は入れない。回の字は入れる(「第１回 日野町子ども・子育て会議」)。
   - 表の行に会議の名前が無く(「第１回」だけ)、表の見出し(「〇〇策定委員会の経緯」「〇〇策定委員会開催概要」)にあるときは、
     `"midashi": {{"page": <見出しのページ>, "inyo": "見出しの字"}}` を足す。この行の na は、道具が見出しの会議の名前と引用の回の字から作ります
     (「〇〇策定委員会 第１回」)。na には、回の字か会議の名前を書けばよい。
   - 体制として名前が出る組織は、時期なしで1項目。経過の表の行は、行ごとに1項目(同じ行に2つの出来事があれば2項目)。
   - 行に年が無く月日だけのとき(「10月23日」)は、jiki_ji を空にしてよい(道具が引用の頭の月日と上の行の年を読みます)。inyo は、その行の頭から写す。
   - inyo は、表の行なら時期の字から名前の字まで(材料の並びのまま)。
9. `sogo`(総合計画の関連する個別計画): この束では使いません(空の配列)。

## 引用の範囲
- 同じ項目でも、引用の範囲が読み手で違うと照らしにくくなります。文の頭から「。」まで、または表の行の頭から項目の字の終わりまで、を守ってください。
  (道具は、値が同じで一方の引用がもう一方の中に入っていれば同じ項目として扱い、短いほうを持ちます。)

## 相手 `aite` の書き方
`{{"yobikata": "原文での呼び方(引用の中の字のまま。「」は除く)", "id": "<下の表の id>", "hakko": "町|県|国|その他"}}`
- `id` は、呼び方そのものが下の表の計画を1つに決めるときだけ書く。期(第N期・第N次)が書かれていない呼び方で、その系列に期が2つ以上ある
  計画(総合計画、教育振興基本計画、子ども・子育て支援事業計画、地域福祉計画、高齢者福祉計画・介護保険事業計画、障がい者計画、
  障がい福祉計画、健康づくり・食育計画、いのちと生活を守るネットワーク計画、総合戦略)は、id を書かない(道具が一覧に出し、人が決める)。
  表に無い計画(県・国の計画、表に無い町の計画、前の期の計画)も id を書かない。
- `yobikata` は「」の中の字だけ(「」の外の「（第２期）」などは、「」の中に無ければ入れない。「」が無ければ名前の字だけ)。
- `hakko` は、発行者を示す字が引用か見出しにあるときだけ(「滋賀県」「国の」「厚生労働省」「本町の」「日野町」など)。分からなければ書かない。
  「国・県基本計画」のように分けられない呼び方は、相手を1つにし、hakko を書かない。
- id は書かなくてもかまいません(道具が名前・別名・版のつながりから当てます)。書くのは、呼び方が下の表の計画を1つに決めるときだけ。

{table}

## 最後に
- 確かめの命令の誤りが 0 になったら、終わりです。memo に、迷ったことを短く書いてください。
"""


def cmd_zairyo(yomi):
    manifest, pages = load_manifest(), Pages()
    metas = load_all_meta()
    missing = [p for p in manifest if p not in metas]
    if missing:
        print(f"data/meta/ に無い計画がある(先に --init): {missing}")
        return 1
    taba, sizes = make_taba(metas, manifest, pages)
    (yomi / "zairyo").mkdir(parents=True, exist_ok=True)
    (yomi / "out").mkdir(parents=True, exist_ok=True)
    rec = ["taba\tplans\tchars\tsha256\tfile"]
    for i, plans in enumerate(taba):
        t = str(i)
        txt = "".join(zairyo_text(p, metas[p], manifest, pages) for p in plans)
        f = yomi / "zairyo" / f"taba-{t}.txt"
        f.write_text(txt, encoding="utf-8")
        sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
        rec.append(f"{t}\t{','.join(plans)}\t{len(txt)}\t{sha}\t{f}")
        for ab, other in (("a", "b"), ("b", "a")):
            tmp = yomi / f"tmp-{ab}-{t}"
            tmp.mkdir(parents=True, exist_ok=True)
            s = SHIJI.format(taba=t, yomite=ab, other=other, zairyo=f, sha=sha, root=ROOT, yomi=yomi,
                             out=yomi / "out" / f"{ab}-{t}.json", tmp=tmp, plans=", ".join(plans),
                             table=plan_table(manifest), mae="")
            (yomi / f"shiji-{t}-{ab}.md").write_text(s, encoding="utf-8")
        print(f"束 {t}: {len(plans)} 計画、{len(txt)} 字  {', '.join(plans)}")
    (yomi / "zairyo.tsv").write_text("\n".join(rec) + "\n", encoding="utf-8")
    skip = [p for p in manifest if metas[p]["genten"] != "あり"]
    print(f"束に入れない計画(原典の文字なし・文書なし): {skip}")
    return 0


def cmd_naoshi(taba, plans, yomi):
    """読み直しの束を作る(§13.10)。材料の決まりの2で材料を作り、材料の記録に足す。前の束の記録と材料は変えない。"""
    manifest, pages, metas = load_manifest(), Pages(), load_all_meta()
    bad = [p for p in plans if p not in metas or metas[p]["genten"] != "あり"]
    if bad:
        print(f"原典の文字の無い計画か、知らない id: {bad}")
        return 1
    rec = read_zairyo_rec(yomi) or {}
    if taba in rec:
        print(f"束 {taba} はもう材料の記録にある(番号を変える)")
        return 1
    rec = {t: r for t, r in rec.items() if int(t) < int(taba)}
    kimari = 2
    txt = "".join(zairyo_text(p, metas[p], manifest, pages, kimari) for p in plans)
    f = yomi / "zairyo" / f"taba-{taba}.txt"
    f.write_text(txt, encoding="utf-8")
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    p = yomi / "zairyo.tsv"
    lines = p.read_text(encoding="utf-8").splitlines()
    if not lines[0].endswith("\tkimari"):
        lines = [lines[0] + "\tkimari"] + [x + "\t1" for x in lines[1:]]
    lines.append(f"{taba}\t{','.join(plans)}\t{len(txt)}\t{sha}\t{f}\t{kimari}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    mae_t = sorted((t for t in rec), key=int)
    mae = (f"\n- これまでの束({'・'.join(mae_t)})の読み手の出力(`{yomi}/out/a-<束>.json`・`b-<束>.json`)と一時フォルダ"
           f"(`{yomi}/tmp-a-<束>/`・`tmp-b-<束>/`)。この束の計画は、前の束で別の読み手が読んでいますが、その読みは見ないでください。")
    for ab, other in (("a", "b"), ("b", "a")):
        tmp = yomi / f"tmp-{ab}-{taba}"
        tmp.mkdir(parents=True, exist_ok=True)
        s2 = SHIJI.format(taba=taba, yomite=ab, other=other, zairyo=f, sha=sha, root=ROOT, yomi=yomi,
                          out=yomi / "out" / f"{ab}-{taba}.json", tmp=tmp, plans=", ".join(plans),
                          table=plan_table(manifest), mae=mae)
        (yomi / f"shiji-{taba}-{ab}.md").write_text(s2, encoding="utf-8")
    print(f"束 {taba}: {len(plans)} 計画、{len(txt)} 字、sha256 {sha}  {', '.join(plans)}")
    return 0


# ---------------------------------------------------------------- 読み手の出力の確かめと取り込み(§13.9)

def check_out(o, manifest, index, pages, zairyo_rec=None):
    """読み手の出力の誤り(文の並び)。"""
    errs = []
    if not isinstance(o, dict) or not isinstance(o.get("keikaku"), dict):
        return ["形が {taba, yomite, zairyo_sha256, keikaku: {...}} でない"]
    if zairyo_rec is not None:
        rec = zairyo_rec.get(str(o.get("taba")))
        if not rec:
            errs.append(f"束 {o.get('taba')!r} が材料の記録に無い")
        else:
            if o.get("zairyo_sha256") != rec["sha256"]:
                errs.append("zairyo_sha256 が材料の記録と違う")
            want = rec["plans"].split(",")
            if sorted(o["keikaku"]) != sorted(want):
                errs.append(f"束の計画と出力の計画が違う(束 {want}、出力 {sorted(o['keikaku'])})")
    for pid, k in o["keikaku"].items():
        if pid not in manifest:
            errs.append(f"{pid}: manifest に無い id")
            continue
        metap = META_DIR / f"{pid}.json"
        if not metap.exists():
            errs.append(f"{pid}: data/meta/{pid}.json が無い(--init)")
            continue
        base = json.loads(metap.read_text(encoding="utf-8"))
        d = to_meta(base, k, "ai2", pages)
        allm = load_all_meta()
        allm[pid] = d
        actx = AteCtx(manifest, allm)
        ate_all(d, actx)
        for w, m in validate(d, metap, pages, manifest, index, actx):
            errs.append(f"{pid} {w}: {m}")
        for key in k:
            if key not in {"memo", "zu_yomenai", *LISTS}:
                errs.append(f"{pid}: 知らない項目 {key}")
    return errs


def to_meta(base, k, kihyo, pages=None):
    d = {kk: v for kk, v in base.items()}
    d["zu_yomenai"] = k.get("zu_yomenai", 0)
    for lst in LISTS:
        if lst == "sogo":   # 読み手は sogo を書かない。道具が写したもの(§13.8)を残す
            d[lst] = base.get(lst, [])
            continue
        items = []
        for it in k.get(lst, []) or []:
            it = dict(it) if isinstance(it, dict) else it
            if isinstance(it, dict):
                fill_derived(lst, it, base.get("id"), pages)
                it["kihyo"] = kihyo
            items.append(it)
        d[lst] = items
    return d


def read_zairyo_rec(yomi):
    p = yomi / "zairyo.tsv"
    if not p.exists():
        return None
    with open(p, encoding="utf-8", newline="") as f:
        return {r["taba"]: r for r in csv.DictReader(f, delimiter="\t")}


def cmd_check_out(path, yomi):
    o = json.loads(Path(path).read_text(encoding="utf-8"))
    errs = check_out(o, load_manifest(), load_index(), Pages(), read_zairyo_rec(yomi))
    for m in errs:
        print("NG", m)
    print(f"誤り {len(errs)}")
    return 1 if errs else 0


def compare(ka, kb, pid=None, pages=None):
    """2人の読み(計画1つ分)を照らす。道具が原文の字から付ける欄を、2人の読みの両方に付けてから照らす。
    (同じ項目の並び {lst: [...]}, 違いの行の並び)"""
    import copy
    ka, kb = copy.deepcopy(ka), copy.deepcopy(kb)
    for k in (ka, kb):
        for lst in LISTS:
            for it in k.get(lst, []) or []:
                fill_derived(lst, it, pid, pages)
    same, diff = {}, []
    for lst in LISTS:
        ia = {item_key(lst, it): it for it in ka.get(lst, []) or []}
        ib = {item_key(lst, it): it for it in kb.get(lst, []) or []}
        same[lst] = [ia[k] for k in ia if k in ib]
        ra = [it for k, it in ia.items() if k not in ib]
        rb = [it for k, it in ib.items() if k not in ia]
        # 引用の範囲だけが違い、値が同じで、一方の引用がもう一方の中に入っているものは同じ項目(短いほうの引用を持つ。§13.9)
        used = set()
        for it in list(ra):
            ka_ = item_key(lst, it)
            for j, jt in enumerate(rb):
                if j in used:
                    continue
                kb_ = item_key(lst, jt)
                if ka_[:5] != kb_[:5] or ka_[6:] != kb_[6:]:
                    continue
                qa, qb = ka_[5], kb_[5]
                if qa in qb or qb in qa:
                    same[lst].append(it if len(qa) <= len(qb) else jt)
                    used.add(j)
                    ra.remove(it)
                    break
        rb = [jt for j, jt in enumerate(rb) if j not in used]
        diff += [(lst, "a だけ", it) for it in ra] + [(lst, "b だけ", it) for it in rb]
    return same, diff


def cmd_torikomi(taba, fa, fb, yomi, date):
    manifest, index, pages = load_manifest(), load_index(), Pages()
    rec = read_zairyo_rec(yomi)
    oa = json.loads(Path(fa).read_text(encoding="utf-8"))
    ob = json.loads(Path(fb).read_text(encoding="utf-8"))
    bad = 0
    for who, o in (("a", oa), ("b", ob)):
        if str(o.get("taba")) != str(taba) or o.get("yomite") != who:
            print(f"NG {who}: 束 {o.get('taba')!r}・読み手 {o.get('yomite')!r} が引数と違う")
            bad += 1
        errs = check_out(o, manifest, index, pages, rec)
        for m in errs:
            print(f"NG {who}: {m}")
        bad += len(errs)
    # 材料を作り直して、記録の sha256 と同じかを確かめる(読み手が読んだ材料と、いまの原典の文字が同じであること)
    metas = load_all_meta()
    r = rec.get(str(taba)) if rec else None
    if r:
        txt = "".join(zairyo_text(p, metas[p], manifest, pages, int(r.get("kimari") or 1)) for p in r["plans"].split(","))
        if hashlib.sha256(txt.encode("utf-8")).hexdigest() != r["sha256"]:
            print("NG 材料を作り直した sha256 が記録と違う(原典の文字か files が変わった)")
            bad += 1
    if bad:
        print(f"取り込まない(誤り {bad})")
        return 1
    rows = [["taba", "id", "kind", "dochira", "shutten", "inyo", "atai"]]
    n_same = n_diff = 0
    later = {p for t2, r2 in (rec or {}).items() if int(t2) > int(taba)
             and (yomi / "out" / f"a-{t2}.json").exists() and (yomi / "out" / f"b-{t2}.json").exists()
             for p in r2["plans"].split(",")}
    for pid in sorted(oa["keikaku"]):
        if pid in later:
            print(f"{pid}: 番号の大きい束で読み直したので、束 {taba} の読みは使わない")
            continue
        ka, kb = oa["keikaku"][pid], ob["keikaku"].get(pid, {})
        same, diff = compare(ka, kb, pid, pages)
        base = json.loads((META_DIR / f"{pid}.json").read_text(encoding="utf-8"))
        hito = {lst: [it for it in base.get(lst, []) if it.get("kihyo") == "hito"] for lst in LISTS}
        k = {lst: same[lst] for lst in LISTS}
        za, zb = ka.get("zu_yomenai", 0), kb.get("zu_yomenai", 0)
        k["zu_yomenai"] = max(za, zb)   # 参考の値。照合に使わず、2人のうち大きいほうを持つ(§13.1)
        d = to_meta(base, k, "ai2", pages)
        for lst in LISTS:   # 人が決めた項目は残し、同じ鍵の ai2 は入れない
            hk = {item_key(lst, it) for it in hito[lst]}
            d[lst] = hito[lst] + [it for it in d[lst] if item_key(lst, it) not in hk]
        allm = load_all_meta()
        allm[pid] = d
        ate_all(d, AteCtx(manifest, allm))
        errs = validate(d, META_DIR / f"{pid}.json", pages, manifest, index)
        if errs:
            for w, m in errs:
                print(f"NG {pid} {w}: {m}")
            return 1
        (META_DIR / f"{pid}.json").write_text(dump(d), encoding="utf-8")
        write_ledger(pid, d, date)
        n_same += sum(len(v) for v in same.values())
        n_diff += len(diff)
        for lst, who, it in diff:
            s = it.get("shutten", {})
            vals = {kk: it.get(kk) for kk in FIELDS[lst] if kk in it}
            rows.append([taba, pid, lst, who, f"{s.get('file')} p.{s.get('page')}", it.get("inyo", ""),
                         json.dumps(vals, ensure_ascii=False)])
    out = yomi / f"chigai-{taba}.tsv"
    out.write_text("".join("\t".join(str(c).replace("\t", " ").replace("\n", " ") for c in r) + "\n" for r in rows),
                   encoding="utf-8")
    print(f"束 {taba}: 同じ項目 {n_same} を書いた。違う項目 {n_diff}(と zu_yomenai の違い)を {out} に出した")
    return cmd_ate(date)


# ---------------------------------------------------------------- 検査

def mihon_context():
    """見本 data/meta/_metatest.json の原典の代わり(作った字)。(pages, manifest, index)。原典は無い見本なので、
    検証(validate_schema.py)と道具の検査(--selftest)は、この字を原典の文字として照らす。"""
    fake_index = [{"id": "_metatest", "file": "honpen.pdf", "note": "", "pages": "2"},
                  {"id": "_metatest", "file": "gaiyo.pdf", "note": "", "pages": "1"}]
    p1 = ("見本町見本計画\n令和７年３月\n見本町\n")
    p2 = ("１ 計画の位置付け\n本計画は、見本法（令和元年法律第１号）第 10 条第１項に基づく「市町村見本計画」として策定\nするものです。"
          "本計画は、法定計画です。\n本計画は、町の最上位計画である「第６次見本町総合計画」を上位計画とし、"
          "「見本町地域福祉計画」と整合を図り、\n当町の見本行政に係る総合的な計画として位置付けます。\n"
          "２ 計画の期間\n本計画の期間は、令和７年度から令和 11 年度までの５年間とします。\n"
          "前の計画である「第２期見本計画」を継承します。\n"
          "３ 策定の経過\n2024.5.24\n～6.14\n見本計画\nパブリックコメント\n令和６年 10 月２日 ★第１回 見本会議\n"
          "11 月５日 ★第２回\n４ 見本策定委員会開催概要\n11 月 20 日 ＜第３回＞\n")
    fake = {("_metatest", "honpen.pdf", "text_raw"): [p1, p2], ("_metatest", "honpen.pdf", "text"): [p1, p2],
            ("_metatest", "gaiyo.pdf", "text_raw"): [""], ("_metatest", "gaiyo.pdf", "text"): [""]}
    manifest = {"sogo6": {"name": "第6次日野町総合計画"}, "chiiki-fukushi4": {"name": "日野町地域福祉計画（第4期）"}}
    return Pages(fake), manifest, fake_index, AteCtx(manifest, {})


def selftest():
    mihon = json.loads((META_DIR / "_metatest.json").read_text(encoding="utf-8"))
    pages, manifest, fake_index, actx = mihon_context()
    path = META_DIR / "_metatest.json"
    n_ok = n_ng = 0

    def expect(d, want, what):
        nonlocal n_ok, n_ng
        errs = validate(d, path, pages, manifest, fake_index, actx)
        ok = (not errs) if want is None else any(want in m for _, m in errs)
        if ok:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 検査「{what}」: 期待 {want!r}、結果 {errs}")

    expect(mihon, None, "見本がそのまま通る")
    import copy

    def mut(fn):
        d = copy.deepcopy(mihon)
        fn(d)
        return d
    expect(mut(lambda d: d["kankei"][0].__setitem__("inyo", "本計画は、町の最上位計画である別の計画を上位計画とし")),
           "引用が出典のページ", "引用が原典に無い")
    expect(mut(lambda d: d["kankei"][0]["shutten"].__setitem__("page", 1)), "引用が出典のページ", "出典のページずれ")
    expect(mut(lambda d: d["kankei"][1]["aite"].__setitem__("id", "nai")), "manifest に無い", "相手の id が manifest に無い")
    expect(mut(lambda d: d["kankei"][1].__setitem__("shurui", "seigo")), "shurui は", "関係の種類が言葉と合わない")
    expect(mut(lambda d: d["kankei"][1].pop("muki")), "muki", "上位の言葉に向きが無い")
    expect(mut(lambda d: d["sakutei"][0].__setitem__("ym", "2025-04")), "ym は", "年月の月が原文と違う")
    expect(mut(lambda d: d["sakutei"][0].__setitem__("ym", "2024-03")), "ym は", "年月の年が原文と違う")
    expect(mut(lambda d: d["kikan"][0].__setitem__("end", 2030)), "end は", "期間の終わりが原文と違う")
    expect(mut(lambda d: d["kikan"][0].__setitem__("tani", "年")), "tani は", "期間の単位が原文と違う")
    expect(mut(lambda d: d["keika"][0].__setitem__("jiki", "2024-05-25/2024-06-14")), "jiki は", "経過の日が原文と違う")
    expect(mut(lambda d: d["keika"][0].__setitem__("shurui", "kaigi")), "shurui は", "経過の種類が名前と合わない")
    expect(mut(lambda d: d["konkyo"][0].__setitem__("jo", "第 11 条")), "jo の字", "条が引用に無い")
    expect(mut(lambda d: d["konkyo"][0].__setitem__("horei", "別の法")), "horei の字", "法令の名前がページに無い")
    expect(mut(lambda d: d["jiko"][0]["go"].append("最上位の計画")), "go の字", "自分の位置の言葉が引用に無い")
    expect(mut(lambda d: d["files"].pop()), "files に無い", "台帳の行が files に無い")
    expect(mut(lambda d: d["kankei"].append(copy.deepcopy(d["kankei"][0]))), "2回", "同じ項目が2回")
    expect(mut(lambda d: d["kankei"][0].__setitem__("kihyo", "ai2")), "mihon", "見本の kihyo")
    expect(mut(lambda d: d["zengo"][0]["shutten"].__setitem__("file", "gaiyo.pdf")), "読むファイルに無い", "読まないファイルを出典にする")
    # 見出しの引用: 言葉が見出しにだけあるときは midashi で通り、midashi が無ければ止まる
    def midashi_ok(d):
        it = d["kankei"][2]
        it["inyo"] = "「見本町地域福祉計画」と整合を図り、"
        it["go"] = "関連"
        it["shurui"] = "kanren"
        it["midashi"] = {"page": 2, "inyo": "１ 計画の位置付け"}
    expect(mut(midashi_ok), "go の字 '関連'", "見出しにも無い言葉")
    def midashi_ok2(d):
        midashi_ok(d)
        d["kankei"][2]["go"] = "位置付け"
        d["kankei"][2]["shurui"] = "sonota"
    expect(mut(midashi_ok2), None, "言葉が見出しにある")
    def midashi_ng(d):
        midashi_ok2(d)
        d["kankei"][2].pop("midashi")
    expect(mut(midashi_ng), "go の字 '位置付け'", "見出しが無い")
    # 期間・年月・時期の読み(§13.6・§13.7)
    for ji, want in (("令和６年度～11 年度の６年間", (2024, 2029, "年度")), ("令和 4 年度 ～ 8 年度", (2022, 2026, "年度")),
                     ("令和 6 年(2024 年)度から令和 8 年(2026 年)度までの 3 年間", (2024, 2026, "年度")),
                     ("令和８年４月１日から令和１１年３月３１日までの３年間", ("2026-04-01", "2029-03-31", "年月日")),
                     ("令和3年を基準年次とし、令和13年を目標年次", (2021, 2031, "年")),
                     ("２０２０（令和２）年度から２０２４（令和６）年度までの５年間", (2020, 2024, "年度")),
                     ("令和３年度から５年間", (2021, None, "年度")), ("令和 7（2025）年から 20 年後の令和 27（2045）年", (2025, 2045, "年"))):
        r = read_kikan(ji)
        got = (r["start"], r["end"], r["tani"]) if r else None
        if got == want:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 期間の読み {ji}: {got}(期待 {want})")
    row = {"na": "第２回", "jiki_ji": "", "shutten": {"file": "honpen.pdf", "page": 2}, "inyo": "11 月５日 ★第２回"}
    fill_derived("keika", row, "_metatest", pages)
    if (row["jiki_ji"], row["jiki"], row.get("nen_hikitsugi")) == ("11月5日", "2024-11-05", "令和6年"):
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 上の行の年の引き継ぎ: {row}")
    d = copy.deepcopy(mihon)
    d["keika"].append(row | {"kihyo": "mihon", "midashi": {"page": 2, "inyo": "３ 策定の経過"}})
    expect(d, None, "年を引き継いだ経過の行が通る")
    # 上の行の年を引き継ぐとき、年度の字は見ない(§13.7)
    got = NEN_RE.findall("令和5年2月20日 令和4年度介護保険特別会計決算について 2023年度")
    if got == ["令和5年"]:
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 引き継ぐ年の字: {got}")
    # 見出しに会議の名前がある開催の表の行の名前(§13.7)
    for mi, q, want in (("４ 見本策定委員会開催概要", "11 月 20 日 ＜第３回＞", "見本策定委員会 第３回"),
                        ("１．日野町障害者計画・障害福祉計画策定委員会の経緯", "第１回令和５年３月 23 日", "日野町障害者計画・障害福祉計画策定委員会 第１回"),
                        ("３ 日野町介護保険運営協議会開催概要", "令和４年11月24日", "日野町介護保険運営協議会"),
                        ("(3)地域ワークショップの実施", "西大路地区 令和５（2023）年１月 14 日", None),
                        ("３ 策定の経過", "11 月５日 ★第２回", None)):
        got = keika_na({"midashi": {"page": 1, "inyo": mi}, "inyo": q})
        if got == want:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 見出しからの名前 {mi} / {q}: {got!r}(期待 {want!r})")
    rows = []
    for na in ("第３回", "見本策定委員会"):
        r = {"na": na, "jiki_ji": "", "shutten": {"file": "honpen.pdf", "page": 2}, "inyo": "11 月 20 日 ＜第３回＞",
             "midashi": {"page": 2, "inyo": "４ 見本策定委員会開催概要"}}
        fill_derived("keika", r, "_metatest", pages)
        rows.append(r)
    if rows[0]["na"] == "見本策定委員会 第３回" and rows[0]["shurui"] == "kaigi" and item_key("keika", rows[0]) == item_key("keika", rows[1]) \
            and rows[0].get("dogu_yomi") == [NA_NOTE, HEAD_NOTE, "年の字が行に無く、上の行の年を引き継いだ"]:
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 見出しから名前を作った行: {rows[0]}")
    d = copy.deepcopy(mihon)
    d["keika"].append(rows[0] | {"kihyo": "mihon"})
    expect(d, None, "見出しから名前を作った経過の行が通る")
    d["keika"][-1]["na"] = "第３回"
    expect(d, "na は '見本策定委員会 第３回'", "見出しから作る名前と違う na")
    k = {"horei": "見本法", "jo": "", "hojo_na": ""}
    fill_derived("konkyo", k)
    if "hojo_na" not in k:
        n_ok += 1
    else:
        n_ng += 1
        print("NG 空の hojo_na が残った")
    # 相手の id の当て方(§13.13)
    man = {"sogo6": {"name": "第6次日野町総合計画"}, "kyoiku3": {"name": "第3期 日野町教育振興基本計画", "start": 2, "end": 6},
           "kyoiku4": {"name": "第4期 日野町教育振興基本計画", "start": 7, "end": 11}, "kyojin": {"name": "日野町国土強靭化地域計画"},
           "x": {"name": "見本"}}
    ms = {"sogo6": {"keifu": [{"series": "sogo", "edition": "6", "dedokoro": "t", "start_fy": 2021, "end_fy": 2030,
                               "mae_han": [{"edition": "5", "name": "第5次日野町総合計画", "start_fy": 2011, "end_fy": 2020}]}],
                    "betsumei": [{"go": "日野町総合計画", "kind": "正式名", "series": "sogo", "dedokoro": "t"}]},
          "kyoiku3": {"keifu": [{"series": "kyoiku", "edition": "3", "dedokoro": "t"}]},
          "kyoiku4": {"keifu": [{"series": "kyoiku", "edition": "4", "dedokoro": "t"}],
                      "betsumei": [{"go": "教育振興基本計画", "kind": "略称", "series": "kyoiku", "dedokoro": "t"}]}}
    cx = AteCtx(man, ms)
    for y, ym, want in (("第６次日野町総合計画", "2025-03", ("sogo6", "seiki")), ("日野町国土強靱化地域計画", "2025-03", ("kyojin", "seiki")),
                        ("日野町総合計画", "2025-03", ("sogo6", "ki")), ("日野町総合計画", "2019-12", (None, "ki")),
                        ("日野町教育振興基本計画", "2024-03", ("kyoiku3", "ki")), ("日野町教育振興基本計画", "2025-04", ("kyoiku4", "ki")),
                        ("第３期日野町教育振興基本計画", "2025-04", ("kyoiku3", "seiki")),
                        ("第３期教育振興基本計画", "2025-04", ("kyoiku3", "betsumei"))):
        dd = {"id": "x", "sakutei": [{"ym": ym}]}
        i, at = ate_aite({"yobikata": y, "hakko": "町"}, "x", dd, cx)
        if (i, (at or {}).get("dan")) == want and (want[0] or at.get("lin") == "sogo/5"):
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 相手の当て方 {y} {ym}: {i} {at}(期待 {want})")
    # 版の切り替わり(§13.13): 前の版の終わりの年度か、次の版の初めの年度の前の年度なら、系列までにして候補の版を持つ
    for y, ym, pid0, want in (
            ("日野町総合計画", "2021-03", "x", ["sogo/5", "sogo6"]),          # 第５次の終わりの年度 2020
            ("日野町総合計画", "2020-03", "x", None),                         # 2019 年度は第５次の期間の途中
            ("日野町総合計画", "2021-04", "x", None),                         # 2021 年度は第６次
            ("日野町総合計画", "2010-12", "x", ["sogo/5"]),                   # 系列のいちばん古い版の初めの年度の前の年度
            ("日野町教育振興基本計画", "2025-03", "x", ["kyoiku3", "kyoiku4"]),  # 第３期の終わりの年度 2024
            ("日野町教育振興基本計画", "2025-03", "kyoiku4", None)):           # 述べている計画が次の版なら使わない
        dd = {"id": pid0, "sakutei": [{"ym": ym}]}
        i, at = ate_aite({"yobikata": y, "hakko": "町"}, pid0, dd, cx)
        at = at or {}
        ok = (i is None and at.get("dan") == "keiretsu" and at.get("kouho") == want and len(at.get("kouho_kikan", [])) == len(want)
              and "lin" not in at and "aite_kikan" not in at) if want else at.get("dan") != "keiretsu"
        if ok:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 版の切り替わり {y} {ym} {pid0}: {i} {at}(期待 {want})")
    # 前の計画(zengo の mae)には版の切り替わりを使わない
    i, at = ate_aite({"yobikata": "日野町総合計画", "hakko": "町"}, "x", {"id": "x", "sakutei": [{"ym": "2021-03"}]}, cx, "zengo", mae=True)
    if (at or {}).get("dan") == "ki":
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 前の計画に版の切り替わりを使った: {i} {at}")
    # 引用の範囲だけが違う項目は同じ(短いほう)
    a1 = {"kikan": [{"ji": "令和７年度から令和 11 年度までの５年間", "shutten": {"file": "honpen.pdf", "page": 2},
                     "inyo": "本計画の期間は、令和７年度から令和 11 年度までの５年間とします。"}]}
    b1 = {"kikan": [dict(a1["kikan"][0], inyo="令和７年度から令和 11 年度までの５年間")]}
    sm, df = compare(a1, b1, "_metatest", pages)
    if len(sm["kikan"]) == 1 and not df and sm["kikan"][0]["inyo"] == "令和７年度から令和 11 年度までの５年間":
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 引用の範囲だけ違う項目: {sm} {df}")
    if kankei_shurui("上位・関連", None) == "joui_kanren":
        n_ok += 1
    else:
        n_ng += 1
        print("NG 上位・関連の種類")
    # 関係の種類の付け方
    for go, muki, want in (("上位計画", "aite", "joui"), ("上位計画", "jibun", "kai"), ("最上位計画", None, "saijoui"),
                           ("整合を図", None, "seigo"), ("勘案し", None, "kanan"), ("即する", None, "sokusu"),
                           ("連携・整合", None, "seigo"), ("関連計画", None, "kanren"), ("位置付け", None, "sonota")):
        got = kankei_shurui(go, muki)
        if got == want:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 関係の種類 {go}/{muki}: {got}(期待 {want})")
    for na, want in (("日野町議会全員協議会", "gikai"), ("日野町文化財保護審議会", "kaigi"), ("パブリックコメント", "ikenboshu"),
                     ("ニーズ調査", "chosa"), ("ワークショップ", "ws"), ("策定協議会（第１回）", "kaigi"), ("議会への報告", "gikai")):
        got = keika_shurui(na)
        if got == want:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 経過の種類 {na}: {got}(期待 {want})")
    # 2人の読みの照合: 引用の空白の違いは同じ、値の違いは違う
    a = {"kankei": [copy.deepcopy(mihon["kankei"][0])]}
    b = {"kankei": [copy.deepcopy(mihon["kankei"][0])]}
    b["kankei"][0]["inyo"] = b["kankei"][0]["inyo"].replace("、", "、 ")
    same, diff = compare(a, b)
    if len(same["kankei"]) == 1 and not diff:
        n_ok += 1
    else:
        n_ng += 1
        print("NG 照合: 空白だけの違いを違いとした")
    b["kankei"][0]["aite"]["yobikata"] = "見本町総合計画"
    same, diff = compare(a, b)
    if not same["kankei"] and len(diff) == 2:
        n_ok += 1
    else:
        n_ng += 1
        print("NG 照合: 値の違いを同じとした")
    # 食い違いの一覧
    m1 = {"kankei": [{"shurui": "joui", "go": "上位計画", "aite": {"id": "y", "yobikata": "Y"},
                      "shutten": {"file": "f.pdf", "page": 1}}]}
    m2 = {"kankei": [{"shurui": "joui", "go": "上位計画", "aite": {"id": "x", "yobikata": "X"},
                      "shutten": {"file": "f.pdf", "page": 1}}]}
    t = ichiran({"x": m1, "y": m2}, {"x": {}, "y": {}})
    if len(t["mujun.tsv"]) == 2 and "両方が相手を上位計画" in t["mujun.tsv"][1][4]:
        n_ok += 1
    else:
        n_ng += 1
        print(f"NG 食い違いの一覧: {t['mujun.tsv']}")
    # 台帳の行
    rows = ledger_rows(mihon)
    n_items = sum(len(mihon.get(lst, [])) for lst in LISTS)
    if len(rows) == n_items and len({r["key"] for r in rows}) == n_items:
        n_ok += 1
    else:
        n_ng += 1
        print("NG 台帳の行の数かキーの重なり")
    # 総合計画の関連する個別計画(§13.8): 期の無い呼び方は系列と候補、期のある呼び方は版
    for y, want in (("日野町総合計画", (None, "keiretsu", "sogo6")), ("第３期教育振興基本計画", ("kyoiku3", "betsumei", None)),
                    ("見本町の別の計画", (None, None, None))):
        a = ate_sogo(y, "x", cx)
        at = a.get("ate") or {}
        if (a.get("id"), at.get("dan"), at.get("kouho")) == want:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG sogo の相手 {y}: {a}(期待 {want})")
    # sogo の項目の検証(§13.8): リポジトリの sogo6.json と台帳から写したもので試す(原典の PDF は使わない)
    real = json.loads((META_DIR / "sogo6.json").read_text(encoding="utf-8"))
    rman = load_manifest()
    rctx = AteCtx(rman, load_all_meta())
    real["sogo"] = [it for it, _, _ in sogo_items("sogo6", rctx)]
    if real["sogo"] and all(it["kihyo"] == "dash" and "inyo" not in it for it in real["sogo"]):
        n_ok += 1
    else:
        n_ng += 1
        print("NG sogo6.json の intro から写せない")
    rpath = META_DIR / "sogo6.json"

    def expect_real(d, want, what):
        nonlocal n_ok, n_ng
        errs = validate(d, rpath, None, rman, None, rctx)
        ok = (not errs) if want is None else any(want in m for _, m in errs)
        if ok:
            n_ok += 1
        else:
            n_ng += 1
            print(f"NG 検査「{what}」: 期待 {want!r}、結果 {errs[:3]}")
    expect_real(real, None, "intro から写した sogo が通る")
    d = copy.deepcopy(real)
    d["sogo"][0]["aite"]["yobikata"] += "（改）"
    expect_real(d, "intro から写したものと違う", "sogo の名前が intro と違う")
    d = copy.deepcopy(real)
    d["sogo"].pop()
    expect_real(d, "項目の数", "sogo の項目が足りない")
    d = copy.deepcopy(real)
    d["sogo"][0]["inyo"] = "x"
    expect_real(d, "引用(inyo)を持たない", "sogo に引用がある")
    d = copy.deepcopy(real)
    d["sogo"][0]["kihyo"] = "ai2"
    expect_real(d, "dash は sogo だけ", "sogo の kihyo が dash でない")
    global kenshu_jotai
    keep = kenshu_jotai
    kenshu_jotai = lambda pid: (False, f"{pid}: 未完了(検査)")
    try:
        expect_real(copy.deepcopy(real), "検収が完了していない", "検収が未完了の計画から写した")
    finally:
        kenshu_jotai = keep
    expect(mut(lambda d: d["kankei"][0].__setitem__("kihyo", "dash")), "dash は sogo だけ", "sogo でない項目の dash")
    expect(mut(lambda d: d.__setitem__("sogo", copy.deepcopy(real["sogo"][:1]))), "sogo を写す決まりがある", "sogo6 でない計画の sogo")
    print(f"検査 {n_ok + n_ng} 件のうち NG {n_ng}")
    return 1 if n_ng else 0


# ---------------------------------------------------------------- 入口

def main(argv):
    yomi = YOMI_DEFAULT
    if "--yomi" in argv:
        i = argv.index("--yomi")
        yomi = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    date = None
    if "--date" in argv:
        i = argv.index("--date")
        date = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) >= 2 and argv[1] == "--init":
        return cmd_init()
    if len(argv) == 4 and argv[1] == "--naoshi":
        return cmd_naoshi(argv[2], argv[3].split(","), yomi)
    if len(argv) == 3 and argv[1] == "--hino-ronten":
        return cmd_hino_ronten(Path(argv[2]))
    if len(argv) >= 2 and argv[1] == "--ate":
        if not date:
            import datetime
            date = datetime.date.today().isoformat()
        return cmd_ate(date)
    if len(argv) >= 2 and argv[1] == "--ichiran":
        return cmd_ichiran()
    if 2 <= len(argv) <= 3 and argv[1] == "--sogo":
        if not date:
            import datetime
            date = datetime.date.today().isoformat()
        return cmd_sogo(argv[2] if len(argv) == 3 else "sogo6", date)
    if len(argv) >= 2 and argv[1] == "--zairyo":
        return cmd_zairyo(yomi)
    if len(argv) == 3 and argv[1] == "--check-out":
        return cmd_check_out(argv[2], yomi)
    if len(argv) == 5 and argv[1] == "--torikomi":
        if not date:
            import datetime
            date = datetime.date.today().isoformat()
        return cmd_torikomi(argv[2], argv[3], argv[4], yomi, date)
    if len(argv) >= 2 and argv[1] == "--selftest":
        return selftest()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
