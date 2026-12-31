# dotfiles

開発機の設定のうち、マシンにも人にも依らない設定。シークレット・アカウント・マシン名は入れない。

| 場所 | 何か | 実機の場所 |
| --- | --- | --- |
| `bash/common.sh` | bash の共通の設定（プロンプト・履歴・別名・PATH・ツール固有の一時ディレクトリ） | `~/.bashrc` の最後から読む |
| `bash/login.sh` | login shell 用の PATH（mise の shims・Codex update shim）とツール固有の一時ディレクトリを設定する | `~/.profile` の最後から読む（zsh では `~/.zshenv`） |
| `bin/x-read` | 艦隊共通の X（Twitter）リサーチ CLI。API コスト不要・標準ライブラリのみ。`search`（Yahoo!リアルタイム検索 → FxTwitter）・`account`（FxTwitter RSS → プロフィール API）・`read`（syndication → FxTwitter、スレッド復元・長文全文・`--media` で画像保存）。ログイン・書き込み・一括収集・ポーリングは対象外。テストは `python3 -m unittest discover -s tests` | `~/.local/bin/x-read` |
| `bin/ig-read` | ログイン不要の Instagram 公開投稿リーダー CLI。標準ライブラリのみ。`read <url\|shortcode>` で embed ページからキャプションと画像を取得（`--media` で保存、`--all-children` でカルーセル全件、embed 不達時は `og:image` 暫定フォールバック、429/403 は即時停止）。ログイン・検索・一括収集・ポーリング・画像再配布は対象外 | `~/.local/bin/ig-read` |
| `bin/codex-update-shim/` | Orca から `codex update` を実行できるようにする | `~/.local/libexec/orca-codex-update-shim/` |
| `git/config` | Git の共通の設定 | `~/.gitconfig` から `[include]` で読む |
| `git/hooks/pre-commit` | 全リポジトリでコミットの前に [betterleaks](https://github.com/betterleaks/betterleaks) でシークレットの混入をチェックする | `~/.config/git/hooks/pre-commit` |
| `starship/starship.toml` | プロンプトの見た目 | `~/.config/starship.toml` |
| `mise/config.toml` | 言語のバージョン（node・Python・Go・Rust）と Rust の必須コンポーネント | `~/.config/mise/config.toml` |
| `agents/AGENTS.md` | エージェント共通の指示（進め方・返事の引き算・承認線引き・UIデザイン軸・pstack ルーティング）。単一正本を Claude Code・Codex・pi へリンクする（Claude Code のグローバル指示は仕様上 `CLAUDE.md` 名が必要） | `~/.claude/CLAUDE.md`・`~/.codex/AGENTS.md`・`~/.pi/agent/AGENTS.md` |
| `claude/rules/upstream-issues.md` | Claude Code に渡す決まり：外のリポジトリへの Issue・PR の出し方 | `~/.claude/rules/` に置く |
| `skills/worker-routing/` | Orca 子ワーカー起動時にモデルルーター（`fleet-worker-start` / `fleet-route`）を案内する共有スキル（Shadow モード時は起動引数を変更せずログ記録のみ） | `~/.agents/skills/worker-routing`・`~/.claude/skills/worker-routing`・`~/.gemini/config/skills/worker-routing` |
| `install`（外部スキルのリンク） | プラグイン配布の汎用スキル（pstack）を、プラグインを自前で読まない DSH・Kiro・Codex へリンクする。`~/.agents/skills`・`~/.claude/skills`・`~/.gemini/config/skills` には置かない（二重読み込み防止）。フック（`hooks/`）はリンクしない | `~/.dsh/skills/*`・`~/.kiro/skills/*`・`~/.codex/skills/*` |
| `skills.md` | 外部スキルの配置・更新方針と導入済みグローバルスキル一覧（中身はコピーしない） | — |
| `tools.md` | ツールの入れ方の一覧（mise・uv・cargo・go・npm・手置き） | — |

## 入れ方

```sh
git clone https://github.com/unitea1992/dotfiles ~/projects/dotfiles
~/projects/dotfiles/install --dry-run   # するだけを表示
~/projects/dotfiles/install
```

`install` はリンクを張るだけ。前にあった物は `<名前>.before-dotfiles` に残す。`~/.bashrc`・`~/.profile`・`~/.gitconfig` はマシンごとのファイルなので、最後に表示される行を手で足す。Bash では `.profile` の末尾から `bash/login.sh` を読み、zsh を使う場合は `.zshenv` から同じファイルを読む。

外部プラグイン配布のスキル（pstack）は、配布元（`~/.gemini/config/plugins/pstack/skills`）があるとき、DSH・Kiro・Codex の `skills/` へそれぞれリンクする。入っていないハーネス（ディレクトリやコマンドがないもの）には何もしない。同名の実体や他へのリンクは上書きせず、配布元で消えたスキルのリンクだけ外す。配布元は `PSTACK_SKILLS_SRC` で変えられる。プラグインを自前で読む Antigravity と OpenCode、`~/.agents/skills`・`~/.claude/skills`・`~/.gemini/config/skills` には置かない。

mise はリンクを張ったあと `mise install` で各バージョンを入れる。手で開くシェルでは既定で効く。止めるときは `MISE_ACTIVATE=0`（`bash/common.sh`）。login shell では shims が PATH に入るので、非対話の実行でもツールが名前で見える（`bash/login.sh`）。常駐の仕組み（systemd）には効かない。

## Codex の更新

`install` で shim を配置したら、新しいシェルで `codex update` を実行する。shim は更新時だけ Orca の `CODEX_HOME` を外し、standalone installer が `~/.codex` のインストールを見つけられるようにする。普段の Codex コマンドには Orca の `CODEX_HOME` を渡す。
