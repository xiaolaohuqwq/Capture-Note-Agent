namespace CaptureNote.Host.Settings;

public interface ISecretStore
{
    Task SetAsync(string name, string value);

    Task<string?> GetAsync(string name);

    Task RemoveAsync(string name);
}

