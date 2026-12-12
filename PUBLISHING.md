# Publishing streamlit-emotion-css to PyPI

This follows the same approach as [Oncorporation/filesystem_server](https://github.com/Oncorporation/filesystem_server), without the MCP Registry steps. Pushing a `v*` tag runs `.github/workflows/publish.yml`. The workflow builds with `python -m build`, publishes with `pypa/gh-action-pypi-publish` using **PyPI Trusted Publisher (OIDC)** (no token secret; `skip-existing: true`), then polls pypi.org until the new version is visible. A manual `workflow_dispatch` run uses the version in `pyproject.toml`.

## First release (manual, once)
GitHub Actions can't create a new PyPI project, so upload the first release by hand:

```bash
rm -rf dist build *.egg-info
python -m pip install --upgrade build twine
python -m build
python -m twine check dist/*
python -m twine upload dist/*      # PyPI username __token__, password = an API token
```

Then, on PyPI: open the project, go to **Settings → Publishing → Add a new publisher → GitHub**, and enter owner `Oncorporation`, repository `streamlit-emotion-css`, workflow `publish.yml`, environment blank. After that, CI publishes every tag.

## Every later release
1. Bump `version` in `pyproject.toml` and `__version__` in `src/st_emotion_css/__init__.py`.
2. Run `git commit -am "Bump version to X.Y.Z"`, then `git fetch` and `git push` (never force-push).
3. Run `git tag vX.Y.Z`, then `git push origin vX.Y.Z`.
4. Watch the **Publish to PyPI** run in the Actions tab.

CI (`ci.yml`) runs the browser-free test suite on Python 3.10–3.13 for every push and pull request.
