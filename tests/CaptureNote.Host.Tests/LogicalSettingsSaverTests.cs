using CaptureNote.Host.Settings;

namespace CaptureNote.Host.Tests;

public sealed class LogicalSettingsSaverTests
{
    [Fact]
    public async Task RestoresOriginalSecretsWhenSettingsWriteFails()
    {
        var secrets = new FakeSecretStore(
            new Dictionary<string, string?>
            {
                ["ocr"] = "old-ocr",
                ["llm"] = "old-llm",
            });
        var saver = new LogicalSettingsSaver(secrets);

        await Assert.ThrowsAsync<IOException>(
            () => saver.SaveAsync(
                new Dictionary<string, string?>
                {
                    ["ocr"] = "new-ocr",
                    ["llm"] = "new-llm",
                },
                _ => throw new IOException("settings write failed")));

        Assert.Equal("old-ocr", await secrets.GetAsync("ocr"));
        Assert.Equal("old-llm", await secrets.GetAsync("llm"));
    }

    [Fact]
    public async Task DoesNotRunSettingsWriteWhenSecretStorageFails()
    {
        var secrets = new FakeSecretStore(
            new Dictionary<string, string?> { ["ocr"] = "old-ocr" },
            failOnName: "llm");
        var saver = new LogicalSettingsSaver(secrets);
        var settingsWriteCalled = false;

        await Assert.ThrowsAsync<InvalidOperationException>(
            () => saver.SaveAsync(
                new Dictionary<string, string?>
                {
                    ["ocr"] = "new-ocr",
                    ["llm"] = "new-llm",
                },
                _ =>
                {
                    settingsWriteCalled = true;
                    return Task.CompletedTask;
                }));

        Assert.False(settingsWriteCalled);
        Assert.Equal("old-ocr", await secrets.GetAsync("ocr"));
        Assert.Null(await secrets.GetAsync("llm"));
    }

    private sealed class FakeSecretStore(
        Dictionary<string, string?> values,
        string? failOnName = null) : ISecretStore
    {
        private bool _failureInjected;

        public Task SetAsync(string name, string value)
        {
            if (!_failureInjected && name == failOnName)
            {
                _failureInjected = true;
                throw new InvalidOperationException("secret storage failed");
            }

            values[name] = value;
            return Task.CompletedTask;
        }

        public Task<string?> GetAsync(string name) =>
            Task.FromResult(values.GetValueOrDefault(name));

        public Task RemoveAsync(string name)
        {
            values.Remove(name);
            return Task.CompletedTask;
        }
    }
}
