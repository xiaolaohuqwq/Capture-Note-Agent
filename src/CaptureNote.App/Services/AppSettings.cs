using System.Text.Json.Serialization;

namespace CaptureNote_App.Services;

public sealed record AppSettings
{
    [JsonPropertyName("schema_version")]
    public int SchemaVersion { get; init; } = 1;

    [JsonPropertyName("notes_root")]
    public string? NotesRoot { get; init; }

    [JsonPropertyName("ui_language")]
    public string UiLanguage { get; init; } = "zh-CN";

    [JsonPropertyName("hotkey")]
    public string Hotkey { get; init; } = "Ctrl+Alt+S";

    [JsonPropertyName("ocr_mode")]
    public string OcrMode { get; init; } = "PpOcrV6";

    [JsonPropertyName("ocr_base_url")]
    public string OcrBaseUrl { get; init; } = "https://paddleocr.aistudio-app.com";

    [JsonPropertyName("pp_ocr_v6_endpoint")]
    public string PpOcrV6Endpoint { get; init; } = "/api/v2/ocr/jobs";

    [JsonPropertyName("paddle_ocr_vl16_endpoint")]
    public string PaddleOcrVl16Endpoint { get; init; } = "/api/v2/ocr/jobs";

    [JsonPropertyName("ocr_auth_scheme")]
    public string OcrAuthScheme { get; init; } = "Bearer";

    [JsonPropertyName("llm_provider")]
    public string LlmProvider { get; init; } = "DeepSeek";

    [JsonPropertyName("llm_base_url")]
    public string LlmBaseUrl { get; init; } = "https://api.deepseek.com";

    [JsonPropertyName("llm_model")]
    public string LlmModel { get; init; } = "deepseek-chat";

    [JsonPropertyName("llm_prompt")]
    public string LlmPrompt { get; init; } = DefaultPrompt;

    [JsonPropertyName("note_template")]
    public string NoteTemplate { get; init; } = DefaultTemplate;

    [JsonPropertyName("request_timeout_seconds")]
    public int RequestTimeoutSeconds { get; init; } = 60;

    [JsonPropertyName("max_ocr_characters_for_llm")]
    public int MaxOcrCharactersForLlm { get; init; } = 50_000;

    [JsonPropertyName("start_with_windows")]
    public bool StartWithWindows { get; init; }

    public const string DefaultPrompt =
        "You turn OCR text from a message screenshot into a concise Chinese note. " +
        "Preserve decisions, factual claims, disagreements, and actionable items. " +
        "Do not invent missing context or silently correct uncertain names. Return only " +
        "the note body in Markdown; do not add a title or code fence.";

    public const string DefaultTemplate = """
        ## {{captured_at}}

        {{summary}}

        - Screenshot: ![]({{screenshot_file}})
        - OCR text: [open text]({{text_file}})
        """;
}
