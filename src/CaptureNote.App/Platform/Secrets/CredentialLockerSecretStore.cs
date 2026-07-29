using Windows.Security.Credentials;
using CaptureNote.Host.Settings;

namespace CaptureNote_App.Platform.Secrets;

public sealed class CredentialLockerSecretStore : ISecretStore
{
    private const string Resource = "CaptureNote";
    private readonly PasswordVault _vault = new();

    public Task SetAsync(string name, string value)
    {
        RemoveCore(name);
        if (!string.IsNullOrEmpty(value))
        {
            _vault.Add(new PasswordCredential(Resource, name, value));
        }

        return Task.CompletedTask;
    }

    public Task<string?> GetAsync(string name)
    {
        try
        {
            var credential = _vault.Retrieve(Resource, name);
            credential.RetrievePassword();
            return Task.FromResult<string?>(credential.Password);
        }
        catch (Exception)
        {
            return Task.FromResult<string?>(null);
        }
    }

    public Task RemoveAsync(string name)
    {
        RemoveCore(name);
        return Task.CompletedTask;
    }

    private void RemoveCore(string name)
    {
        try
        {
            _vault.Remove(_vault.Retrieve(Resource, name));
        }
        catch (Exception)
        {
        }
    }
}
