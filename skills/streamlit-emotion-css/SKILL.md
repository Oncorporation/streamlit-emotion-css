---
name: streamlit-emotion-css
description: >-
  Use when a Streamlit app's custom CSS relies on .st-emotion-cache-* class
  hashes that broke or may break after a Streamlit version change (upgrade or
  downgrade), theme change, or deploy to a different host (e.g. a Docker
  Hugging Face Space), or before changing the Streamlit version so the hashes
  can be repaired automatically afterward. Uses the st-emotion-css CLI.
license: Apache-2.0
compatibility: Requires Python 3.10+ and a Streamlit app. Needs the streamlit-emotion-css CLI installed in the app's environment; snapshot, fix and recheck also need Playwright with Chromium (the [browser] extra).
metadata:
  version: "0.1.1"
---
# Maintaining Streamlit `.st-emotion-cache-*` CSS with `st-emotion-css`

Streamlit's emotion-cache class hashes change between versions, in both directions, and also with theme colors. Keep hash rules to a minimum and verify them against the live DOM. The `st-emotion-css` CLI lists every hash rule, checks rules live, and pairs a snapshot with a fix that repairs hashes across a version change. You, the agent, write the config, comments and tags, and resolve anything the tool flags.

## Workflow
1. **Set up once** (section 1): install into the app's environment and fill in `.st-emotion-css.toml` from the code.
2. **Changing the Streamlit version (upgrade or downgrade)?** Snapshot on the current version *before* the change, then fix after it (section 4). This is the main repair path, and it doesn't need tags.
3. Run `st-emotion-css inventory` to get every active `.st-emotion-cache-*` rule, tagged or untagged.
4. Go through each source file top to bottom using that list. For every hash rule, prefer a stable selector (section 2). If the hash has to stay, write or reuse a comment and, if the project uses tags, add one (section 3).
5. Run `st-emotion-css recheck`. Fix missing rules (section 5) and **not seen** rules (section 4), and confirm the deployed environment matches local (section 6).

## 1. Install and configure (read the code; don't record)
- Install into the **app's own environment**, because hashes depend on the Streamlit version installed there: `uv add --dev "streamlit-emotion-css[browser]"`, then `uv run python -m playwright install chromium` once. Then run `uv run st-emotion-css init`.
- Fill in `.st-emotion-css.toml` by **reading the Streamlit code**:
  - `sources`: every file whose CSS (in `st.markdown`/`st.html` strings, `.css` or `.html`) contains `.st-emotion-cache-`. Search for it.
  - `[app].start`: how the project runs the app (README, Dockerfile, `uv run streamlit run app.py ...`), headless, on a fixed port. Run it from the repo root so `.streamlit/config.toml` (theme) applies. Set `[app].url` to match.
  - `viewports`: desktop plus phone if the CSS has media queries (`["1280x900", "390x844"]`).
  - `busy_selector`: only if the app shows its own loading overlay or spinner.
  - `[[state]]`: one per page, dialog, tab, expander or mode that shows styled elements. Use `goto` for query-param or path routing (`?page=settings`). Use steps for interaction: `click`, `click_all` (`ranges`, `limit`, `until`), `fill` (+`text`, `press`), `select`, `press`, `hover`, `wait_for`, `wait`, `scroll_to`. Mark flaky steps `optional = true`. Prefer `.st-key-<key>` selectors (give widgets a `key=`) and `[data-testid=...]`.
- Don't do a manual Playwright walkthrough or a codegen recording. Derive states from the code, and inspect the live page (for example with the Playwright MCP server) only to confirm a selector.

## 2. Prefer stable selectors first
- Use `data-testid`, `st.container(key=...)` (`.st-key-*`), or your own classes from `st.html` wherever you can.
- Only rules that can't be anchored that way keep `.st-emotion-cache-*` hashes.

## 3. Tags (for humans) and the map (for the tool)
The snapshot map links rules to elements, so the tool works without tags. Tags are for **humans** reading the code: a CSS custom property inside each hash rule (custom properties survive in the CSSOM). Use both. Lifecycle: `snapshot --tag` writes the tags before a version change, `fix` keeps their hashes current, and `recheck --untag-confirmed` removes each tag once its rule is confirmed on the new version, so the tags left in the code are the rules still needing a human look (see section 4). You can also write tags by hand. The property defaults to `--app-css`; set `tag_prop` in the config or pass `--tag-prop` (write `--tag-prop app-css` or `--tag-prop=--app-css`). Format:
```css
--app-css: "<file>[ <description>] <hashes>[ @ <location>][ unused]";
/* e.g. "ui .zvevec @ #main-anchor", "ui .14d5v98 unused" */
```
- **file:** the source file's stem.
- **Hashes:** always include the rule's hash or hashes (`.abc123`) after the description.
- **Description:** reuse the existing comment for the style word for word. If the rule has no comment, add a short one above it first, then use it.
- **`@ <location>`:** the nearest stable ancestor (`.st-key-*`, an anchor id, `[data-testid=...]` or a stable custom class), only as observed in the live DOM.
- **`unused`:** marks a rule whose target no longer exists in the app. Confirm it across all states and viewports first. Leave the selectors in place until a separate cleanup.
- `st-emotion-css inventory` lists every active rule as tagged, previous-version comment (no tag), confirmed in the map (tag removed after confirmation) or **MISSED** (none of those). `--fail-on-untagged` exits 1 while any rule is missed; `snapshot --tag` fixes that.
- **Previous-version comments are permanent.** For allowlisted not-seen rules, `snapshot --tag` writes `/* previous version rule: .abc123 */` directly above the rule, once. Never remove these comments or any other human comment; no command does.

## 4. Changing the Streamlit version: snapshot before, fix after (works for upgrades and downgrades)
1. On the **current** version, run `uv run st-emotion-css snapshot --tag` (add `--dry-run` first to see the diff; it writes neither sources nor map). It tags every untagged rule (format: `<file>[ <description>] <hashes>[ @ <location>]`; description = the comment above, word for word; allowlisted rules get their label) and then the tool starts the app with `[app].start` (or attaches with `--url`/`--no-start`), visits every state at every viewport, and writes the map: for each hash, the source file and line, the matched elements with nearest stable anchor and short DOM path, state, viewport, description, Streamlit version and theme. Commit the map.
2. Read the **not seen** rules in the snapshot report. Each one is a rule whose element never appeared, so a state is probably missing. Read the code to find what shows that element (a dialog, a tab, a page, a game state) and add a `[[state]]` for it. Inspect the live page if needed, then rerun the snapshot. If the target is truly gone, tag the rule `unused` or plan to delete it.
3. Change the version, for example an upgrade (`uv add "streamlit==1.68.0"`) or a downgrade (`uv add "streamlit==1.67.0"`). Keep the same `.streamlit/config.toml`.
   After changing the Streamlit version, update **every** pin so the deployed version matches the one the fix ran on: `pyproject.toml`/`uv.lock` (via `uv add streamlit==<version>`), `requirements.txt`, the `Dockerfile` or any other deployment pin. Check them with `grep -rn streamlit pyproject.toml requirements.txt Dockerfile`.
4. Run `uv run st-emotion-css fix --dry-run` and review the diff. Then run `uv run st-emotion-css fix --resnapshot`. Fix reruns the states and viewports saved in the map unless you override them, and `--resnapshot` refreshes the map after a clean write, ready for the next change (including going back).
5. A hash is rewritten (selector and any tag) only when every re-found element agrees on one new hash. Handle flagged items by hand:
   - **ambiguous:** elements disagree on the new hash. Scope the rule by a stable parent.
   - **unresolved:** the saved path no longer finds the element (the DOM or `data-testid` changed). Find it in the live DOM and prefer a stable selector.
   - **not_in_map:** hashes added since the snapshot. Snapshot again on the old version, or fix them by hand.
   - **not seen:** never on screen during the snapshot. Add the missing state (step 2), or treat the rule as a deletion candidate.
   - **skipped:** recorded only in states this run didn't visit. Rerun with those states (`--state a,b`).
**Known not-seen rules:** if a not-seen rule is reviewed and accepted (for example a leftover from a previous Streamlit version), add it to `known_not_seen` in `.st-emotion-css.toml`. Use a plain string or `{ rule = "...", label = "previous version rule" }`. The entry lists exactly the hashes in that rule's selector. Allowlisted rules are still reported as `not seen (allowed)` or `not seen (<label>)`, but they don't fail `snapshot`, `fix --resnapshot`, `check` or `recheck`. Don't use the allowlist to hide a missing state you haven't looked into.

6. Run `uv run st-emotion-css recheck --untag-confirmed` (`--dry-run` previews) and the project's tests. It removes the tag of each rule confirmed present at its location, and keeps tags on not-seen, unused, allowlisted, ambiguous and unconfirmed rules. Then search the code for the tag property: each remaining tag is a rule a human should check. `recheck` still exits 1 on missing tagged rules or **not seen** rules.

Notes: `fix` replaces the old hash rather than keeping it as a fallback, so the CSS targets the new version only. Use the same theme and state set for snapshot and fix. Exit codes: 0 clean; 1 flagged; 2 for missing files, a bad config or map, an app that failed to start, or Playwright errors. `snapshot` exits 0 when every active rule is mapped. `fix` exits 1 on any ambiguous, unresolved or not_in_map hash.

## 5. Fix missing rules by hand
- Add only hashes you read from the live DOM (`st-emotion-css check --dump /tmp/dump.json --screenshots /tmp/shots`). When fixing by hand rather than via `fix`, you may keep old hashes so other versions still work.
- If a hash is shared by many elements, scope the rule by a stable parent instead.
- If a target is ambiguous, record its location first. Don't guess; a wrong match changes the layout.
- Take before and after screenshots at each viewport, and revert unintended layout shifts.

## 6. Make the deployed environment match local
- Make sure the deployed image includes `.streamlit/config.toml` (for example `COPY .streamlit ./.streamlit` in the Dockerfile). Without it, the host runs the default theme, so color-dependent hashes differ and settings like `enableStaticServing` are lost.
- Confirm which Streamlit version the deployment actually runs before you compare hashes. You can check a deployed URL with `st-emotion-css check --url https://...`.

## 7. Clean up
- Delete `unused` rules and long-standing **not seen** rules in a separate, reviewed change.
- After every Streamlit version change, keep the refreshed map (`fix --resnapshot`) so the next change can be repaired automatically.
