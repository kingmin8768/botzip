<p align="center">
  <img src="web/botzip.svg" width="76" alt="">
</p>
<h1 align="center">Botzip · 봇집</h1>
<p align="center"><strong>Ask your bots the same question, or let one divide the work.</strong></p>
<p align="center">
  <a href="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml"><img src="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml/badge.svg?branch=main" alt="Botzip checks"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.10%2B-25658c" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-087869" alt="MIT"></a>
</p>
<p align="center">
  <a href="README.md">한국어</a> ·
  <a href="#download"><strong>Download for Windows, macOS or Linux</strong></a> ·
  <a href="https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-source.zip">Source ZIP</a> ·
  <a href="https://github.com/kingmin8768/botzip/releases/tag/v0.2.0-beta.3">v0.2.0-beta.3</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

Botzip is a single-user messenger that runs on your computer. Invite local models, HTTP bots, MCP tools and devices into separate project rooms. Try the built-in tools without signing up or entering an API key.

![A bookshop uses the folder bot, then extracts open tasks and links from a single message](docs/chat-en.png)

<details>
<summary>See the knowledge graph and mobile layout</summary>

![Knowledge graph for a fictional book club](docs/graph.png)

<p align="center">
  <img src="docs/mobile-en.png" width="35%" alt="Mobile chat">
  <img src="docs/mobile-graph.png" width="35%" alt="Mobile knowledge graph">
</p>
</details>

## Download

Choose the package for your computer and extract the whole archive. **Python is included.** Keep the terminal open while you use Botzip.

| System | Download | Start in the `botzip` folder |
| --- | --- | --- |
| Windows | [x64](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-windows-x64.zip) · [ARM64](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-windows-arm64.zip) | Double-click **`start.cmd`** |
| macOS | [Apple Silicon](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-macos-arm64.tar.gz) · [Intel](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-macos-x64.tar.gz) | Double-click **`start.command`** |
| Linux (glibc) | [x64](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-linux-x64.tar.gz) · [ARM64](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-linux-arm64.tar.gz) | Run **`sh start.sh`** in a terminal |

On a Mac, check **About This Mac** for Apple silicon or Intel. On Linux, `uname -m` prints `x86_64` (x64) or `aarch64` (ARM64). The Linux downloads target glibc distributions such as Ubuntu and Debian. For Alpine, use the source with Python 3.10+.

The Mac downloads are not notarized by Apple. If macOS blocks a launcher, see [Apple’s guidance](https://support.apple.com/en-us/102445) or use the [source ZIP](https://github.com/kingmin8768/botzip/releases/download/v0.2.0-beta.3/botzip-source.zip). Keep system protections enabled.

<details>
<summary>Run from source with Python 3.10+</summary>

No pip install or build step is needed for the core app. From the source ZIP, run only the last line in the folder containing `hub.py`. On Windows use `py -3 hub.py --open`.

```sh
git clone https://github.com/kingmin8768/botzip.git
cd botzip
python3 hub.py --open
```

</details>

## Get your first result

1. Choose **English** next to the logo in the chat list. Open **프로젝트 대화방** if you see the list first. The language switch preserves your drafts, saved messages, room names and bot handles. Some server errors and integration prompts are still in Korean.
2. In an empty group chat, choose **Organize book club notes**. Add a line such as `- [ ] Return books` and press **Send message**. The **To-do list** and **Links** tools run on this computer. The links are never opened.
3. Choose **Ask again** to edit your question or **Save Markdown** to download the question and results. In an existing group chat, start from **Ask together** under the message box.

If your browser does not open, use the URL printed in the terminal. Stop with `Ctrl+C`. [Connect a sample HTTP bot](examples/README.md#http-contract) · [Data handling](SECURITY.md) · [Release notes](CHANGELOG.md)

## Three ways to ask

| Goal | How it works |
| --- | --- |
| Ask one bot | Type `@` and use ↑ ↓ and Enter to choose a recipient. Try typing `@folder` and pressing Enter to insert `@폴더봇`. Add your question and send. In a direct chat, just send the question. |
| Compare answers | Choose **Ask together**, select 2–4 tools or invited bots and send one message. Replies arrive independently. If one bot fails, the others keep their answers. |
| Split the work | Type `@lead` and press Enter to insert `@메인`. Ask it to assign work. The coordinator delegates up to four tasks to invited bots and returns a summary in the same room. |

The lead can rephrase a request or skip a bot you mentioned. **To send the same text to every intended bot, select them in Ask together.** To count the original characters, choose **Text stats** or send the text directly to a word count bot. Check the task instructions and individual replies below the summary for details the model may have missed.

A plain group message saves a note. Try `Book club → meets on → Saturday` and open **Knowledge graph**. Select the relationship to find its source. **Ctrl+K** (Mac **⌘K**) finds rooms and bots.

## Connect a local model

1. Start a chat model in [Ollama](https://docs.ollama.com/api/openai-compatibility), [LM Studio](https://lmstudio.ai/docs/developer/openai-compat) or [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md).
2. Open **Connect** in a group room. If you already have a connection, choose **Add connection**. Pick the server and click **List models on this PC**. Select a chat model.
3. **Verify and save** sends a real test request. Try `BookBot` for the name and `Suggest names for book clubs.` for the role. Choose **Create bot and open chat**. After the prefilled `@BookBot`, type `Suggest one name for a group that reads by moonlight.` and send.
4. For delegation, choose **Connection settings → Use as @메인 in this room**. Invite only the folder bot for a first test. Ask the lead to have `@폴더봇` list the top-level folders. Compare its summary with the actual folder names.

Model discovery sends no tokens. It queries fixed loopback endpoints for Ollama (11434), LM Studio (1234) and llama.cpp (8080). For a custom port or authenticated endpoint, type the model ID and open **Server and credentials**. Enter the full URL, such as `http://127.0.0.1:8080/v1/chat/completions`, and any required key. The JSON Schema option only applies to task planning. Turn it off for servers that do not support structured output. A chat model can pass verification and still struggle to plan tasks.

## Connect other tools

- The built-in code bot (`@코드봇`) and default lead use a signed-in Codex CLI. You can replace the lead per room.
- Start with the [HTTP example](examples/README.md#http-contract) or adapt [team.example.json](team.example.json). Keep only trusted services in `team.local.json` and run `python hub.py --team-config team.local.json --open`. The example endpoints are placeholders.
- Guides in Korean cover [CLI subscriptions](docs/subscriptions.md), [MCP tools](docs/outbound-mcp.md), [devices](docs/devices.md), [the local inbox](docs/local-bridge.md) and [relays](docs/agent-relay.md). For optional packages such as Google Sheets and the managed dots integration, use the source with a full Python installation. Managed dots requires Python 3.11+.

## Your data

Each computer keeps its own conversations and connections. Botzip does not sync them automatically.

Botzip listens on `127.0.0.1`. It tries 8765 on first launch and remembers the chosen port for that workspace. If that port is busy, check whether the hub is already running. `--port 0` selects a temporary port. Keep the same port for paired clients.

The workspace lives in `~/.botzip/<project-hash>/` by default. Use the same starting folder when you upgrade, or set `--project` and a private `--data-dir` outside the repository. Treat the SQLite database and its backups as private.

**Ask together** sends the current message to each selected bot without adding room history or attached knowledge. A CLI may read the project directory and contact its provider. Other requests may include project details, recent exchanges or related sources. Connection checks and calls can consume account quota. Review the [data flow](SECURITY.md) before connecting a service.

Run `python -B -X utf8 -m unittest discover -s tests -t .` for the default suite. [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE) · [Third-party notices](web/vendor/PROVENANCE.md)
