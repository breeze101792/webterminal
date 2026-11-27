# ADR-0002 — The browser names a target id; the server owns argv

Status: accepted. Date: 2026-11-27.

## Decision

The WebSocket path carries a target id. The server looks that id up in a
dictionary built from `webterminal.toml` and executes the stored `argv` with
`os.execvpe`. No request field, frame, header, or query can contribute a
character to `argv`, `cwd`, or `env`. There is no shell anywhere in the exec
path.

## Why

The three obvious alternatives are all injection surfaces:

| Alternative | Problem |
|---|---|
| `?host=user@box` → `ssh user@box` | An attacker who passes the login gate gets arbitrary ssh destinations. Option-shaped input (`-oProxyCommand=…`) executes code on the server |
| A host field checked against a pattern | Pattern checks on hostnames are a known bypass class (IDN, trailing dot, `%00`, `-` prefix). The check would need to be perfect forever |
| A command box in the browser | That is an authenticated RCE endpoint by design. It also removes the allowlist's meaning: with a shell you can ssh anywhere anyway |

A dictionary lookup by exact key has no parsing step, so there is nothing to
bypass. The `id` pattern (`^[a-z0-9][a-z0-9_-]{0,31}$`) exists only so the id is
safe as a URL segment, a log field, and a dict key — not as security.

## Consequences

- Adding a host is a config edit plus a restart. That is the intended
  trade: the operator decides which machines are one click away.
- The local shell target is a full shell, so an authenticated user can `ssh`
  anywhere the service user's keys allow. The allowlist constrains *who
  connects*, not *where they go*. Recorded as RISK-0003; it is the honest
  description of a shell.
- A target's argv is validated at startup (`contracts/schemas.md` V9–V11):
  absolute executable, real directory, string env. A bad target fails the
  service, not one tab.
- The client never receives argv, cwd, or env: only `id` and `label` are
  rendered into the page (`contracts/api.md` §5).
