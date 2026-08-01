# Capture Note Agent

Capture Note Agent 是一个 Windows 截图笔记 Agent，能截图并将其经过 OCR 和 LLM 处理，按设定的格式追加到按日期分类的 Markdown 笔记中并识别待办事项执行命令。

程序界面使用 WinUI 3 ，调用 Windows 系统截图，手动截图的同时自动全屏截图，全局截图会判断截图情况并提取图标，支持配置自定义 OCR API 和 LLM API，保留中间过程文件，自定义 system prompt 和 Markdown 笔记模板，能通过 LLM 识别出待办事项并执行自定义命令，默认支持 Microsoft To Do。 适合整理聊天记录、文档片段、报错信息等需要快速整理归档的笔记内容，同时能识别日程信息并执行命令。

## Environment

- Windows 10 x64，17763 或更高版本
- Windows 11 x64

Portable 版本没有其他要求。

从源码构建需要：

- .NET SDK 10.0.302
- Python 3.12
- `uv` 0.11 或更高版本

## Config

至少在设置中完成以下配置：

1. 配置笔记路径。
2. 分别配置选区 OCR 和全屏上下文 OCR 的 URL、认证方式与 API 密钥。
3. 配置 LLM 模型和 API。
4. 如需支持 Microsoft To Do 任务，需要完成登录授权。

默认 OCR 配置使用 [PaddleOCR](https://aistudio.baidu.com/paddleocr) API。

默认 LLM 配置使用 [Deepseek](https://platform.deepseek.com) API。

默认 Microsoft To Do 支持使用 [Microsoft Entra](https://entra.microsoft.com)。

API 密钥保存在 Windows 凭据管理器中。

## Usage

1. 运行 `CaptureNoteAgent.exe`。
2. 点击“截图”，或按下设置的全局快捷键，失败时手动取消。
3. 等待程序完成双截图保存、文字识别、场景决策、笔记写入、可选日程动作。
4. 查看 Markdown 笔记和日程。

程序会在笔记目录中生成类似以下结构：

```text
笔记目录/
├── 2026-07-30.md
├── images/
│   ├── 2026-07-30_14-23-08_a1b2c3.png
│   ├── 2026-07-30_14-23-08_a1b2c3_screen.png
│   └── context/
└── texts/
    ├── 2026-07-30_14-23-08_a1b2c3.txt
    └── 2026-07-30_14-23-08_a1b2c3_screen.md
```

日程动作默认使用 Microsoft Graph。只有 LLM 返回非空日程信息时才会执行。
自定义命令模式提供 `{{message}}` 变量，使用参数数组执行。

## Develop

安装依赖并运行测试：

```powershell
dotnet restore CaptureNote.slnx
dotnet build CaptureNote.slnx
dotnet test CaptureNote.slnx

uv sync --project worker --frozen
uv run --project worker pytest
```

运行开发版 Worker：

```powershell
uv run --project worker capturenote-worker
```

构建完整 portable 版本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/package.ps1 -Configuration Release
```

生成的文件位于：

```text
artifacts/CaptureNoteAgent-portable-win-x64.zip
```

打包脚本会依次运行 Python 测试、Ruff、格式检查、Pyright、.NET 构建与测试，并验证独立 Worker 和 WinUI portable 资源。

## Acknowledgment

本项目使用 WinUI 3、Windows App SDK、.NET、Python、HTTPX、Pydantic 和 PyInstaller 等开源工具和框架构建。

本项目使用 gpt-5.6 辅助开发，尽可能 Vibecode cleanup，酌情评价。

## License

[MIT](https://choosealicense.com/licenses/mit/)
