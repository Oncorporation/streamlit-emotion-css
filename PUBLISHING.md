# Publishing streamlit-emotion-css to PyPI

This follows the same approach as [Oncorporation/filesystem_server](https://github.com/Oncorporation/filesystem_server), without the MCP Registry steps. Pushing a `v*` tag runs `.github/workflows/publish.yml`. The workflow builds with `python -m build`, publishes with `pypa/gh-action-pypi-publish` using **PyPI Trusted Publisher (OIDC)** (no token secret; `skip-existing: true`), then polls pypi.org until the new version is visible. A manual `workflow_dispatch` run uses the version in `pyproject.toml`.

## First release
Done: 0.1.0 was published on Dec 14, 2026 through a PyPI pending publisher, so no token or manual upload was needed. For a brand-new project, add a pending publisher at https://pypi.org/manage/account/publishing/ (owner `Oncorporation`, repository `streamlit-emotion-css`, workflow `publish.yml`, environment blank), then run the workflow.

PyPI never accepts the same version twice, even after a deletion, so every fix to the package page needs a version bump. The README uses absolute `raw.githubusercontent.com` image URLs so images render on PyPI.

## Every later release
1. Bump `version` in `pyproject.toml` and `__version__` in `src/st_emotion_css/__init__.py`.
2. Run `git commit -am "Bump version to X.Y.Z"`, then `git fetch` and `git push` (never force-push).
3. Run `git tag vX.Y.Z`, then `git push origin vX.Y.Z`.
4. Watch the **Publish to PyPI** run in the Actions tab.

CI (`ci.yml`) runs the browser-free test suite on Python 3.10–3.13 for every push and pull request.
