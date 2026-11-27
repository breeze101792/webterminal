# Interface checklist — T-0070 … T-0075, T-0095 … T-0099, T-0034

Run once per release on the deployed service, from a real browser. Every line
is one case from `docs/testing/cases.md`; tick it only when the expected result
is exactly what the page does. A failure is a bug, not a judgement call.

**Record before starting**

| Field | Value |
|---|---|
| Date | yyyy-mm-dd |
| Browser and version | e.g. Firefox 141.0 |
| OS | |
| Base URL (plain HTTP) | |
| Base URL (TLS) | |
| Config `max_sessions` | |
| Operator | |

Cases needing eyes only. The scripted half is `check_service.sh`; the host
half is `./start.sh test`.

## Checklist

1. **T-0070 · REQ-UI-001** — Open `/login` over plain HTTP. Submit with the
   field empty, then with a wrong password, then with the right one, toggling
   `Show` both ways. → The cleartext note reads `Cleartext connection. The
   password and terminal traffic are not encrypted.` and is absent on the TLS
   URL; submit shows `Enter the password.` then `Wrong password. Try again.`
   inline with the typed value kept and selected; `Show`/`Hide` swaps the field
   between `type="password"` and text without submitting; the successful submit
   lands on `/`.

2. **T-0071 · REQ-UI-002** — With two tabs open, walk the console states:
   connect, switch to the other tab and wait, end one shell with `exit 3`, point
   one at an unreachable target, add a tab, close a tab. → Session header reads
   `Connected` / `Closed` / `Failed` with its dot; the end bar of the finished
   tab reads `Target exited.` with `The error above came from the target.
   Reconnect starts a new shell and clears this screen.`, an idle close reads
   `Session closed after the idle timeout.`, a lost socket reads `Connection
   lost.`; state and buffer are per tab (the other tab's header, scrollback, and
   title never change); every state also carries text, not colour alone.

3. **T-0072 · REQ-UI-003** — Over plain HTTP: select terminal text and click
   `Copy`; paste with the `Paste` dialog; paste with `Ctrl+V`. → `Copy` shows
   `Copied.` or the fallback toast `Copy failed. Select the text and copy it
   manually.`; both paste paths put the text in the shell's stdin (type `cat`
   first to see it); the dialog's `Send to terminal` closes it and focuses the
   terminal.

4. **T-0073 · REQ-UI-002, REQ-TAB-006** — At 1280×800 and again at 900×800,
   with `prefers-reduced-motion: reduce` enabled and four tabs open, use only
   the keyboard. → No horizontal page scroll at either width; the tab strip
   scrolls on its own while the page does not; the focus ring is visible on
   every control; `←`/`→`, `Home`, `End` move between tabs; `Ctrl+Shift+Space`
   alternates between the terminal and the active tab; no cursor blink and no
   spinner animation.

5. **T-0074 · REQ-TERM-006** — With one free slot, hold it from a second
   browser window, then open a new tab in the first window. → The new tab shows
   the `Session limit reached` panel over an empty terminal, `New tab` reports
   the cap, and `Try again` connects once the other window closes its tab.

6. **T-0075 · REQ-UI-002** — Kill the connection (stop the service, then start
   it again) and press `Reconnect` on the end bar. → The panel says
   `Reconnect starts a new shell and clears this screen.`, the buffer clears,
   and the server log shows a new `session start … pid=` line for that tab.

7. **T-0095 · REQ-TAB-004** — Leave a hidden tab running `yes` or `tail -f`,
   work in another tab for 10 minutes, then activate it. → Its buffer holds
   every line in order, no `resize` control frame is sent while it is hidden
   (server log: one `tcsetwinsize` per activation, none in between), and the
   output continues from where it was when the tab is shown.

8. **T-0096 · REQ-TAB-004, REQ-TERM-003** — With `vim` in a hidden tab, resize
   the window across the 900 px breakpoint, then activate the tab. → Exactly
   one resize is sent on activation because the size changed; `vim` redraws
   once at the new size with no double resize and no stray characters.

9. **T-0097 · REQ-TAB-003, REQ-TAB-006** — Open five tabs, close the active
   one; then open four and close the browser tab; then reopen with four tabs
   still open and reload. → The neighbour tab activates and keeps running,
   focus lands on it; closing the browser tab and reloading leave no `ssh` and
   no child process behind (`pgrep -u <user> ssh` empty), and `/api/capacity`
   reports `used: 0` once the page is gone.

10. **T-0098 · REQ-TAB-005** — Run `printf '\e]2;vim README.md\a'`, then a title
    containing U+202E, a tab character, and 300 characters. → The tab label
    becomes `vim README.md`; the hostile title loses every control character,
    does not widen the tab, and the cleaned full text is both the tooltip and
    the accessible name.

11. **T-0099 · REQ-TAB-002, REQ-UI-002** — Fill the tab cap in one page, then
    hover and activate `New tab`; close a tab and try again. → `New tab` stays
    focusable, announces the reason on focus and on activation, and opens
    nothing; after the close the same control opens the dialog and a tab.

12. **T-0034 · REQ-TERM-005** — A target whose argv is
    `["tmux","new","-A","-s","main"]`: attach, detach, then close the in-page tab.
    → The tmux client is gone and the tmux server with its jobs survives; that is
    the documented exception to teardown, not a leak.

## Recording the result

Write one line per case: `N T-xxxx PASS` or `N T-xxxx FAIL <what happened>`.
A FAIL blocks the release; file it against the requirement on the line.
