namespace CaptureNote_App.Platform.Secrets;

public interface ISecretStore
{
    Task SetAsync(string name, string value);

    Task<string?> GetAsync(string name);

    Task RemoveAsync(string name);
}

