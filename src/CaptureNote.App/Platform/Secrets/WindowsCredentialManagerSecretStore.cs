using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using CaptureNote.Host.Settings;

namespace CaptureNote_App.Platform.Secrets;

public sealed class WindowsCredentialManagerSecretStore : ISecretStore
{
    private const uint CredentialTypeGeneric = 1;
    private const uint PersistLocalMachine = 2;
    private const int ErrorNotFound = 1168;
    private const int MaximumBlobBytes = 2560;
    private const string TargetPrefix = "CaptureNote/";

    public Task SetAsync(string name, string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            RemoveCore(name);
            return Task.CompletedTask;
        }

        var blob = Encoding.UTF8.GetBytes(value);
        if (blob.Length > MaximumBlobBytes)
        {
            throw new ArgumentException("Credential is too large for Windows Credential Manager.", nameof(value));
        }

        var blobHandle = GCHandle.Alloc(blob, GCHandleType.Pinned);
        try
        {
            var credential = new NativeCredential
            {
                Type = CredentialTypeGeneric,
                TargetName = TargetPrefix + name,
                CredentialBlobSize = (uint)blob.Length,
                CredentialBlob = blobHandle.AddrOfPinnedObject(),
                Persist = PersistLocalMachine,
                UserName = name,
            };
            if (!CredWrite(ref credential, 0))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not store credential.");
            }
        }
        finally
        {
            blobHandle.Free();
        }

        return Task.CompletedTask;
    }

    public Task<string?> GetAsync(string name)
    {
        if (!CredRead(TargetPrefix + name, CredentialTypeGeneric, 0, out var pointer))
        {
            var error = Marshal.GetLastWin32Error();
            if (error == ErrorNotFound)
            {
                return Task.FromResult<string?>(null);
            }

            throw new Win32Exception(error, "Could not read credential.");
        }

        try
        {
            var credential = Marshal.PtrToStructure<NativeCredential>(pointer);
            var blob = new byte[credential.CredentialBlobSize];
            Marshal.Copy(credential.CredentialBlob, blob, 0, blob.Length);
            return Task.FromResult<string?>(Encoding.UTF8.GetString(blob));
        }
        finally
        {
            CredFree(pointer);
        }
    }

    public Task RemoveAsync(string name)
    {
        RemoveCore(name);
        return Task.CompletedTask;
    }

    private static void RemoveCore(string name)
    {
        if (CredDelete(TargetPrefix + name, CredentialTypeGeneric, 0))
        {
            return;
        }

        var error = Marshal.GetLastWin32Error();
        if (error != ErrorNotFound)
        {
            throw new Win32Exception(error, "Could not remove credential.");
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct NativeCredential
    {
        public uint Flags;
        public uint Type;
        public string TargetName;
        public string? Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint CredentialBlobSize;
        public IntPtr CredentialBlob;
        public uint Persist;
        public uint AttributeCount;
        public IntPtr Attributes;
        public string? TargetAlias;
        public string UserName;
    }

    [DllImport("advapi32.dll", EntryPoint = "CredWriteW", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredWrite(ref NativeCredential credential, uint flags);

    [DllImport("advapi32.dll", EntryPoint = "CredReadW", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredRead(
        string target,
        uint type,
        uint flags,
        out IntPtr credential);

    [DllImport("advapi32.dll", EntryPoint = "CredDeleteW", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredDelete(string target, uint type, uint flags);

    [DllImport("advapi32.dll")]
    private static extern void CredFree(IntPtr buffer);
}
