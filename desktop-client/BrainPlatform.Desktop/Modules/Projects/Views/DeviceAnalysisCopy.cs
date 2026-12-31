using System.IO;
using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Review.Export;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

/// <summary>Keep the hardware session immutable. Bind edits to its verified, raw BDF+ export.</summary>
internal static class DeviceAnalysisCopy
{
    public static async Task<ProjectRecordingRow?> CreateAsync(Window owner, DesktopWorkspaceViewModel workspace,
        ProjectRecordingRow source)
    {
        if (source.SourceKind != "wpf" || !source.CanReview ||
            workspace.Algorithms is not IRecordingSignalExportClient client)
            throw new InvalidOperationException("当前设备录音无法生成分析副本。");
        if (MessageBox.Show(owner, "将原始电压信号和事件转为独立 BDF+ 分析副本。原录音保持不变。\n" +
            "副本使用 24 位量化，不继承设备坐标、导联和参考声明，请重新核对通道。继续吗？",
            "通道与参考", MessageBoxButton.OKCancel, MessageBoxImage.Information) != MessageBoxResult.OK) return null;
        var project = workspace.Projects.SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        var directory = Directory.CreateTempSubdirectory("eeg-analysis-");
        try
        {
            var path = Path.Combine(directory.FullName, "recording.bdf");
            await RecordingReviewSignalExporter.ExportAsync(path, "bdf",
                (stream, token) => client.DownloadRawSignalExportAsync(source.RecordingDirectory, "bdf", stream, token),
                CancellationToken.None);
            if (!owner.IsLoaded) return null;
            using var metadata = JsonDocument.Parse(await File.ReadAllTextAsync(path + ".labels.json"));
            var root = metadata.RootElement;
            var channels = root.GetProperty("channels").EnumerateArray().ToArray();
            var headers = channels.Select(c => new ImportChannelHeader(c.GetProperty("export_label").GetString()!, "uV")).ToArray();
            var suggestions = await workspace.Projects.InspectImportChannelsAsync(headers, CancellationToken.None);
            if (!headers.Select(x => x.Label).SequenceEqual(suggestions.Select(x => x.Label)))
                throw new InvalidDataException("设备通道顺序不一致。");
            var rows = channels.Select((c, index) => CreateRow(c, suggestions[index], index)).ToArray();
            if (!owner.IsLoaded) return null;
            var dialog = new ImportChannelsDialog(rows) { Owner = owner };
            if (dialog.ShowDialog() != true) return null;
            if (workspace.Projects.SelectedProject?.Id != project.Id)
                throw new InvalidOperationException("项目已切换，已取消创建副本。");
            var config = JsonSerializer.Serialize(new
            {
                DeclareSharedReference = dialog.DeclareSharedReference,
                ConversionProvenance = new
                {
                    converter_version = root.GetProperty("schema_version"), source_format = "wpf_raw",
                    source_sha256 = root.GetProperty("source_sha256"), output_sha256 = root.GetProperty("exported_signal_sha256"),
                    session_id = root.GetProperty("session_id"), sample_count = root.GetProperty("sample_count"),
                    sampling_rate_hz = root.GetProperty("sampling_rate_hz"),
                    source_columns = channels.Select(c => new { label = c.GetProperty("source_label"), raw = c.GetProperty("export_label"),
                        stream = c.GetProperty("stream_index"), native = c.GetProperty("native_channel_index"),
                        kind = c.GetProperty("kind"), identity = c.GetProperty("physiological_identity") })
                },
                ImportSignalRows = rows.Select(r => new { RawLabel = r.Channel, r.ScientificLabel,
                    DisplayName = r.ScientificLabel, Role = r.ImportRole, r.ShowInReview, r.Site, r.SecondaryUses })
            });
            var session = Guid.Parse(source.SessionId);
            if (Guid.Parse(root.GetProperty("session_id").GetString()!) != session)
                throw new InvalidDataException("导出会话与所选设备录音不一致。");
            var copy = Path.Combine(directory.FullName, $"分析副本-{session:N}.bdf");
            File.Move(path, copy);
            var imported = await workspace.Projects.ImportRecordingAsync(copy, source.SubjectId, null, null,
                CancellationToken.None, ageAtRecordingYears: source.AgeAtRecordingYears, importSettings: config);
            return workspace.Projects.Recordings.FirstOrDefault(r => r.RecordingId == imported.RecordingId);
        }
        finally { directory.Delete(recursive: true); }
    }

    private static RecordingImportChannelRow CreateRow(JsonElement channel, ImportChannelSuggestion suggestion, int index)
    {
        var identity = channel.GetProperty("physiological_identity");
        var role = identity.GetProperty("primary_type").GetString()!;
        var label = channel.GetProperty("source_label").GetString();
        var bipolar = channel.GetProperty("kind").ToString().ToLowerInvariant() is "2" or "bipolar";
        if (role == "eeg" && (string.IsNullOrWhiteSpace(label) || bipolar != suggestion.IsBipolar))
            role = "unconfirmed";
        if (bipolar) suggestion = suggestion with { IsBipolar = true, SharedReferenceMontageLabel = null };
        if (suggestion.Role is "auxiliary" or "stim") role = suggestion.Role;
        return new RecordingImportChannelRow(new SavedChannel(suggestion, "uV", role,
            suggestion.MappingLabel ?? label, role == "eeg",
            role is "emg" or "dedicated_eog" ? identity.GetProperty("site").GetString() : null,
            role == "eeg" && identity.GetProperty("secondary_uses").EnumerateArray()
                .Any(use => use.GetString() == PhysiologicalSecondaryUses.EogProxy)), index);
    }
}
