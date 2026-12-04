# shellcheck shell=bash
# bash の共通の設定。~/.bashrc の最後に次の1行を足して読む（~/.bashrc 自体はマシンごとのファイルのまま）。
#   . ~/projects/dotfiles/bash/common.sh
# 入っていないツールの行は飛ばす。

export PATH="$HOME/.local/bin:$PATH"

if [ -x "$HOME/.local/bin/codex" ]; then
  export PATH="$HOME/.local/libexec/orca-codex-update-shim:$PATH"
fi

# ツール固有の一時ディレクトリ（/tmp が tmpfs の環境で枯渇しないよう、~/.cache 配下へ退避する）。
# グローバル TMPDIR は Unix socket のパス長上限やツール互換の副作用を避けるため変更しない。
export CLAUDE_CODE_TMPDIR="${CLAUDE_CODE_TMPDIR:-$HOME/.cache/claude-code-tmp}"
export NODE_COMPILE_CACHE="${NODE_COMPILE_CACHE:-$HOME/.cache/node-compile-cache}"

# 表示の言語。手で開くシェルと SSH では英語にする（OS を日本語で入れたマシンでも、コマンドの出力とエラーを英語でそろえる）。
# en_US.UTF-8 のロケールが無いマシンでは何もしない（無いロケールを指すと、道具が警告を出す）。
if [[ $- == *i* || -n ${SSH_CONNECTION:-} ]] && locale -a 2>/dev/null | grep -qi '^en_US\.utf-\?8$'; then
  export LANG=en_US.UTF-8
  export LANGUAGE=en_US:en
  export LC_MESSAGES=en_US.UTF-8
  # LC_ALL が引き継がれていると、上の3つより勝つ。外して LANG に任せる。
  unset LC_ALL
fi

# 言語のバージョン（mise）。手で開くシェルでは既定で効かせる。止めるときは MISE_ACTIVATE=0。
# 常駐の仕組み（systemd）はシェルを通らないので、ここでは変わらない。
if [ "${MISE_ACTIVATE:-1}" = 1 ] && command -v mise >/dev/null; then
  eval "$(mise activate bash)"
fi

# プロンプト。starship は mise で入れるので、mise を有効にした後に読む。
command -v starship >/dev/null && eval "$(starship init bash)"

# 端末の履歴。atuin も mise で入れるので、mise を有効にした後に読む（公式の入れ方の ~/.atuin/bin があればそれも通す）。
# shellcheck source=/dev/null
[ -r "$HOME/.atuin/bin/env" ] && . "$HOME/.atuin/bin/env"
command -v atuin >/dev/null && eval "$(atuin init bash)"

# Rust（rustup）
# shellcheck source=/dev/null
[ -r "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"

# pnpm
export PNPM_HOME="$HOME/.local/share/pnpm"
case ":$PATH:" in
  *":$PNPM_HOME/bin:"*) ;;
  *) export PATH="$PNPM_HOME/bin:$PATH" ;;
esac

# 別名
if command -v eza >/dev/null; then
  alias ls='eza --icons --group-directories-first'
  alias ll='eza -lah --icons --group-directories-first'
  alias la='eza -a --icons --group-directories-first'
  alias lt='eza --tree --level=2 --icons'
fi
command -v bat >/dev/null && alias cat='bat --paging=never'
alias grep='grep --color=auto'

# Tabby に今の場所を通知する
__tabby_cwd_report() { printf '\033]1337;CurrentDir=%s\007' "$PWD"; }
case ";${PROMPT_COMMAND:-};" in
  *";__tabby_cwd_report;"*) ;;
  *) PROMPT_COMMAND="__tabby_cwd_report${PROMPT_COMMAND:+;$PROMPT_COMMAND}" ;;
esac
