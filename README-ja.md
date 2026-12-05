# maas-101

**日本語** | [English](README.md) | [中文](README-zh.md)

すべての MaaS（Model-as-a-Service）プロバイダー向けの**統合テストベンチ**。プロバイダーごとに 1 ディレクトリ、認証情報はその中に `.apikey` として置かれ、リポジトリには決してコミットされません。共通の OpenAI / Anthropic プローブが「このキーは使えるか、このモデルは何に対応しているか」を数秒で判定し、能力マトリクスに並べられる結果を出力します。

## ディレクトリ構成

```
maas-101/
├── probe.py              # 共通プローブ（標準ライブラリのみ）、全プロバイダーが使用
└── deepseek/             # プロバイダーごとに 1 ディレクトリ
    ├── .apikey           # 実際の認証情報、mode 600、.gitignore で除外
    ├── provider.json     # base_url / protocols / デフォルトモデル
    ├── test_api.py       # プローブのエントリーポイント、ルートの probe.py を呼ぶ
    └── README.md         # このプロバイダーのメモと検証記録
```

| ファイル | コミット | モード | 用途 |
| --- | --- | --- | --- |
| `.apikey` | ❌ **決してしない** | `600` | トークン 1 つ — `Bearer` プレフィックスも引用符も不要、読み込み時に `strip()` される |
| `provider.json` | ✅ | `644` | 宣言的な設定、下記参照 |
| `test_api.py` | ✅ | `644` | 最小限のエントリーポイント — プロバイダー固有のロジックは**置かない** |
| `README.md` | ✅ | `644` | エンドポイント、デフォルトモデル、検証記録、既知の落とし穴 |

ルールは単純です：**プロバイダーのディレクトリには設定とドキュメントだけを置き、プローブのロジックはすべてルートの `probe.py` に置く。** 特定のプロバイダーに属する能力スクリプト — たとえば [Agnes のテキスト→画像](agnes/text2image.py) — はそのプロバイダーのディレクトリに置いてかまいませんが、設定・認証情報・HTTP 処理は `probe.py` の共通実装を再利用します。

## プロバイダーの追加

プロバイダーの追加は 4 ステップ：ディレクトリと認証情報の作成 → `provider.json` の記述 → プローブのエントリーポイントのコピー → 動作確認。実例は `deepseek` です。

### 1. ディレクトリと認証情報の作成

```bash
PROVIDER=deepseek
mkdir -p "$PROVIDER"
printf '%s' '<key>' > "$PROVIDER/.apikey"
chmod 600 "$PROVIDER/.apikey"
```

認証情報の探索順：環境変数 `<NAME>_API_KEY` → `provider.json` の `key_rc` が指すシェル設定（例：`~/.zshrc` の `export KIMI_API_KEY=...`） → 同じディレクトリの `.apikey`。変数名はディレクトリ名から導出されます（大文字化、`-` → `_`）。つまり `deepseek` → `DEEPSEEK_API_KEY`。`provider.json` の `env` フィールドで上書きできます。

`key_rc` を使えば、認証情報は既存のシェル設定に置いたままでよく、provider ディレクトリに `.apikey` は不要です（[kimi](kimi/README.md) がこの方式）。

`.apikey` は平文の実認証情報です。`.gitignore` の `**/.apikey` ルールがリポジトリへの混入を防ぎます。コミット前に `git status` を実行し、ステージされていないことを確認してください。`probe.py` の画面出力はすべてキーをマスクします（`sk-xxx...abcd`）。認証情報のローテーションはファイルの上書きだけで済み、コードの変更は不要です。

### 2. `provider.json` の記述

まず実際のエンドポイントを確認します：

```bash
curl -H "Authorization: Bearer <key>" https://api.deepseek.com/v1/models
```

404 やコンソールの HTML ページが返る場合はパスが間違っています：**`base_url` は `/v1` を指している必要があります。** 次にモデル一覧の `supported_endpoint_types` を見て、宣言するプロトコルを決めます。

| フィールド | 必須 | デフォルト | 備考 |
| --- | --- | --- | --- |
| `name` | ✅ | — | プロバイダー id、ディレクトリ名と一致させる |
| `base_url` | ✅ | — | `/v1` を含むプロトコルのルート。プローブは `/models`、`/chat/completions`、`/messages` を直接付加するので末尾スラッシュは付けない |
| `protocols` | ⬜ | `["openai"]` | `openai` と `anthropic` に対応。`--protocol` 指定がなければ、宣言した全プロトコルをこの順に実行 |
| `default_models` | ⬜ | `{}` | プロトコルごとのスモークテスト用モデル — 安価で安定したモデルを 1 つずつ選ぶ |
| `env` | ⬜ | `<NAME>_API_KEY` | 認証情報の環境変数名を上書き |
| `key_rc` | ⬜ | — | シェル設定（例：`~/.zshrc`）の `export <ENV>=...` 行からキーを読み、provider ディレクトリに認証ファイルを置かない |

`deepseek` の例（[provider.json](deepseek/provider.json)）：

```json
{
  "name": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "protocols": ["openai"],
  "default_models": {
    "openai": "deepseek-flash"
  }
}
```

### 3. `test_api.py` の記述

[deepseek/test_api.py](deepseek/test_api.py) と同一です。新しいプロバイダーでは docstring のディレクトリ名だけを変えます：

```python
#!/usr/bin/env python3
"""deepseek provider 探针入口；实现见仓库根目录 probe.py。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probe import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parent))
```

### 4. 検証と使い方

```bash
python3 deepseek/test_api.py                  # モデル一覧 + 宣言したプロトコルのスモークテスト
python3 deepseek/test_api.py --protocol both  # 宣言した全プロトコルを実行
python3 deepseek/test_api.py --models         # モデル一覧のみ
python3 deepseek/test_api.py --model deepseek-v4-pro --prompt "hello"
python3 deepseek/test_api.py --json           # JSON のみ（能力マトリクス用）
python3 probe.py deepseek [同じフラグ]        # 同等の形式、リポジトリルートから実行
```

次の 3 つがすべて通る必要があります：`--models` がモデル ID の一覧を返す（HTML でも 404 でもない）、宣言した全プロトコルが ok を報告する、`--json` が `json.load` でパースでき `"ok": true` を報告する。

プローブの規則：

- モデル一覧は常に OpenAI 形式の `GET {base_url}/models` 経由 — Anthropic 系プロバイダーもまずこれを試します。失敗しても警告のみで、実行は中断しません。
- 認証：OpenAI は `Authorization: Bearer`、Anthropic は `x-api-key` と `anthropic-version: 2023-06-01`。
- ネットワーク層の失敗（TLS 中断、タイムアウト）は 1 回リトライ。HTTP エラーはリトライせず、レスポンス本文の先頭 1200 文字を表示します。
- 終了コード：`0` 全チェック成功、`1` チェック失敗、`2` 設定または認証情報の問題。
- `--models --json` はモデル一覧のみを返します。この場合 `ok` は一覧の取得成功を意味し、`checks` は空配列になります。

`--json` の出力例（キーはマスク済み、コミットや集計に安全）：

```json
{
  "provider": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "sk-xxx...abcd",
  "key_source": "/path/to/deepseek/.apikey",
  "models": ["deepseek-flash", "deepseek-v4-pro"],
  "checks": [
    {
      "protocol": "openai",
      "requested_model": "deepseek-flash",
      "served_model": "deepseek-flash",
      "content": "Available",
      "usage": {"prompt_tokens": 35, "completion_tokens": 23, "total_tokens": 58},
      "ok": true
    }
  ],
  "ok": true
}
```
