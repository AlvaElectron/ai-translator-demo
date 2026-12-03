"""体験版を、この PC だけで開くための小さなサーバー（Windows の Python は、.js を text/plain で配ってしまうため、種類を直す）。

DeepL での翻訳: 環境変数 DEEPL_API_KEY に DeepL API のキーを入れておくと、画面のキーボードで入れた文を DeepL で訳す。
ブラウザから DeepL へは直接送れない（CORS で断られる・キーが見えてしまう）ので、POST /api/translate を受けて、
このサーバーがキーを付けて DeepL に送る。キーが無いときは、理由を返す（画面に出る）。
"""
import http.server
import json
import os
import socketserver
import sys
import urllib.error
import urllib.request
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = Path(__file__).resolve().parent
DEEPL_KEY = os.environ.get("DEEPL_API_KEY", "").strip()
# Free のキーは末尾が ":fx" で、送り先が違う
DEEPL_URL = "https://api-free.deepl.com/v2/translate" if DEEPL_KEY.endswith(":fx") else "https://api.deepl.com/v2/translate"


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".wasm": "application/wasm",
        ".json": "application/json",
        ".zip": "application/zip",
        ".html": "text/html; charset=utf-8",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path != "/api/translate":
            self.send_error(404)
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            code, result = translate(str(body["text"]), str(body["target"]), str(body.get("source") or ""))
        except (ValueError, KeyError) as error:
            code, result = 400, {"error": f"送られた内容が読めません: {error}"}
        data = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def translate(text, target, source=""):
    """DeepL で訳す。(HTTP の番号, {"text": 訳文} か {"error": 理由}) を返す。"""
    if not DEEPL_KEY:
        return 503, {"error": "DeepL のキーがありません（環境変数 DEEPL_API_KEY）"}
    payload = {"text": [text], "target_lang": target}
    if source:
        payload["source_lang"] = source
    request = urllib.request.Request(
        DEEPL_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"DeepL-Auth-Key {DEEPL_KEY}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200, {"text": json.load(response)["translations"][0]["text"]}
    except urllib.error.HTTPError as error:
        reasons = {403: "キーが違います", 456: "今月の文字数の上限を超えました", 429: "送る回数が多すぎます"}
        detail = error.read().decode("utf-8", "replace")[:200]
        return 502, {"error": f"DeepL {error.code}: {reasons.get(error.code, detail)}"}
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
        return 502, {"error": f"DeepL に届きません: {error}"}


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


with Server(("127.0.0.1", PORT), Handler) as httpd:
    print(f"http://localhost:{PORT}/ で動いています。終わるときは、この画面を閉じてください。")
    print("DeepL で訳します。" if DEEPL_KEY else "DeepL のキー（環境変数 DEEPL_API_KEY）が無いので、訳文は見本のままです。")
    httpd.serve_forever()