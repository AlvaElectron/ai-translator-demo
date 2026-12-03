# ai-translator-demo

## DeepL で訳す（任意）

画面のキーボードで入れた文を、DeepL API で訳せます。キーが無いときは、今までどおり見本の文が出ます。

1. https://www.deepl.com/pro-api で API キーを取る（Free は月 50 万文字まで無料。キーの末尾が `:fx`）
2. キーを環境変数に入れる（ファイルには書かない）。Windows のコマンドプロンプトで:

   ```bat
   setx DEEPL_API_KEY "ここにキー"
   ```

3. コマンドプロンプトを開き直してから `体験版を開く.bat` で起動する。黒い画面に「DeepL で訳します。」と出れば有効

しくみ: ブラウザから DeepL へは直接送れない（CORS で断られる・キーが見えてしまう）ので、`serve.py` が
`POST /api/translate` を受けて、キーを付けて DeepL に送ります。方言（大阪弁など）は DeepL に無いので、見本の文のままです。
定型文は今までどおり、前もって用意した訳（`tools/demo_phrases.json`）を使います。


## 通訳機の訳を DeepL と照らし合わせる（開発用）

`tools/deepl_check.py` は、通訳機の訳（定型文の JSON）を DeepL と比べて、違いが大きい順に一覧にします。
お客さんの前で使うものではなく、通訳機の AI の品質を確かめるための道具です。Python 3 だけで動きます（Windows でも Orange Pi でも）。

```bat
set DEEPL_API_KEY=ここにキー
python tools\deepl_check.py bundle.zip --langs en,ko,zh --dry-run   & rem 使う文字数を見るだけ
python tools\deepl_check.py bundle.zip --langs en,ko,zh             & rem 照合する（送る前に確かめる）
```

- 1 つの文・1 つの言語ごとに、(1) 元の文を DeepL で訳して通訳機の訳と比べ、(2) 通訳機の訳を DeepL で日本語に訳し戻して元の文と比べます
- 結果は `deepl_check/deepl_check.html`（ブラウザで開く）と `deepl_check/deepl_check.csv`（Excel で開く）。近さ（0〜100）が低いものほど、人の目で確かめる価値があります
- 近さは文字の一致の割合で、意味の正しさそのものではありません。DeepL と言い回しが違うだけで、通訳機の訳が正しいこともあります
- 文字数の目安: 定型文 630 文で 1 言語あたり約 3 万文字。DeepL の無料体験（100 万文字）で、全言語を一度には照合できません。
  `--langs` で言語を、`--industry food`、`--text プレゼント`（その言葉を含む文だけ）や `--limit 50` で文を絞ってください
  用語集のような短い語は、`--no-back`（訳し戻しをしない。文字数が大きく減る）と `--context "日本のお店で使う言葉"`（場面の説明。文字数に数えない）を付けると向いています
- 一度訳した文は `deepl_cache.json` に覚え、二度と送りません（文字数の節約）
- 実機の定型文のファイルが同じ形（`[{"lang": "ja", "text": ..., "translations": {...}}]`）なら、`bundle.zip` の代わりにそのファイルを渡せます
