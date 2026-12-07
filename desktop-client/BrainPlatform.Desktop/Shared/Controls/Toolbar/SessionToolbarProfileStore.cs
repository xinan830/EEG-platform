using System.IO;
using System.Text.Json;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public sealed record SessionToolbarProfile(List<string> PinnedIds, bool IsToolbarVisible = true);

public sealed class SessionToolbarProfileStore
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };
    private readonly string filePath;

    public SessionToolbarProfileStore(string? customFilePath = null)
    {
        filePath = string.IsNullOrWhiteSpace(customFilePath)
            ? Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "BrainPlatform",
                "toolbar-layout-v1.json")
            : customFilePath;
    }

    public SessionToolbarProfile? Load(string scope)
    {
        var map = LoadAll();
        return map.TryGetValue(scope, out var profile) ? profile : null;
    }

    public void Save(string scope, SessionToolbarProfile profile)
    {
        try
        {
            var map = LoadAll();
            map[scope] = profile;
            var dir = Path.GetDirectoryName(filePath);
            if (!string.IsNullOrWhiteSpace(dir)) Directory.CreateDirectory(dir);
            var tmp = $"{filePath}.{Guid.NewGuid():N}.tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(map, JsonOptions));
            File.Move(tmp, filePath, overwrite: true);
        }
        catch (Exception ex)
        {
            DesktopLog.Warning($"session_toolbar_profile_save_failed scope={scope} error={ex.Message}");
        }
    }

    private Dictionary<string, SessionToolbarProfile> LoadAll()
    {
        try
        {
            if (!File.Exists(filePath)) return new Dictionary<string, SessionToolbarProfile>(StringComparer.OrdinalIgnoreCase);
            var json = File.ReadAllText(filePath);
            return JsonSerializer.Deserialize<Dictionary<string, SessionToolbarProfile>>(json, JsonOptions)
                ?? new Dictionary<string, SessionToolbarProfile>(StringComparer.OrdinalIgnoreCase);
        }
        catch (Exception ex)
        {
            DesktopLog.Warning($"session_toolbar_profile_load_failed error={ex.Message}");
            return new Dictionary<string, SessionToolbarProfile>(StringComparer.OrdinalIgnoreCase);
        }
    }
}
