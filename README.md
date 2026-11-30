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
