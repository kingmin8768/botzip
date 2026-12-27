<p align="center">
  <img src="web/botzip.svg" width="80" alt="">
</p>
<h1 align="center">봇집 · Botzip</h1>
<p align="center"><strong>Bring the bots you already use into one project chat.</strong></p>
<p align="center">
  <a href="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml"><img src="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml/badge.svg?branch=main" alt="Botzip checks"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.10%2B-25658c" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-087869" alt="MIT"></a>
</p>
<p align="center"><a href="README.md">한국어</a> · <a href="examples/README.md">Build a bot</a> · <a href="CONTRIBUTING.md">Contribute</a> · <a href="SECURITY.md">Security</a></p>

Botzip runs on your computer. Invite different bots into each room, mention one directly or let <code>@메인</code> split a task and bring the results back. Messages and source-linked notes stay organized by room. The interface is in Korean.

![A fictional bookshop room with folder listings, a note and the local word count bot](docs/chat.png)

<details>
<summary>Knowledge graph and mobile views</summary>

![Knowledge graph for a fictional book club](docs/graph.png)

<p align="center">
  <img src="docs/mobile.png" width="35%" alt="Mobile chat">
  <img src="docs/mobile-graph.png" width="35%" alt="Mobile knowledge graph">
</p>
</details>

## Try it without an account

Extract the [source ZIP](https://github.com/kingmin8768/botzip/archive/refs/heads/main.zip) or clone the repository. With Python 3.10 or later, run the commands below. If you downloaded the ZIP, run only the last line from the directory containing `hub.py`. The core hub needs no pip or npm install.

```sh
git clone https://github.com/kingmin8768/botzip.git
cd botzip
python hub.py
```

1. Open [the local hub](http://127.0.0.1:8765). On narrow screens, select **프로젝트 대화방** in the chat list.
2. Send `@폴더봇 list folders`. The built-in bot lists visible top-level directories in your project. By default this is the directory you started in.
3. Send `Book club → meets on → Saturday` as a group message. Open **지식 그래프** to see the relationship and its source.
4. Try the [local HTTP bot](examples/README.md) to connect your own code. No AI account is involved.

Use `py -3` on Windows or `python3` on macOS and Linux if needed. If the port is busy, run `python hub.py --port 0` and open the printed URL. Stop with Ctrl+C.

## Add a model or service

| Action | What to expect |
| --- | --- |
| Send a plain message | Saves a note in a group room. In a direct chat it goes to that bot. |
| Mention `@코드봇` | Uses your signed-in local Codex CLI in read-only mode. The model can receive project information. |
| Mention `@메인` | A coordinator plans up to four tasks for invited bots and summarizes the results in the room. It defaults to Codex. You can select a connected model or subscription in the room. |
| Open **연결** | Add a connection, create one or more bots with roles, then invite them to rooms. Verify replies in a direct chat before delegating. |

The [example team file](team.example.json) shows a model endpoint, an HTTP bot and an SSH device. Copy it to `team.local.json`, remove unused entries, configure only trusted destinations and run `python hub.py --team-config team.local.json`. The placeholders require your own services. Detailed guides in Korean cover [CLI subscriptions](docs/subscriptions.md), [MCP tools](docs/outbound-mcp.md), [devices](docs/devices.md) and [relays](docs/agent-relay.md). The managed dots bridge needs Python 3.11 or later.

## Your data

The hub listens on `127.0.0.1`. Start from the same directory to reopen the workspace, or use `--project` and a private `--data-dir` outside the repository. Messages are stored in SQLite under `~/.botzip/<project-hash>/` by default. Connected tools can send data outside your computer and consume account quota. Read the [data flow and reporting guide](SECURITY.md) before connecting an account.

Run `python -m unittest -v` for the default suite. Botzip uses the [MIT license](LICENSE). The bundled graph library has its own [notices and checksums](web/vendor/PROVENANCE.md).
