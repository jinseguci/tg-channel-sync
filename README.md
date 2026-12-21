# tg-channel-sync · 杏铃同步台

[简体中文](README.md) · [English](README_EN.md)

**[下载 Windows x64 评论备份版（ZIP）](https://github.com/jinseguci/tg-channel-sync/releases/download/comments-v0.6.2-2/tg-channel-sync-v0.6.2-comments.2-windows-x64.zip)** · [发布说明与 SHA-256 校验值](https://github.com/jinseguci/tg-channel-sync/releases/tag/comments-v0.6.2-2) · [如何备份评论](#备份频道评论)

本仓库基于 [RRHTY/tg-channel-sync](https://github.com/RRHTY/tg-channel-sync) v0.6.2 开发。复制频道历史帖子时，可以将评论中的文字、图片、视频和文件备份到目标频道对应帖子的评论区，也可以稍后补齐旧帖下的新评论。

## English overview

tg-channel-sync is a self-hosted **Telegram channel forwarder and history migration tool** with a Web UI. It supports real-time mirroring, many-to-many routing, API history copy, Telegram Desktop JSON import and media re-upload. The comment backup edition is available as a [Windows x64 download](https://github.com/jinseguci/tg-channel-sync/releases/tag/comments-v0.6.2-2) or via Docker Compose.

This fork adds **post comment backup** to API history copy. Rerun the same post range to pick up new comments on older posts. See the [English setup guide](README_EN.md#back-up-channel-comments).

## 中文介绍

自托管的 Telegram 频道同步与历史迁移工具。通过 Web 控制台配置同步规则、运行任务和查看日志。评论备份版提供 Windows x64 便携包，也可通过 Docker Compose 部署。

[本仓库发布记录](https://github.com/jinseguci/tg-channel-sync/releases) · [使用指南](docs/usage.md) · [开发与构建](docs/development.md)

## 功能

| 模式 | 用途 |
| --- | --- |
| 自动同步 | 频道、群组、收藏夹、个人和机器人私聊之间转发新消息，支持多对多映射和[私聊双向同步](docs/usage.md#收藏夹与私聊) |
| API 复制 | 通过辅助账号复制指定范围内的历史消息。频道之间可选[备份帖子评论](#备份频道评论)，按讨论串记录进度 |
| 下载重传 | 下载媒体后重新上传，支持大文件和媒体组 |
| JSON 导入 | 从 Telegram Desktop 单聊天导出的 `result.json` 和本地媒体恢复消息 |

支持类型与正则过滤、尽量恢复回复关系、消息链接改写、历史任务续传及多 Bot 上传池。具体支持范围见[功能矩阵](docs/usage.md#功能矩阵)。

支持 Telegram Premium 富文本编辑器的结构化消息，包括标题、表格、列表和内嵌媒体；普通格式与富消息的入口、权限要求见[富消息说明](docs/usage.md#telegram-富文本编辑器与富消息)。

界面支持简体中文和 English，默认跟随浏览器语言。可通过顶部语言图标、首次设置页或主题设置即时切换，选择保存在当前浏览器中。

JSON 导入仍有问题待修复，建议先验证少量消息。

## 快速开始

### Windows x64 评论备份版

下载 [tg-channel-sync-v0.6.2-comments.2-windows-x64.zip](https://github.com/jinseguci/tg-channel-sync/releases/download/comments-v0.6.2-2/tg-channel-sync-v0.6.2-comments.2-windows-x64.zip)，解压到可写目录，双击包内的 `.exe`，无需安装 Python。新版显示 `v0.6.2-comments.2`，可在「历史同步 → API复制」中确认有「备份帖子评论」选项。

> [!IMPORTANT]
> **沿用旧版进度**时，先退出旧程序并备份整个目录，再将新版 EXE 放入原目录，保留 `config.json` 和 `data/`。全新目录没有旧帖的同步记录，向同一频道重跑可能重复发帖。不要同时启动共用同一数据库的两个版本。

### Linux 与上游原版

Linux 用户如需备份评论，请用下方 Docker Compose 命令构建本仓库。上游 [v0.6.2 原生发行包](https://github.com/RRHTY/tg-channel-sync/releases/tag/v0.6.2) 中的 `tg-channel-sync-v0.6.2-windows-x64.zip` 和 `tg-channel-sync-v0.6.2-linux-x64.zip` 均不含本次扩展。

如需运行上游 Linux x64 原版，请先解压并在终端运行以下命令。

```bash
cd tg-channel-sync-v0.6.2-linux-x64
chmod +x tg-channel-sync-v0.6.2-linux-x64
./tg-channel-sync-v0.6.2-linux-x64
```

Linux 原生包要求 glibc ≥ 2.35，不支持 Alpine/musl。NAS 和服务器可使用 Docker Compose。

### Docker Compose

```bash
git clone https://github.com/jinseguci/tg-channel-sync.git
cd tg-channel-sync
touch config.json
mkdir -p data temp
docker compose up -d --build
```

Windows 命令与持久化配置见[Docker 部署](docs/usage.md#docker-部署)。

### 首次配置

打开 `http://127.0.0.1:8011`，按向导填写 Bot Token。API 复制和下载重传还需 API ID、API Hash，并完成辅助账号登录。

> [!WARNING]
> Web 控制台没有内置鉴权。默认仅允许本机访问；远程使用需通过 VPN 或带鉴权的反向代理，勿直接暴露到公网。

## 备份频道评论

评论备份默认关闭，仅用于两个频道之间的 **历史同步 → API复制**。自动同步不会监听新评论。

1. **准备讨论群。** 来源和目标频道都需要关联讨论群。请在复制帖子前给目标频道绑定讨论群，并确认群成员范围。评论由登录账号发到目标讨论群，群成员可以看到这些消息。
2. **检查账号权限。** 在「设置 → Telegram 账号」登录能读取源帖、评论和媒体的账号。该账号还需要能在目标频道发帖、在目标讨论群发送消息和媒体。
3. **填写频道和范围。** 来源、接收方均选「频道 / 群组」，填写两个**频道 ID**，程序会自动查找讨论群。例如，私有帖子链接 `https://t.me/c/1234567890/123` 对应频道 ID `-1001234567890`。试跑这条单帖时，起始和结束消息 ID 都填 `123`。相册请覆盖整组消息。
4. **勾选「备份帖子评论」**，点击「开始同步」。默认包含媒体和文件，并尽量保留评论间的回复关系。可选在文字或媒体说明中附上原作者昵称和时间。完成后打开目标帖的评论区，核对内容和回复层级。

**补齐旧帖评论**时，保留原数据库，勾选「备份帖子评论」和「只补评论」，范围覆盖完整相册。程序只检查已备份的帖子，跳过已确认的评论，不会发送频道正文。恢复常规备份时取消「只补评论」。已备份内容后续的编辑和删除不会同步。

如果目标帖发布时尚未绑定讨论群，之后可能无法为它补发评论。程序找不到对应的讨论串时会记录错误。更多细节见[评论备份使用说明与常见问题](docs/comment-backup.md)。

## 核心 Python 依赖

| 库 | 职责 |
| --- | --- |
| [aiogram](https://docs.aiogram.dev/) | Bot API 消息接收与发送 |
| [pyrofork](https://github.com/Mayuri-Chan/pyrofork)（Pyrogram 分支）、TgCrypto-pyrofork | 用户账号 MTProto 会话、历史读取与加密加速 |
| [FastAPI](https://fastapi.tiangolo.com/)、[Uvicorn](https://uvicorn.dev/) | Web API 与服务运行 |
| [aiosqlite](https://aiosqlite.omnilib.dev/) | 异步 SQLite，保存规则、消息映射与发送记录 |
| python-multipart | Web 表单解析 |
| aiohttp-socks、PySocks | Telegram 客户端代理支持 |

完整依赖见 [requirements.txt](requirements.txt)。

## 界面

| 首页样式 1 | 首页样式 2 | 设置 |
| :---: | :---: | :---: |
| <img width="1462" height="2155" alt="首页样式 1 / tg-channel-sync Web dashboard layout 1" src="https://github.com/user-attachments/assets/0a326892-f753-4794-95bd-5870ca2c4f92" /> | <img width="1462" height="1054" alt="首页样式 2 / tg-channel-sync Web dashboard layout 2" src="https://github.com/user-attachments/assets/4d7efb37-f610-446f-90c9-57230bc07738" /> | <img width="1462" height="2548" alt="设置 / tg-channel-sync settings" src="https://github.com/user-attachments/assets/cc4bcb13-d747-4ba3-844b-c3a829be6e54" /> |

### 频道内容示例

![频道内容预览 1 / Telegram channel content preview 1](https://github.com/user-attachments/assets/7d25932c-2cce-4dea-9879-fde967e2fc21)
<img width="1322" height="776" alt="频道内容预览 2 / Telegram channel content preview 2" src="https://github.com/user-attachments/assets/31141f35-8756-4b69-98e1-7264a5ded53b" />

## 协议

[MIT License](LICENSE)
