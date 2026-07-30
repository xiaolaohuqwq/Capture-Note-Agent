# Capture Note Agent

Capture Note Agent 是一个 Windows 截图笔记 Agent，能截图并将其经过 OCR 和 LLM 处理，按设定的格式追加到按日期分类的 Markdown 笔记中。

程序界面使用 WinUI 3 ，调用 Windows 系统截图，支持配置自定义 OCR API 和 LLM API，保留截图和 OCR 文本，自定义 system prompt 和 Markdown 笔记模板。
适合整理聊天记录、文档片段、报错信息等需要快速整理归档的笔记型内容。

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
2. 配置 OCR 模型和 API。
3. 配置 LLM 模型和 API。

默认 OCR 配置使用 [PaddleOCR](https://aistudio.baidu.com/paddleocr) API。

默认 LLM 配置使用 [Deepseek](https://platform.deepseek.com) API。

API 密钥保存在 Windows 凭据管理器中。

## Usage

1. 运行 `CaptureNoteAgent.exe`。
2. 点击“截图”，或按下设置的全局快捷键，失败时手动取消。
3. 等待程序完成截图保存、文字识别、内容摘要、笔记写入。
4. 在目标笔记中查看 Markdown 笔记。

程序会在笔记目录中生成类似以下结构：

```text
笔记目录/
├── 2026-07-30.md
├── images/
│   └── 2026-07-30_14-23-08_a1b2c3.png
└── texts/
    └── 2026-07-30_14-23-08_a1b2c3.txt
```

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