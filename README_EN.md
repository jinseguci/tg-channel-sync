# tg-channel-sync · Telegram Channel Sync & History Migration

[简体中文](README.md) · **English**

**[Download the Windows x64 comment backup edition (ZIP)](https://github.com/jinseguci/tg-channel-sync/releases/download/comments-v0.6.2-2/tg-channel-sync-v0.6.2-comments.2-windows-x64.zip)** · [Release notes and SHA-256 checksums](https://github.com/jinseguci/tg-channel-sync/releases/tag/comments-v0.6.2-2) · [Comment backup guide](#back-up-channel-comments)

## Overview

tg-channel-sync is a self-hosted Telegram channel forwarder and history migration tool with a Web UI. This fork of [RRHTY/tg-channel-sync](https://github.com/RRHTY/tg-channel-sync) v0.6.2 adds comment backup. It copies comments and media into the discussion thread of each destination post and can pick up new replies on older posts.

## Features

| Mode | Purpose |
| --- | --- |
| Automatic sync | Forward new messages between channels, groups, Saved Messages and private chats with people or bots. For two-way private sync, add a rule in each direction. |
| API history copy | Copy a selected message range through a signed-in Telegram account. For channel-to-channel copies, you can also [back up post comments](#back-up-channel-comments). |
| Media re-upload | Download media and upload it to the destination, including large files and media groups. |
| JSON export restore | Import a single-chat `result.json` export from Telegram Desktop with its local media files. |

Message-type filters, regular-expression rules, resumable history tasks, duplicate detection, and multiple upload bots are supported. Reply restoration and linked-message rewriting are best effort: the referenced messages must already have destination mappings. Full preservation of the source channel's structure is not guaranteed.

JSON import has unresolved bugs. Validate a small batch before a larger migration. It restores ordinary replies but cannot restore native quoted excerpts. The tool does not create Telegram exports or automatic backups.

## Quick start

### Windows x64 comment backup edition

Extract the [Windows ZIP](https://github.com/jinseguci/tg-channel-sync/releases/download/comments-v0.6.2-2/tg-channel-sync-v0.6.2-comments.2-windows-x64.zip) to a writable folder and run the included `.exe`. No Python installation is required. The app displays `v0.6.2-comments.2`. Look for **Back up post comments** under **History sync → API copy**.

> [!IMPORTANT]
> To keep existing progress, exit the old app, back up its entire folder, then place the new EXE alongside the existing `config.json` and `data/`. A fresh folder has no record of earlier copies and may produce duplicate posts. Never run two instances against the same database.

### Linux and upstream builds

For comment backup on Linux, build this fork with Docker Compose below. The [upstream v0.6.2 Windows and Linux packages](https://github.com/RRHTY/tg-channel-sync/releases/tag/v0.6.2) do not include this feature.

To run the upstream Linux build, extract the archive and run these commands.

```bash
cd tg-channel-sync-v0.6.2-linux-x64
chmod +x tg-channel-sync-v0.6.2-linux-x64
./tg-channel-sync-v0.6.2-linux-x64
```

The Linux executable requires **glibc ≥ 2.35**; Alpine/musl is unsupported. Use Docker Compose when appropriate for your server.

### Docker Compose

```bash
git clone https://github.com/jinseguci/tg-channel-sync.git
cd tg-channel-sync
touch config.json
mkdir -p data temp
docker compose up -d --build
```

For an existing installation, keep your current `config.json`. PowerShell commands and persistence settings are documented in the [usage guide (Chinese)](docs/usage.md#docker-部署).

### First-time setup

Open `http://127.0.0.1:8011` and configure a Bot Token. API history copy and media re-upload also require API ID, API Hash, and auxiliary-account login. Keep `config.json` and `data/` when moving an installation or making a backup.

The UI supports English and Simplified Chinese. It uses the first supported browser language, falling back to English. Change it from the language icon beside GitHub, initial setup, or theme settings. Changes apply immediately and are remembered in your browser. Channel names, rule content, current message previews, and raw logs keep their original text.

> [!WARNING]
> The Web UI has no built-in authentication. Access is local-only by default. For remote access, use a VPN or an authenticated reverse proxy; do not expose the console directly to the public internet.

## Back up channel comments

Comment backup is off by default. It runs only during manual channel-to-channel history copies.

1. Link a discussion group to each channel **before copying posts**. Check who can see the destination group. Your signed-in account will post the comments there.
2. Sign in with an account that can read the source posts, comments and media, publish posts in the destination channel, and send messages and files in its discussion group.
3. Open **History sync → API copy**. Set both endpoints to **Channel / group** and enter the two **channel IDs**. The app finds the groups automatically. For a private post link such as `https://t.me/c/1234567890/123`, the channel ID is `-1001234567890`. To test a single post, set both message IDs to `123`. For an album, include its full ID range.
4. Select **Back up post comments** and click **Start sync**. Media, files and reply relationships are enabled by default. You can optionally add the original author and time to text and captions. Check the resulting thread on the destination post.

To recover missing or new comments, keep the original database and enable **Back up post comments** and **Comments only**. Include complete albums in the selected range. This mode checks previously copied posts, skips confirmed comments and sends no channel posts. Turn off **Comments only** to resume normal backups. Automatic sync does not monitor comments, and later edits and deletions are not mirrored. If a destination post has no discussion thread, the app logs an error. See the [detailed guide in Chinese](docs/comment-backup.md).

## Python libraries

| Library | Role |
| --- | --- |
| [aiogram](https://docs.aiogram.dev/) | Telegram Bot API receiving and sending |
| [pyrofork](https://github.com/Mayuri-Chan/pyrofork), TgCrypto-pyrofork | User-account MTProto sessions, history access, and cryptographic acceleration |
| [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://uvicorn.dev/) | Web API and application server |
| [aiosqlite](https://aiosqlite.omnilib.dev/) | Async SQLite storage for rules, message mappings, and delivery records |
| python-multipart | Web form parsing |
| aiohttp-socks, PySocks | Telegram client proxy support |

See [requirements.txt](requirements.txt) for dependencies and the [development guide (Chinese)](docs/development.md) for Python 3.10+ source installation and native builds.

## Screenshots

| Dashboard: layout 1 | Dashboard: layout 2 | Settings |
| :---: | :---: | :---: |
| <img width="1370" height="2179" alt="image" src="https://github.com/user-attachments/assets/c44a2c18-761b-47c4-b5c4-b41d65046e45" /> | <img width="280" alt="Telegram channel sync dashboard, layout 2" src="https://github.com/user-attachments/assets/4d7efb37-f610-446f-90c9-57230bc07738" /> | <img width="280" alt="Telegram channel sync settings" src="https://github.com/user-attachments/assets/cc4bcb13-d747-4ba3-844b-c3a829be6e54" /> |

## License

[MIT](LICENSE)
