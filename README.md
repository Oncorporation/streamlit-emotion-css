<p align="center">
  <img src="https://raw.githubusercontent.com/Oncorporation/streamlit-emotion-css/main/assets/banner.png" alt="streamlit-emotion-css" width="100%">
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Oncorporation/streamlit-emotion-css/main/assets/logo.png" alt="streamlit-emotion-css logo" width="96" height="96">
</p>

# streamlit-emotion-css

Upgrade Streamlit without breaking your custom CSS. `streamlit-emotion-css` is an open-source command-line tool plus an agent skill that records the `.st-emotion-cache-*` selectors your styles rely on before a version change, then rewrites them to the new hashes afterward, so you can stop pinning old versions.

**Works with** Claude Code, GitHub Copilot, Codex, Cursor, Cline, Amp and any client that reads [Agent Skills](https://agentskills.io) or `AGENTS.md`. See [Install the agent skill](#install-the-agent-skill).

Streamlit's emotion-cache class hashes change between versions and with theme colors. If your custom CSS targets them, a version change silently breaks your layout. `st-emotion-css` is a small command-line tool, plus an agent skill, that does the following:

- **inventory**: lists every active `.st-emotion-cache-*` rule in your sources (Python strings, `.css`, `.html`). It needs no browser.
- **snapshot**: run this *before* a version change. It opens your app in Playwright, drives it through your named states and viewports, and records, for every hash, the element it styles: source file and line, hash, stable anchor, DOM path, state and viewport. The result is a JSON map you commit.
- **fix**: run this *after* the version change. It re-finds each recorded element, reads its new hash, and rewrites the selector (and any tag) only when every element agrees on one new hash.
- **check / recheck**: live-check the rules. `recheck` also flags every rule whose element was **not seen** in any state, so you can add the missing state.

App-specific details live in one config file, `.st-emotion-css.toml`, which your coding agent fills in from your Streamlit code (see [the skill](skills/streamlit-emotion-css/SKILL.md)). The tool itself stays generic.

<p align="center">
  <img src="https://raw.githubusercontent.com/Oncorporation/streamlit-emotion-css/main/assets/before-after.png" alt="Wrdler on Streamlit 1.67.0: broken grid with old hashes next to the repaired grid after st-emotion-css fix" width="100%">
</p>
<p align="center"><em>Wrdler on Streamlit 1.67.0: the grid collapses with the previous version's hashes (left) and is repaired by <code>st-emotion-css fix</code> (right).</em></p>

## Install

Install it into the **same environment as your app**. The hashes depend on the Streamlit version installed there, and the map records that version.

```bash
uv add --dev "streamlit-emotion-css[browser]"     # or: pip install "streamlit-emotion-css[browser]"
uv run python -m playwright install chromium       # once
```

`inventory` works without the `[browser]` extra (Playwright). Python 3.10+.

## Install the agent skill

The skill is one file, [`skills/streamlit-emotion-css/SKILL.md`](skills/streamlit-emotion-css/SKILL.md). It tells your coding agent how to set up the config and run the version-change workflow. It still needs the CLI above to be installed in your app's environment.

```bash
npx skills add Oncorporation/streamlit-emotion-css
```

That uses the `skills` CLI via npx. It copies the skill into `./.agents/skills/streamlit-emotion-css` of the current project (the shared folder Cursor, Amp, Cline and Codex read). For other agents, or to install it yourself, copy **only** the skill folder (see the commands after the next block).

To install it user-wide instead, add `-g`. **VS Code and Visual Studio** use the skill through GitHub Copilot, which the `skills` CLI lists as "GitHub Copilot" (agent id `github-copilot`). It only detects it automatically when `~/.copilot` exists, so name it:

```bash
npx skills add Oncorporation/streamlit-emotion-css -g                      # user-wide, pick agents
npx skills add Oncorporation/streamlit-emotion-css -g -a github-copilot    # VS Code / Visual Studio (Copilot): ~/.copilot/skills
npx skills add Oncorporation/streamlit-emotion-css -g -a '*' -y            # every supported agent, no prompts
```

On Windows `~/.copilot/skills` is `%USERPROFILE%\.copilot\skills`. For a repo shared with others, or if your Visual Studio version doesn't pick up the user-wide folder, copy the skill into the repo's `.github/skills/` (below), which Copilot reads in any editor.

Manual copy:

```bash
git clone --depth 1 https://github.com/Oncorporation/streamlit-emotion-css.git /tmp/streamlit-emotion-css
SKILL=/tmp/streamlit-emotion-css/skills/streamlit-emotion-css

# Claude Code: user-wide, or for this project
mkdir -p ~/.claude/skills && cp -R "$SKILL" ~/.claude/skills/
mkdir -p .claude/skills   && cp -R "$SKILL" .claude/skills/

# GitHub Copilot: this project, or user-wide
mkdir -p .github/skills   && cp -R "$SKILL" .github/skills/
mkdir -p ~/.copilot/skills && cp -R "$SKILL" ~/.copilot/skills/

# Agents store (Codex, Cline, Amp, Copilot): this project, or user-wide
mkdir -p .agents/skills   && cp -R "$SKILL" .agents/skills/
mkdir -p ~/.agents/skills && cp -R "$SKILL" ~/.agents/skills/
```

**Cursor** reads [`AGENTS.md`](AGENTS.md) from the project root. Copy it into your app's repo, or point your Cursor rules at it.

## Configure

```bash
uv run st-emotion-css init      # writes a starter .st-emotion-css.toml
```

```toml
sources = ["app.py", "pages/*.py"]           # files whose CSS uses emotion-cache hashes
tag_prop = "--app-css"                         # optional tag property (see the skill)
map = ".st-emotion-css/map.json"

[app]
start = "streamlit run app.py --server.headless true --server.port 8501"
url = "http://localhost:8501"
viewports = ["1280x900", "390x844"]
# busy_selector = ".my-spinner"               # optional: wait while this matches

[[state]]                                      # "load" (just open the URL) is built in
name = "load"

[[state]]
name = "settings_dialog"
goto = "?page=settings"                        # query string, path, or full URL
steps = [
  { click = ".st-key-open_settings button" },
  { wait_for = "[role=dialog]" },
]
```

Steps are plain Playwright actions: `goto`, `click`, `click_all` (with `limit`, `until`, `delay`, and `ranges` for templates like `.st-key-cell_{r}_{c} button`), `fill` (`text`, `press`), `select` (`value`), `press`, `hover`, `wait_for`, `wait` (ms), and `scroll_to`. Any step accepts `optional = true` and `timeout`. If a step fails, the failure is noted against its state and that state's remaining steps are skipped.

**Start or attach:** by default the tool runs `[app].start` from the config's folder, waits for `[app].url`, and stops the app afterwards. If you pass `--url`, use `--no-start`, or leave out `start`, it attaches to an app that is already running. If something already answers on the URL, it attaches instead of starting a second app.

## Version change workflow (upgrade or downgrade)

```bash
# 1. On the CURRENT Streamlit version: map every hash to its element and tag every rule
uv run st-emotion-css snapshot --tag --dry-run   # optional: show the diff, write nothing
uv run st-emotion-css snapshot --tag
git add -A && git commit -m "emotion-css snapshot and tags"

# 2. Change Streamlit: upgrade...
uv add "streamlit==1.68.0"
#    ...or downgrade
uv add "streamlit==1.67.0"
#    Then update every other pin too (requirements.txt, Dockerfile, ...): see below.

# 3. Preview, then write the new hashes (tags are updated too) and refresh the map
uv run st-emotion-css fix --dry-run
uv run st-emotion-css fix --resnapshot

# 4. Recheck live; remove the tag of every rule the check confirms at its location
uv run st-emotion-css recheck --untag-confirmed --dry-run   # optional preview
uv run st-emotion-css recheck --untag-confirmed

# 5. Humans: search the code for the tag property (grep -rn -- "--app-css" .).
#    Every tag still there marks a rule that needs a look.
```

### Tags and the JSON map: two readers

The **tags** (a CSS custom property inside each hash rule, `--app-css` by default; set `tag_prop`) are for **humans** who read the code and fix styles. The **JSON map** (`.st-emotion-css/map.json`) is for the **tool**: it stores each hash's live elements so `fix` can re-find them. Use both. Tags exist during a version change and are removed once a rule is confirmed fixed, so the tags left in the code are the to-do list.

- **`snapshot --tag`** writes a tag into every active hash rule that has none, after building the map. Format: `"<file>[ <description>] <hashes>[ @ <location>]"`. The description is the comment directly above the rule, word for word (left out when there is none, never invented); the location is the anchor from the map. Allowlisted rules get their label at the end (for example `previous version rule`). Existing tags are never duplicated or reformatted, and `unused` tags are left as they are. `--dry-run` prints the diff and writes neither the sources nor the map. Files with CRLF line endings are refused, and a Python file that would stop parsing is not written.
- **`fix`** keeps updating the hashes inside tags.
- **`recheck --untag-confirmed`** removes the tag line from each rule the live check confirms present at its location on the current version. It **keeps** tags on rules that are not seen, `unused`, allowlisted or ambiguous in the map, and on rules whose element is not found at its location. Only the tag line is removed; the rest of the CSS stays byte-identical. `--dry-run` prints the diff.
- **Previous-version comments (permanent).** For allowlisted `known_not_seen` rules that really are not seen, `snapshot --tag` also writes a plain comment directly above the rule, for example `/* previous version rule: .ig7yu6 */`, once (never duplicated). **No command ever removes these comments**, and no command removes any other human comment.
- **`inventory` and "missed" rules.** `inventory` lists every active `.st-emotion-cache-*` rule as tagged, previous-version comment (no tag), confirmed in the map (tag removed after the rule was confirmed), or **MISSED**: no tag, no previous-version comment and not confirmed in the map. Missed rules are listed with file, line and selector. `inventory --fail-on-untagged` exits 1 while any rule is missed. Fix them with `snapshot --tag`.

After changing the Streamlit version, update **every** pin so the deployed version matches the one the fix ran on: `pyproject.toml`/`uv.lock` (via `uv add streamlit==<version>`), `requirements.txt`, the `Dockerfile` or any other deployment pin. Check them with `grep -rn streamlit pyproject.toml requirements.txt Dockerfile`.

To go back, run the same steps in reverse. The refreshed map from step 3 is the snapshot for the next change.

The fix report groups hashes as `changed`, `unchanged`, `ambiguous` (elements disagree; scope the rule by a stable parent), `unresolved` (the saved path no longer finds the element), `skipped` (recorded only in states you didn't run), `not seen` (never on screen during the snapshot), and `not_in_map` (hashes added since the snapshot). `--fix` replaces the old hash rather than keeping it as a fallback. Use the same theme (`.streamlit/config.toml`) and the same states for snapshot and fix.

### Known not-seen rules (allowlist)

Some active rules are known never to be on screen in the configured states, for example leftovers from an earlier Streamlit version. List them in `known_not_seen` so they don't fail `snapshot`, `fix --resnapshot`, `check` or `recheck`:

```toml
known_not_seen = [
  "abc123",                                                     # plain string
  { rule = "ckafi0 .v4979v", label = "previous version rule" }, # optional label
]
```

- **Key:** an entry matches a rule when it lists exactly the hashes in that rule's selector. Order, leading dots and repeats don't matter, so `tqxvbr` matches a rule that uses `.tqxvbr` twice. A rule with two hashes needs both listed. One entry covers every rule with that hash list.
- **Reports:** allowlisted rules still appear, as `not seen (allowed)` or `not seen (<label>)`, and `missing rule (<label>)` in the live check. `snapshot` prints how many not-seen rules were allowed, and notes any entry that matches no not-seen rule.
- Rules tagged `unused` keep their current treatment. Ambiguous rules are never allowed away.

## Commands

| Command | What it does |
|---|---|
| `st-emotion-css init [--force]` | Write a starter config |
| `st-emotion-css inventory [--fail-on-untagged] [--map FILE]` | List every hash rule: tagged, previous-version comment, confirmed, or MISSED (no browser) |
| `st-emotion-css check` | Inventory, then check tagged rules in the live app |
| `st-emotion-css recheck [--untag-confirmed] [--dry-run]` | `check`, plus the **not seen** report; optionally remove the tags of confirmed rules |
| `st-emotion-css snapshot [--map FILE] [--tag] [--dry-run]` | Map hashes to elements before a version change; `--tag` also tags every untagged rule |
| `st-emotion-css fix [--map FILE] [--dry-run] [--resnapshot]` | Rewrite changed hashes after a version change |

Shared flags: `[paths...]`, `--files`, `--config`, `--tag-prop`, `--url`, `--no-start`, `--viewport 1280x900,390x844`, `--state a,b` (alias `--scenarios`; default: every configured state), `--timeout`, `--screenshots DIR`, and `--dump FILE`.

The flag style of the original `tools/check_emotion_css.py` still works: `--inventory-only`, `--snapshot[=FILE]`, `--fix[=FILE]`, and no flag for a live check.

**Exit codes:** 0 clean; 1 something flagged (missed rules with `--fail-on-untagged`, missing tagged rules, an unmapped active rule after a snapshot, `ambiguous`/`unresolved`/`not_in_map` after a fix, or **not seen** rules on recheck); 2 setup errors (no files, bad config or map, the app didn't start, Playwright missing or failing).

## Examples

- [`examples/minimal`](examples/minimal): one rule and two states. `cd examples/minimal && st-emotion-css snapshot && st-emotion-css recheck`.
- [`examples/wrdler`](examples/wrdler/.st-emotion-css.toml): the config for [Wrdler](https://huggingface.co/spaces/Surn/wrdler). It has 7 states (board, played, game over, leaderboards, settings), a spinner `busy_selector`, and the existing `--wrdler-css` tags.

## For coding agents

See [AGENTS.md](AGENTS.md) and [skills/streamlit-emotion-css/SKILL.md](skills/streamlit-emotion-css/SKILL.md).

## Development

```bash
uv venv && uv pip install -e ".[test]" && uv run pytest
# end-to-end (starts examples/minimal with Streamlit + Chromium):
uv pip install -e ".[browser,test]" streamlit && uv run python -m playwright install chromium
ST_EMOTION_CSS_E2E=1 uv run pytest tests/e2e
```

The code was extracted from Wrdler's `tools/check_emotion_css.py`. Licensed under [Apache-2.0](LICENSE).
