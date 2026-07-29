namespace CaptureNote.Host.Settings;

public sealed class LogicalSettingsSaver(ISecretStore secrets)
{
    public async Task SaveAsync(
        IReadOnlyDictionary<string, string?> secretReplacements,
        Func<CancellationToken, Task> saveNonSecretSettings,
        CancellationToken cancellationToken = default)
    {
        var originals = new Dictionary<string, string?>(StringComparer.Ordinal);
        foreach (var name in secretReplacements.Keys)
        {
            originals[name] = await secrets.GetAsync(name).ConfigureAwait(false);
        }

        try
        {
            foreach (var replacement in secretReplacements)
            {
                cancellationToken.ThrowIfCancellationRequested();
                if (replacement.Value is not null)
                {
                    await secrets.SetAsync(replacement.Key, replacement.Value).ConfigureAwait(false);
                }
            }

            await saveNonSecretSettings(cancellationToken).ConfigureAwait(false);
        }
        catch
        {
            foreach (var original in originals)
            {
                if (original.Value is null)
                {
                    await secrets.RemoveAsync(original.Key).ConfigureAwait(false);
                }
                else
                {
                    await secrets.SetAsync(original.Key, original.Value).ConfigureAwait(false);
                }
            }

            throw;
        }
    }
}
