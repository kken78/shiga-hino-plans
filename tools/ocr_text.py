#!/usr/bin/env python3
"""OCR の下書き(PLAN_SCHEMA §10.4。DESIGN.md ADR-10)の取り込みと検証。原典の PDF は使わない。

取り込み:
  python3 tools/ocr_text.py --torikomi <場所> --method ndlocr-lite@<7桁> [--date YYYY-MM-DD]
    <場所>/<id>/p/<名前>/p-<ページ>.txt(NDLOCR-Lite がページごとに出したテキスト)を、ページの順に
    「ページの字 + 改ページ(\\f)」でつなぎ、data/ocr/<id>/<名前>.txt に置く。台帳 data/sources_index.tsv の
    その行の ocr_method・ocr_date を書く(列が無ければ text_date の後ろ、note の前に足す)。
    <場所>/<id>/<名前>.txt(ページを改ページでつないだもの)があれば、ページごとの字が同じか(前後の改行を除いて)も確かめる。
    次のどれかが1つでもあれば、どのファイルも台帳も書かずに NG を表示して終了コード 1:
      - 台帳の PDF の行に当たらない <id>/<名前>
      - ページのファイルの番号が 1〜台帳の pages にそろっていない(ページの数が pages と合わない)
      - ページのテキストに改ページがある
      - つないだファイルとページごとのファイルの字が違う
検証:
  python3 tools/ocr_text.py --kensa
    1. ocr_method と ocr_date が、両方とも空か両方とも値があり、値の形が合う
    2. 値のある行は PDF の行で、data/ocr/<id>/<名前>.txt があり、改ページで区切ったページの数が台帳の pages と同じ
    3. data/ocr/ のどのファイルにも、ocr_method のある台帳の行が当たる
  誤りがあれば NG を表示して終了コード 1。
"""
import argparse
import datetime
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_text import ROOT, count_pages, is_pdf, read_index, stem, write_index  # noqa: E402

OCR = ROOT / "data" / "ocr"
COLS = ["ocr_method", "ocr_date"]   # text_date の後ろ、note の前(PLAN_SCHEMA §10.4)
METHOD_RE = re.compile(r"^ndlocr-lite@[0-9a-f]{7}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PAGE_RE = re.compile(r"^p-(\d+)\.txt$")


def ocr_path(r):
    return OCR / r["id"] / f"{stem(r)}.txt"


def add_cols(head):
    """台帳の列に ocr_method・ocr_date が無ければ、text_date の後ろ(無ければ note の前)に足す。"""
    if all(c in head for c in COLS):
        return head
    if any(c in head for c in COLS):
        sys.exit("NG  台帳に ocr_method・ocr_date の片方だけがある")
    i = head.index("text_date") + 1 if "text_date" in head else head.index("note")
    return head[:i] + COLS + head[i:]


def read_pages(d, pages):
    """d の p-<番号>.txt を番号の順に読む。番号が 1〜pages にそろっていなければ誤りの文を返す。"""
    found = {}
    for f in d.iterdir():
        m = PAGE_RE.match(f.name)
        if m:
            found[int(m.group(1))] = f
    want = set(range(1, pages + 1))
    if set(found) != want:
        miss = sorted(want - set(found))
        extra = sorted(set(found) - want)
        return None, (f"ページのファイルが {len(found)}(台帳の pages は {pages})"
                      + (f"。無いページ {miss[:5]}" if miss else "") + (f"。pages を超えるページ {extra[:5]}" if extra else ""))
    texts = [found[n].read_text(encoding="utf-8") for n in range(1, pages + 1)]
    bad = [n for n, t in enumerate(texts, 1) if "\f" in t]
    if bad:
        return None, f"ページのテキストに改ページがある(ページ {bad[:5]})"
    return texts, None


def torikomi(place, method, date):
    if not METHOD_RE.match(method):
        sys.exit(f"NG  --method の形が違う: {method!r}(ndlocr-lite@<コミットの先頭7桁>)")
    if not DATE_RE.match(date):
        sys.exit(f"NG  --date の形が違う: {date!r}")
    place = Path(place)
    head, rows = read_index()
    by = {(r["id"], stem(r)): r for r in rows if is_pdf(r)}
    targets = sorted((d.parent.parent.name, d.name) for d in place.glob("*/p/*") if d.is_dir())
    if not targets:
        sys.exit(f"NG  {place} に <id>/p/<名前>/ が無い")
    errs, out = [], []
    for pid, name in targets:
        r = by.get((pid, name))
        if r is None:
            errs.append(f"{pid}/{name}: 台帳の PDF の行に当たらない")
            continue
        texts, e = read_pages(place / pid / "p" / name, int(r["pages"]))
        if e:
            errs.append(f"{pid}/{name}.pdf: {e}")
            continue
        joined = place / pid / f"{name}.txt"
        if joined.exists():
            parts = joined.read_text(encoding="utf-8").split("\f")
            if len(parts) != len(texts) or any(a.strip("\n") != b.strip("\n") for a, b in zip(texts, parts)):
                errs.append(f"{pid}/{name}.pdf: {joined} とページごとのファイルの字が違う")
                continue
        out.append((r, "".join(t + "\f" for t in texts)))
    if errs:
        for e in errs:
            print(f"NG  {e}")
        print(f"{len(targets)} ファイルのうち NG {len(errs)}。何も書いていない")
        sys.exit(1)
    head = add_cols(head)
    for r, text in out:
        p = ocr_path(r)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        r["ocr_method"], r["ocr_date"] = method, date
        print(f"OK  {r['id']}/{r['file']}  ({r['pages']} ページ)")
    write_index(head, rows)
    print(f"{len(out)} ファイル・{sum(int(r['pages']) for r, _ in out)} ページを書いた")


def kensa():
    head, rows = read_index()
    errs = []
    if not all(c in head for c in COLS):
        if any(c in head for c in COLS):
            errs.append("台帳に ocr_method・ocr_date の片方だけがある")
        has = []
    else:
        i = head.index("ocr_method")
        if head[i:i + 3] != ["ocr_method", "ocr_date", "note"] or head[i - 1] != "text_date":
            errs.append("台帳の ocr_method・ocr_date が text_date の後ろ、note の前にない")
        has = []
        for n, r in enumerate(rows, 2):
            m, d = r["ocr_method"], r["ocr_date"]
            where = f"{n}行目 {r['id']}/{r['file']}"
            if bool(m) != bool(d):
                errs.append(f"{where}: ocr_method と ocr_date の片方だけに値がある")
                continue
            if not m:
                continue
            if not METHOD_RE.match(m):
                errs.append(f"{where}: ocr_method の形が違う({m!r})")
            if not DATE_RE.match(d):
                errs.append(f"{where}: ocr_date の形が違う({d!r})")
            if not is_pdf(r):
                errs.append(f"{where}: PDF の行でないのに ocr_method がある")
                continue
            p = ocr_path(r)
            if not p.exists():
                errs.append(f"{where}: {p.relative_to(ROOT)} が無い")
                continue
            k = count_pages(p.read_text(encoding="utf-8"))
            if str(k) != r["pages"]:
                errs.append(f"{where}: {p.relative_to(ROOT)} のページの数が {k}(台帳の pages は {r['pages']})")
            has.append(r)
    known = {ocr_path(r) for r in has}
    files = sorted(OCR.glob("**/*")) if OCR.exists() else []
    for f in files:
        if f.is_file() and f not in known:
            errs.append(f"{f.relative_to(ROOT)}: ocr_method のある台帳の行が当たらない")
    for e in errs:
        print(f"NG  {e}")
    print(f"OCR の下書き {len(has)} ファイル・{sum(int(r['pages']) for r in has)} ページ。NG {len(errs)}")
    sys.exit(1 if errs else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--torikomi", metavar="場所")
    g.add_argument("--kensa", action="store_true")
    ap.add_argument("--method", help="ocr_method の値(ndlocr-lite@<コミットの先頭7桁>)")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    if a.torikomi:
        if not a.method:
            ap.error("--torikomi には --method が要る")
        torikomi(a.torikomi, a.method, a.date)
    else:
        kensa()


if __name__ == "__main__":
    main()
