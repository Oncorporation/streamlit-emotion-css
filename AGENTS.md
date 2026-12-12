# AGENTS.md: streamlit-emotion-css

For coding agents working **in a Streamlit project** that uses this tool, and for agents working **on this repo**.

## Using the tool in a Streamlit project
Follow [skills/streamlit-emotion-css/SKILL.md](skills/streamlit-emotion-css/SKILL.md). In short:
1. Install it into the app's own environment (`uv add --dev "streamlit-emotion-css[browser]"`) and run `st-emotion-css init`.
2. Read the app's Streamlit code and fill in `.st-emotion-css.toml`: the `sources`, the `[app]` start command and URL, the `viewports`, and one `[[state]]` per page, dialog or mode that shows styled elements. Each state is a few plain Playwright steps. Don't record a walkthrough with codegen.
3. Before any Streamlit version change (upgrade or downgrade), run `snapshot --tag` (map plus a tag in every hash rule; `--dry-run` shows the diff). After the change, run `fix --dry-run`, then `fix --resnapshot`, then `recheck --untag-confirmed`. The tags are for humans and the JSON map is for the tool: every tag still left in the code marks a rule to look at. Comments like `/* previous version rule: .abc123 */` (written above allowlisted rules) are permanent: never remove them. `inventory` lists rules with no tag and no such comment as MISSED.
   After changing the Streamlit version, update **every** pin so the deployed version matches the one the fix ran on: `pyproject.toml`/`uv.lock` (via `uv add streamlit==<version>`), `requirements.txt`, the `Dockerfile` or any other deployment pin. Check them with `grep -rn streamlit pyproject.toml requirements.txt Dockerfile`.
   Reviewed not-seen rules can be listed in `known_not_seen` (optionally with a `label`) so they are reported but don't fail the run.
4. Every **not seen** rule means a state is missing. Read the code to find what shows that element and add a state. You can inspect the live page with the Playwright MCP server. Then rerun.

## Working on this repo
- Layout: `src/st_emotion_css/` (`cli`, `config`, `steps`, `appserver`, `inventory`, `browser`, `snapshot`, `fix`), `tests/` (no browser), `tests/e2e/` (`ST_EMOTION_CSS_E2E=1`), `examples/`, `skills/`.
- Keep the tool generic: nothing app-specific in code. App behavior belongs in a config or in `examples/`.
- Run `pytest` before committing. Keep changes minimal. Don't force-push.
