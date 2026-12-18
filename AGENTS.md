# dotfiles リポジトリ運用ルール

このリポジトリは開発機の設定のうち、マシン・個人に依存しない設定の単一正本（公開リポジトリ）です。エージェント共通の行動規範は `agents/AGENTS.md` を参照し、このファイルには `dotfiles` 固有の制約だけを置きます。

## スコープと公開前提

- シークレット・アカウント・マシン名・ホスト固有設定（systemd ユニットやマシン専用設定）はこのリポジトリに入れず、ホスト側設定で別管理する。
- 公開リポジトリのため、コミット・PR・ドキュメント・コードに固有のボット名や内部管理リポジトリ名を書かない。
- `install` はシンボリックリンクの作成のみを担い、マシンごとの本体ファイル（`~/.bashrc`・`~/.profile`・`~/.gitconfig`）は直接上書きしない。
- 設定ファイル（`mise/config.toml`・`bash/*.sh`・`install` 等）に書かれた「なぜその設定か（Why）」コメントは削除しない。

## `mise/config.toml` と shim 管理

バージョン管理方針（詳細は `tools.md`）：

- パッチ固定：`node`・`pnpm`・`bun`
- マイナー / メジャー固定：`python`・`go`・`restic`（マイナー固定）、`tauri-cli`（メジャー `2` 固定）
- 個別指定：`rust`（`stable` + `rust-analyzer` / `rust-src`、プロジェクトの `rust-toolchain.toml` を尊重）、`betterleaks`（v2 系の `prerelease = true`）
- `latest`：上記以外の日常 CLI・`pipx:` ツール（`github:yusukebe/ax` 含む）
- `bin/codex-update-shim/`（`~/.local/libexec/orca-codex-update-shim`、`bash/login.sh` で PATH 追加）は維持する。Orca 環境下で `codex update` 実行時のみ `CODEX_HOME` を外すため。

## 外部スキル管理

- 外部配布の汎用・ベンダー系スキルは `~/.agents/skills/` へ厳選グローバル一本化し、配布物の実体は `dotfiles` にコピーしない（一覧と再現手順は `skills.md` で管理）。
- `npx skills update --discover` は禁止（未使用スキルの混入と上流同名重複警告を防ぐため）。
- 個別追加時は `--skill <name>` と対象エージェント（`-a claude-code antigravity codex gemini-cli opencode pi`）を必ず明示する。

## `agents/AGENTS.md` の変更と波及確認

- `agents/AGENTS.md` は全ハーネス共通指示の単一正本。追記時は古い記述・重複を棚卸しし、「1 増 1 減」で肥大化を防ぐ。
- `install` によるシンボリックリンク反映先（`~/.claude/CLAUDE.md`・`~/.codex/AGENTS.md`・`~/.pi/agent/AGENTS.md`）への波及を必ず確認する（Claude Code は仕様上 `CLAUDE.md` 名が必要）。
- マージ後は本体チェックアウト（`~/projects/dotfiles`）の `main` を同期し、リンク経由で更新が反映されていることを実測確認する。

## 検証チェックリスト

- `python3 -m unittest discover -s tests`（`bin/x-read`・`bin/ig-read` テスト）
- `rumdl check --disable MD013`（変更した Markdown）
- `bash -n install`・`./install --dry-run`（`install` やリンク先に関わる変更時）
- `betterleaks fs .` および pre-commit フックによるシークレット検査
