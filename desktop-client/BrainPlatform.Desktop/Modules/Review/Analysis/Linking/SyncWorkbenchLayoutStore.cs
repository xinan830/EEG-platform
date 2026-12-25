using System.IO;
using System.Text;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public sealed record SyncWorkbenchLoadResult(
    SyncWorkbenchLayout? Layout,
    bool FallbackToIndependentPanels,
    string? WarningMessage);

/// <summary>Safe versioned JSON persistence for sync workbench layouts.</summary>
public sealed class SyncWorkbenchLayoutStore
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
    };

    private readonly string filePath;

    public SyncWorkbenchLayoutStore(string? customFilePath = null)
    {
        filePath = customFilePath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BrainPlatform",
            "sync_workbench_layout.json");
    }

    public (bool Saved, string? Error) Save(SyncWorkbenchLayout layout)
    {
        ArgumentNullException.ThrowIfNull(layout);
        var (ok, reason) = layout.ValidateSafe();
        if (!ok) return (false, reason);

        var json = JsonSerializer.Serialize(layout, JsonOptions);
        if (SyncWorkbenchLayout.ContainsForbiddenPayload(json))
            return (false, "布局包含禁止持久化的路径、身份、ICA 决策或结果字段。");

        var dir = Path.GetDirectoryName(filePath);
        if (!string.IsNullOrWhiteSpace(dir)) Directory.CreateDirectory(dir);
        if (layout.SessionFollow.HasValue && File.Exists(filePath) && new FileInfo(filePath).Length > 0)
        {
            var existing = Load();
            if (existing.Layout is null) return (false, "原布局无法安全迁移，已保留原文件。");
            if (!existing.Layout.SessionFollow.HasValue && !File.Exists(filePath + ".legacy"))
                File.Copy(filePath, filePath + ".legacy");
        }
        var tmp = filePath + ".tmp";
        File.WriteAllText(tmp, json, new UTF8Encoding(false));
        File.Move(tmp, filePath, overwrite: true);
        return (true, null);
    }

    public SyncWorkbenchLoadResult Load()
    {
        if (!File.Exists(filePath))
            return new(null, FallbackToIndependentPanels: true, WarningMessage: "未找到已保存的同步布局，已回退到独立面板。");
        try
        {
            var json = File.ReadAllText(filePath, Encoding.UTF8);
            if (SyncWorkbenchLayout.ContainsForbiddenPayload(json))
                return new(null, true, "布局文件包含不安全的身份/路径/结果字段，已安全回退到独立面板。");
            var layout = JsonSerializer.Deserialize<SyncWorkbenchLayout>(json, JsonOptions);
            if (layout is null)
                return new(null, true, "布局文件为空，已回退到独立面板。");
            var (ok, reason) = layout.ValidateSafe();
            if (!ok)
                return new(null, true, $"{reason} 已安全回退到独立面板。");
            return new(layout, false, null);
        }
        catch (Exception ex)
        {
            return new(null, true, $"读取同步布局失败（{ex.Message}），已安全回退到独立面板。");
        }
    }
}
