# 入れている外のスキル

外部スキルは原則 `npx skills` で導入・管理し、配布物の実体を `dotfiles` へコピーしない。導入状況は `npx skills list --global`（プロジェクト固有スキルも含めて見る場合は `npx skills list`）で確認する。自作の共有スキル（`skills/worker-routing/` 等）は `install` で各ハーネスへリンクする。

## 配置の線引き（グローバル vs プロジェクト）

| 配置先 | 置くもの | 方針 |
| --- | --- | --- |
| グローバル（`~/.agents/skills/`） | 外部配布の汎用スキル・ベンダー系スキル（Cloudflare・Kernel 等） | 使うものだけを `--skill <name>` で明示的に厳選導入し、各ハーネスへリンクする |
| プロジェクト（`<repo>/.agents/skills/`） | そのリポジトリ固有の業務・運用スキルのみ | 外部ベンダー系スキルや `skills-lock.json` を置かず、外部スキル更新による差分・PR ノイズを出さない |

プロジェクトにローカル作成スキルがある場合は、`.agents/skills/` の実体・リンク先・各ハーネスの認識を合わせて確認する。

## プラグイン配布スキル（pstack）のハーネス別の扱い

`pstack` プラグイン（`~/.gemini/config/plugins/pstack`）の `skills/` は配布元を 1 つにして、ハーネスごとに読み方を変える。

| ハーネス | 読み方 | 理由 |
| --- | --- | --- |
| Antigravity・OpenCode | プラグインを自前で読む（リンクしない） | プラグイン機構で `skills/` が最初から読めるため。リンクを足すと同じスキルが二重に出る |
| DSH・Kiro・Codex | `install` が `~/.dsh/skills`・`~/.kiro/skills`・`~/.codex/skills` へ各スキルをリンク | プラグイン機構がないため。実体はコピーせず配布元の更新がそのまま効く |

- 配布元は環境変数 `PSTACK_SKILLS_SRC` で変えられる（既定は `~/.gemini/config/plugins/pstack/skills`）。
- プラグインの `hooks/`（セッション開始時のフック）はリンクしない。DSH・Kiro・Codex ではスキルだけを使い、フックは無効のままにする。
- `~/.agents/skills`・`~/.claude/skills`・`~/.gemini/config/skills` には置かない。Claude Code と Antigravity はプラグイン経由で同じスキルを読むため、ここに置くと二重になる。

## 運用ルール（`--discover` を使わない）

- `npx skills update --discover` は使わない。上流の新設スキルを一括追加して未使用スキルが混入するほか、上流リポジトリ内の同名重複（例：`kernel/skills` で `kernel-mcp` が `skills/` と `grok/skills/` に重複存在）による `SKILLS_SKILL_SKIPPED` 警告を招くため。
- 新しい外部スキルが必要になったときだけ、スキル名を明示して個別にグローバル導入する。エージェント環境内から `-a` なしで実行すると実行中のハーネス側のみリンクされ Claude Code（`~/.claude/skills/`）等へリンクされないため、対象ハーネスを `-a` で明示する。

```sh
npx skills add <owner/repo> --skill <name> -g -a claude-code antigravity codex gemini-cli opencode pi -y
```

## 自動更新と監視の経路

- **定期自動更新**: 開発機の systemd user timer（`skills-global-update.timer`、月・木 05:30 JST、マシン側設定で管理）が `npx --yes skills update -g -y`（`--discover` なし）と `xserver` スキル更新を実行し、結果を状態ファイルへ記録する。
- **異常検知**: 週次点検の事前チェック（`weekly-health-precheck`、マシン側設定で管理）がタイマー稼働・鮮度・失敗・想定外スキップのみを検知する。正常時は無通知とする。
- **手動一括更新**: 手動でまとめて更新したい場合は、`topgrade`（`Skills` 段＋`xserver-skill.toml`）でも同じ対象を更新できる。

## 導入済みグローバルスキル

### 個別・汎用スキル

| スキル | 配布元 | メモ |
| --- | --- | --- |
| `yomiyasu` | [nanaism/yomiyasu](https://github.com/nanaism/yomiyasu) | 日本語の推敲 |
| `stack-diagram` | [caru-ini/stack-diagram](https://github.com/caru-ini/stack-diagram) | 構成図 |
| `security-audit` | [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) | セキュリティの見直し |
| `ax` | [yusukebe/ax](https://github.com/yusukebe/ax) | URL の取得・HTML からの抜き出し（本体の `ax` CLI は `mise/config.toml` で入れる） |
| `agent-browser` | [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) | AI エージェント向けブラウザ操作 CLI の利用 |
| `xserver` | [xserver SKILL.md](https://developer.xserver.ne.jp/ai/skills/xserver/SKILL.md) | エックスサーバーの操作（公式の Claude 向けコネクタもある：[案内](https://www.xserver.ne.jp/news_detail.php?view_id=19815)）。`~/.agents/skills/xserver/SKILL.md` へ直接配置する |
| `tsuzuri` | [MaryCache/tsuzuri](https://github.com/MaryCache/tsuzuri) | 要件定義・設計から執筆意図・文機能を一文ずつ記録する日本語の文章執筆・レビュー |
| `deja` | 履歴資料として保持 | ハーネスへの接続・自動注入は行わない |

### ベンダー系スキル（厳選導入）

| 配布元 | 厳選導入スキル | 概要 |
| --- | --- | --- |
| [cloudflare/skills](https://github.com/cloudflare/skills)（9 件） | `cf-cli`, `cloudflare`, `cloudflare-one`, `durable-objects`, `turnstile-spin`, `web-perf`, `workers-best-practices`, `workers-profiling`, `wrangler` | Cloudflare 製品選定・CLI・Workers・Durable Objects・Turnstile・Web 性能改善 |
| [kernel/skills](https://github.com/kernel/skills)（9 件） | `create-agent-site-skill`, `debug-browser-session`, `diff-profile-archives`, `kernel-agent-browser`, `kernel-auth`, `kernel-browser-harness`, `kernel-cli`, `kernel-typescript-sdk`, `profile-website-bot-detection` | Kernel クラウドブラウザの CLI・SDK・認証・プロファイル比較・ボット検知調査 |

未使用のため既定セットから外したスキル（`generate-video`・`kernel-python-sdk`・`kernel-mcp`・Cloudflare の未使用スキル〔新設分含む〕等）は入れない。必要になったときだけ個別に `npx skills add <owner/repo> --skill <name> -g -a claude-code antigravity codex gemini-cli opencode pi -y` で追加する。

## 新マシンでの再現手順

上記の厳選グローバルセットをまとめて導入する例（`deja` を除く）。エージェント環境内から実行しても Claude Code（`~/.claude/skills/`）を含む各ハーネスへ確実にリンクされるよう `-a` を明示する。

```sh
add_global_skill() {
  repo="$1"
  shift
  npx --yes skills add "$repo" --skill "$@" -g -a claude-code antigravity codex gemini-cli opencode pi -y
}

add_global_skill nanaism/yomiyasu yomiyasu
add_global_skill caru-ini/stack-diagram stack-diagram
add_global_skill cloudflare/security-audit-skill security-audit
add_global_skill yusukebe/ax ax
add_global_skill vercel-labs/agent-browser agent-browser
add_global_skill MaryCache/tsuzuri tsuzuri

add_global_skill cloudflare/skills \
  cf-cli cloudflare cloudflare-one durable-objects turnstile-spin web-perf workers-best-practices workers-profiling wrangler

add_global_skill kernel/skills \
  create-agent-site-skill debug-browser-session diff-profile-archives kernel-agent-browser kernel-auth kernel-browser-harness kernel-cli kernel-typescript-sdk profile-website-bot-detection

# xserver（単体 SKILL.md を直接配置し、Claude Code からリンク）
mkdir -p "$HOME/.agents/skills/xserver" "$HOME/.claude/skills"
curl -fsSL https://developer.xserver.ne.jp/ai/skills/xserver/SKILL.md \
  -o "$HOME/.agents/skills/xserver/SKILL.md"
ln -sfn ../../.agents/skills/xserver "$HOME/.claude/skills/xserver"
```
