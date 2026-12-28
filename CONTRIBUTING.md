# Contributing to Botzip · 기여하기

한국어와 영어 모두 환영합니다. 먼저 [로그인 없이 시작하기](README.md)를 따라 해 보세요. 오류 신고에는 가상 프로젝트로 재현한 단계와 실제 결과를 적어 주세요. 보안 문제는 [비공개 신고 안내](SECURITY.md)를 따릅니다.

Start with the [account-free walkthrough](README.en.md). For a first change, try the [HTTP bot example](examples/README.md) or improve a guide you used. Search existing issues and pull requests before opening a new one. Keep each change focused on one user-visible outcome.

## Good first contributions

- Try the [local bot example](examples/README.md) on your OS. If a step is unclear, propose a specific wording change and the command you tested.
- Turn a reproducible UI bug into a browser test in `tests/test_connections.py`. Cover narrow screens and keyboard navigation with a fictional project.
- Share a small adapter that works on loopback without a service key, with one example request and the expected reply.

Read the [community guidelines](CODE_OF_CONDUCT.md) and the [messenger design guide](DESIGN.md) before submitting UI changes.

## Where to work

| Area | Start here |
| --- | --- |
| Local server and message routing | `hub.py` handles requests, loads the room and records outcomes. `team.py` selects and runs specialists. |
| Projects, rooms and evidence | `workspace.py` stores membership and paths. `knowledge.py` stores relationships with their sources. |
| Connecting an existing bot | `connections.py` manages accounts, bots and routing. Adapters live in `subscription.py`, `outbound_mcp.py`, `outbound_http.py` and `devices.py`. |
| Receiving work from Botzip | `bridge.py` and `bridge_stdio.py` implement the inbox. `agent_relay.py`, `managed_relay.py` and `dots_runtime.py` handle optional integrations. |
| Browser UI | `web/app.js` handles chat, `web/connect.js` handles setup and `web/graph.js` handles evidence. Add UI labels to `web/locale.js`. Keep user content, names and model replies out of the translation table. |
| Packaging | `scripts/package.py` packages a committed tree. `scripts/check_portable.py` runs the bundled launchers on the matching OS and CPU. See the [release checklist](docs/release.md). |
| Tests | `tests/test_*.py` follows the module names. Use temporary directories, synthetic data and loopback services. |

For a new service, try an HTTP adapter or MCP tool first. A bot that can accept an instruction and return text often needs no changes to the hub. For routing changes, test direct messages, delegated tasks and a room where the bot was never invited.

## Run checks

Use Python 3.10+ from the root. The default suite needs no API keys. It creates temporary databases, launches child processes and binds local ports.

```sh
python -B -X utf8 -m unittest discover -s tests -t .
python -m unittest -v tests.test_hub
```

For UI changes, check narrow and wide screens, keyboard navigation, and errors. To run the optional browser tests, install Playwright in a virtual environment and enable the flag for that command.

```sh
python -m pip install playwright==1.60.0
python -m playwright install chromium
BOTZIP_TEST_BROWSER=1 python -B -X utf8 -m unittest discover -s tests -t .
```

In PowerShell, run the same installation commands and replace the last line with this block.

```powershell
$env:BOTZIP_TEST_BROWSER = '1'
try { python -B -X utf8 -m unittest discover -s tests -t . }
finally { Remove-Item Env:BOTZIP_TEST_BROWSER }
```

For a narrower check, `tests.test_compare` covers independent replies, mentions, switching languages and exporting a comparison. `tests.test_connections` exercises setup and the model API with local test servers. Keep real service calls out of the default suite.

Two further checks are opt-in and excluded from CI. `BOTZIP_TEST_CODEX=1` with `tests.test_hub` sends real requests through your signed-in Codex CLI and consumes quota. `BOTZIP_TEST_NATIVE_VAULT=1` with `tests.test_credential_vault` writes and removes a test item in an unlocked macOS or Linux vault. Use a dedicated test account and unset these flags afterwards.

## Send a change

1. Create a branch from the current main branch. For a bug, reproduce it with a failing check before making the fix.
2. Keep the core runnable without third-party Python packages. Keep optional integrations explicit. Preserve existing workspaces, room boundaries and source attribution.
3. Run the relevant checks and the default suite. Review `git diff --cached` and the commits for personal information. Use fictional rooms in screenshots and fixtures.
4. In the pull request, explain what changed, how to reproduce it, which checks passed and what is still unverified. Note changes to data sharing, storage, required permissions or third-party licenses.

[Release checklist](docs/release.md) · [Security policy](SECURITY.md) · [License](LICENSE)
