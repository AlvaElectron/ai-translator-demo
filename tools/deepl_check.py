"""通訳機（Orange Pi）の訳を、DeepL と照らし合わせて品質を確かめる（開発用。お客さんの前では使わない）。

やること（1 つの文・1 つの言語ごとに）
  1. 元の文（日本語）を DeepL で訳す          → 「DeepL の訳」。通訳機の訳と比べる
  2. 通訳機の訳を DeepL で元の言語に訳し戻す → 「訳し戻し」。元の文と比べる（意味がずれていないか）
  比べた近さ（0〜100）が低い順に並べて、CSV（Excel で開ける）と HTML に書き出す。

入力: 定型文の JSON（tools/demo_phrases.json と同じ形: [{"lang": "ja", "text": ..., "translations": {"en": ...}}, ...]）。
      bundle.zip を渡すと、中の tools/demo_phrases.json を読む。実機の定型文のファイルも同じ形なら、そのまま使える。

使い方（Python 3 だけで動く。追加のインストールは要らない）
  set DEEPL_API_KEY=キー                              （Windows。Linux / Orange Pi は export DEEPL_API_KEY=キー）
  python tools/deepl_check.py bundle.zip --langs en,ko,zh --dry-run   使う文字数だけ見る（DeepL には送らない）
  python tools/deepl_check.py bundle.zip --langs en,ko,zh             照合する（送る前に、文字数を見せて確かめる）

DeepL の文字数を節約するため、一度訳した文は deepl_cache.json に覚え、次からは送らない。
方言（大阪弁など）と、DeepL が対応していない言語は飛ばす（飛ばした言語は最初に表示する）。
"""

from __future__ import annotations

import argparse
import csv
import difflib
import html
import json
import os
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DIALECTS = frozenset({"hok", "osa", "fuk", "nag", "kyo", "hir", "oki", "toh", "kag", "tos"})
# 言語の名前が DeepL と違うものだけ（訳す先として。ほかは大文字にするだけ）
DEEPL_TARGET = {"en": "EN-US", "pt": "PT-BR", "zh": "ZH-HANS"}
BATCH = 50  # DeepL が 1 回で受け付ける文の数


def deepl_target(lang: str) -> str:
    return DEEPL_TARGET.get(lang, lang.upper())


def deepl_source(lang: str) -> str:
    return lang.split("-")[0].upper()


class DeepL:
    def __init__(self, key: str, api_url: str = "") -> None:
        self.key = key
        self.base = (api_url or ("https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com")).rstrip("/")

    def _call(self, path: str, payload: dict | None = None) -> object:
        # 中身を送らない問い合わせ（言語の一覧・残りの文字数）に Content-Type: application/json を付けると、
        # DeepL は「中身が空」と 400 で断るので、中身を送るときだけ付ける
        headers = {"Authorization": f"DeepL-Auth-Key {self.key}"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            reasons = {403: "キーが違います", 456: "文字数の上限を超えました", 429: "送る回数が多すぎます（少し待ってからもう一度）"}
            detail = error.read().decode("utf-8", "replace")[:300]
            sys.exit(f"DeepL {error.code}: {reasons.get(error.code, detail)}")
        except urllib.error.URLError as error:
            sys.exit(f"DeepL に届きません: {error.reason}")

    def languages(self, kind: str) -> set[str]:
        return {item["language"].upper() for item in self._call(f"/v2/languages?type={kind}")}

    def usage(self) -> tuple[int, int]:
        data = self._call("/v2/usage")
        return int(data.get("character_count", 0)), int(data.get("character_limit", 0))

    def translate(self, texts: list[str], source: str, target: str, context: str = "") -> list[str]:
        payload = {"text": texts, "source_lang": source, "target_lang": target}
        if context:
            payload["context"] = context  # 訳には出ない、場面の説明（文字数に数えられない）
        data = self._call("/v2/translate", payload)
        return [item["text"] for item in data["translations"]]


def load_phrases(path: Path) -> list[dict]:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            return json.loads(archive.read("tools/demo_phrases.json").decode("utf-8"))
    return json.loads(path.read_text(encoding="utf-8"))


def normalize(text: str) -> str:
    """比べる前に、記号・空白・大文字小文字・全角半角の違いを消す。"""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in text if unicodedata.category(ch)[0] in "LN")


def closeness(a: str, b: str) -> int:
    a, b = normalize(a), normalize(b)
    if not a and not b:
        return 100
    return round(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() * 100)


class Cache:
    """(元の言語, 訳す先, 文) → DeepL の訳。ファイルに覚えて、同じ文を二度送らない。"""

    def __init__(self, path: Path, context: str = "") -> None:
        self.path = path
        self.context = context  # 場面の説明を変えると訳も変わるので、別の訳として覚える
        self.data: dict[str, str] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def key(self, source: str, target: str, text: str) -> str:
        return f"{source}\t{target}\t{text}" + (f"\t{self.context}" if self.context else "")

    def get(self, source: str, target: str, text: str) -> str | None:
        return self.data.get(self.key(source, target, text))

    def put(self, source: str, target: str, text: str, result: str) -> None:
        self.data[self.key(source, target, text)] = result

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=0), encoding="utf-8")


def plan_jobs(phrases: list[dict], langs: list[str]) -> list[dict]:
    """照合する (文, 言語) の組。通訳機の訳が無いものは飛ばす。"""
    jobs = []
    for phrase in phrases:
        for lang in langs:
            device = (phrase.get("translations") or {}).get(lang)
            if device and lang != phrase["lang"]:
                jobs.append({"lang": phrase["lang"], "text": phrase["text"], "target": lang, "device": device,
                             "industries": ",".join(phrase.get("industries") or [])})
    return jobs


def requests_needed(jobs: list[dict], cache: Cache, back: bool = True) -> dict[tuple[str, str], list[str]]:
    """まだ DeepL に送っていない文を、(元の言語, 訳す先) ごとにまとめる。back=False なら訳し戻しは送らない。"""
    todo: dict[tuple[str, str], list[str]] = {}
    for job in jobs:
        pairs = [(deepl_source(job["lang"]), deepl_target(job["target"]), job["text"])]  # DeepL の訳
        if back:
            pairs.append((deepl_source(job["target"]), deepl_target(job["lang"]), job["device"]))  # 訳し戻し
        for source, target, text in pairs:
            if cache.get(source, target, text) is None:
                bucket = todo.setdefault((source, target), [])
                if text not in bucket:
                    bucket.append(text)
    return todo


def write_reports(rows: list[dict], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    columns = [("score", "近さ（低い方）"), ("back_score", "訳し戻しの近さ"), ("deepl_score", "DeepL の訳との近さ"),
               ("target", "言語"), ("text", "元の文"), ("device", "通訳機の訳"), ("deepl", "DeepL の訳"),
               ("back", "通訳機の訳の訳し戻し（DeepL）"), ("industries", "業種")]
    csv_path = out_dir / "deepl_check.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as file:  # utf-8-sig: Excel で文字化けしない
        writer = csv.writer(file)
        writer.writerow([title for _, title in columns])
        for row in rows:
            writer.writerow([row[key] for key, _ in columns])

    def cell(key: str, row: dict) -> str:
        value = row[key]
        if key in ("score", "back_score", "deepl_score") and value != "":
            level = "low" if value < 50 else "mid" if value < 75 else "high"
            return f'<td class="num {level}">{value}</td>'
        return f"<td>{html.escape(str(value))}</td>"

    by_lang: dict[str, list[int]] = {}
    for row in rows:
        by_lang.setdefault(row["target"], []).append(row["score"])
    summary = "".join(
        f"<tr><td>{html.escape(lang)}</td><td class=num>{len(s)}</td><td class=num>{round(sum(s) / len(s))}</td>"
        f"<td class=num>{sum(1 for v in s if v < 50)}</td></tr>"
        for lang, s in sorted(by_lang.items(), key=lambda item: sum(item[1]) / len(item[1]))
    )
    body = "".join("<tr>" + "".join(cell(key, row) for key, _ in columns) + "</tr>" for row in rows)
    head = "".join(f"<th>{html.escape(title)}</th>" for _, title in columns)
    html_path = out_dir / "deepl_check.html"
    html_path.write_text(f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepL 照合結果</title>
<style>
:root {{ --bg: #fff; --fg: #1d1f23; --muted: #666; --line: #ddd; --low: #fde2e1; --mid: #fff3d0; --high: #e3f4e6; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #16181c; --fg: #e8e8e8; --muted: #9a9a9a; --line: #333;
  --low: #5a2422; --mid: #4d4119; --high: #1f3d26; }} }}
body {{ background: var(--bg); color: var(--fg); font-family: system-ui, sans-serif; margin: 16px; }}
p {{ color: var(--muted); }} table {{ border-collapse: collapse; margin-bottom: 24px; }}
th, td {{ border: 1px solid var(--line); padding: 4px 8px; vertical-align: top; text-align: left; }}
th {{ position: sticky; top: 0; background: var(--bg); }} .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.low {{ background: var(--low); }} .mid {{ background: var(--mid); }} .high {{ background: var(--high); }}
.wrap {{ overflow-x: auto; }}
</style></head><body>
<h1>DeepL 照合結果</h1>
<p>近さは 0〜100（文字の一致の割合。意味の正しさそのものではない）。「訳し戻し」は通訳機の訳を DeepL で日本語に戻したもの。
低いものほど、人の目で確かめる価値がある。DeepL の訳と言い回しが違うだけで、通訳機の訳が正しいこともある。</p>
<h2>言語ごと（平均が低い順）</h2>
<div class="wrap"><table><tr><th>言語</th><th>文の数</th><th>平均</th><th>50 未満</th></tr>{summary}</table></div>
<h2>文ごと（近さが低い順）</h2>
<div class="wrap"><table><tr>{head}</tr>{body}</table></div>
</body></html>
""", encoding="utf-8")
    return csv_path, html_path


def main() -> None:
    parser = argparse.ArgumentParser(description="通訳機の訳を DeepL と照らし合わせる（開発用）")
    parser.add_argument("input", type=Path, help="定型文の JSON（demo_phrases.json と同じ形）か bundle.zip")
    parser.add_argument("--langs", required=True, help="照合する言語（例: en,ko,zh）。all ですべて（文字数に注意）")
    parser.add_argument("--industry", default="", help="この業種の文だけ（例: food）")
    parser.add_argument("--text", default="", help="この言葉を含む文だけ（例: プレゼント）")
    parser.add_argument("--no-back", action="store_true", help="訳し戻しをしない（文字数が約半分〜5分の1。用語集のような短い語向け）")
    parser.add_argument("--context", default="", help="DeepL に渡す場面の説明（訳には出ず、文字数にも数えない）")
    parser.add_argument("--limit", type=int, default=0, help="文の数をここまでにする（試しに少しだけ、など）")
    parser.add_argument("--out", type=Path, default=Path("deepl_check"), help="結果を書き出すフォルダ")
    parser.add_argument("--cache", type=Path, default=Path("deepl_cache.json"), help="DeepL の訳を覚えておくファイル")
    parser.add_argument("--dry-run", action="store_true", help="使う文字数を見るだけ（DeepL に訳させない）")
    parser.add_argument("--yes", action="store_true", help="確かめずに送る")
    parser.add_argument("--api-url", default="", help=argparse.SUPPRESS)  # 試験用
    args = parser.parse_args()

    key = os.environ.get("DEEPL_API_KEY", "").strip()
    if not key:
        sys.exit("DeepL のキーがありません。環境変数 DEEPL_API_KEY に入れてください。")
    deepl = DeepL(key, args.api_url)

    phrases = load_phrases(args.input)
    if args.industry:
        phrases = [p for p in phrases if args.industry in (p.get("industries") or [])]
    if args.text:
        phrases = [p for p in phrases if args.text in p["text"]]
    if args.limit:
        phrases = phrases[: args.limit]

    all_langs = sorted({lang for p in phrases for lang in (p.get("translations") or {})})
    wanted = all_langs if args.langs == "all" else [lang.strip() for lang in args.langs.split(",") if lang.strip()]
    targets, sources = deepl.languages("target"), deepl.languages("source")
    langs, skipped = [], []
    for lang in wanted:
        ok = lang not in DIALECTS and deepl_target(lang) in targets and deepl_source(lang) in sources
        (langs if ok else skipped).append(lang)
    if skipped:
        print(f"飛ばす言語（方言か、DeepL が対応していない）: {', '.join(skipped)}")
    if not langs:
        sys.exit("照合できる言語がありません。")

    cache = Cache(args.cache, args.context)
    jobs = plan_jobs(phrases, langs)
    todo = requests_needed(jobs, cache, back=not args.no_back)
    chars = sum(len(text) for texts in todo.values() for text in texts)
    used, limit = deepl.usage()
    remaining = f"{limit - used:,}" if limit else "不明"
    print(f"文 {len(phrases)} × 言語 {len(langs)}（{', '.join(langs)}）= {len(jobs)} 組")
    print(f"DeepL に送る文字数: {chars:,}（覚えてあるものは除く） / 残り: {remaining}")
    if args.dry_run:
        return
    if limit and chars > limit - used:
        sys.exit("残りの文字数が足りません。--langs を減らすか、--limit / --industry で文を絞ってください。")
    if chars and not args.yes and input("送りますか？ [y/N] ").strip().lower() not in ("y", "yes"):
        sys.exit("やめました。")

    done = 0
    try:
        for (source, target), texts in todo.items():
            for start in range(0, len(texts), BATCH):
                part = texts[start : start + BATCH]
                for text, result in zip(part, deepl.translate(part, source, target, args.context)):
                    cache.put(source, target, text, result)
                done += sum(len(t) for t in part)
                print(f"\r  {done:,} / {chars:,} 文字", end="", flush=True)
    finally:
        cache.save()  # 途中で止まっても、そこまでの分は次に使える
        if chars:
            print()

    rows = []
    for job in jobs:
        deepl_text = cache.get(deepl_source(job["lang"]), deepl_target(job["target"]), job["text"]) or ""
        deepl_score = closeness(job["device"], deepl_text)
        if args.no_back:
            back, back_score, score = "", "", deepl_score
        else:
            back = cache.get(deepl_source(job["target"]), deepl_target(job["lang"]), job["device"]) or ""
            back_score = closeness(job["text"], back)
            score = min(deepl_score, back_score)
        rows.append({**job, "deepl": deepl_text, "back": back, "deepl_score": deepl_score, "back_score": back_score,
                     "score": score})
    rows.sort(key=lambda row: (row["score"], row["target"]))
    csv_path, html_path = write_reports(rows, args.out)
    print(f"書き出しました: {csv_path} / {html_path}")


if __name__ == "__main__":
    main()
