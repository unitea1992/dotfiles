# shellcheck shell=sh
# Source after other PATH edits in ~/.profile, or from ~/.zshenv.
# login shell だけで要る設定の置き場。

# mise の shims を PATH へ足す。login shell を通る非対話の実行（SSH のコマンド実行など）でも
# mise 管理のツール（betterleaks 等）が名前で見えるようにする。
# activate（今のディレクトリに合う版を解決する仕組み）は対話シェル側の担当（bash/common.sh）。
# systemd など login shell を通らない仕組みには効かない。
export PATH="$HOME/.local/share/mise/shims:$PATH"

if [ -x "$HOME/.local/bin/codex" ]; then
  export PATH="$HOME/.local/libexec/orca-codex-update-shim:$PATH"
fi

# ツール固有の一時ディレクトリ（/tmp が tmpfs の環境で枯渇しないよう、~/.cache 配下へ退避する）。
# グローバル TMPDIR は Unix socket のパス長上限やツール互換の副作用を避けるため変更しない。
export CLAUDE_CODE_TMPDIR="${CLAUDE_CODE_TMPDIR:-$HOME/.cache/claude-code-tmp}"
export NODE_COMPILE_CACHE="${NODE_COMPILE_CACHE:-$HOME/.cache/node-compile-cache}"
