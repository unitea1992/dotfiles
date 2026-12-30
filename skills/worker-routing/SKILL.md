---
name: worker-routing
description: >-
  Route Orca coordinator child-worker dispatches (`orca orchestration worker-start`)
  through `fleet-worker-start` or `fleet-route` on hosts where the local model router
  is installed. Use before launching a child worker or an independent cross-family review.
---

# worker-routing

When launching a child worker on a host with the local model router installed, prefer `fleet-worker-start` with the exact same arguments as `orca orchestration worker-start`, or query `fleet-route` beforehand:

```sh
fleet-worker-start --worktree new-child --repo <repo> --agent <agent> --spec "<task>"
# Pre-check only:
fleet-route --repo <repo> --requested-agent <agent> --spec "<task>" --json
```

- **Shadow mode (`mode = "shadow"` in `pools.toml`)**: actual `--agent`, `--model`, and `--effort` are NOT overridden. Decisions are only appended to `~/.local/state/fleet-route/decisions.jsonl`.
- **Independent / blind reviews**: exclude a model family with `FLEET_AVOID_FAMILY=<family>` (`fleet-worker-start`) or `--avoid-family <family>` (`fleet-route`), comma-separated for multiple (e.g. `gemini`, `claude`, `gpt`, `deepseek`, `glm`, `kimi`, `minimax`, `muse`).
- **Fail-open**: if `fleet-worker-start` is missing or errors before launch, fall back directly to `"${ORCA_CLI_COMMAND:-orca}" orchestration worker-start ...`.
- **Boundaries**: never modify or wrap Orca-managed shims (`~/.local/bin/orca`, `~/.config/orca/linux-orca-cli-shim/orca`).
