using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Projects.Api;

namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed record ProjectTrashedRecordingRow(
    string SessionId,
    string Name,
    string SourceKind,
    string SubjectText,
    string DurationText,
    string SamplingRateText,
    string TrashedAtText,
    DateTimeOffset? TrashedAtUtc,
    string TrashDirectory,
    string OriginalFolderName,
    string? RecordingId = null)
{
    public string SourceBadgeText => SourceKind == "backend" ? "导入文件" : "本地采集";
    public string DetailSummaryText => $"{DurationText} · {SamplingRateText}";
}

internal sealed record LocalTrashMetadata(
    string SessionId,
    string OriginalFolderName,
    string DisplayName,
    DateTimeOffset TrashedAtUtc,
    string SubjectCode = "",
    string SubjectName = "",
    string DurationText = "—",
    string SamplingRateText = "—");

public sealed partial class ProjectWorkspaceViewModel
{
    private const string TrashMetaFileName = ".trash-meta.json";
    private static readonly JsonSerializerOptions TrashJsonOptions = new() { WriteIndented = true };

    public ObservableCollection<ProjectTrashedRecordingRow> TrashedRecordings { get; } = [];
    public int TrashedRecordingsCount => TrashedRecordings.Count;
    public bool HasTrashedRecordings => TrashedRecordings.Count > 0;
    public string TrashButtonLabel => TrashedRecordings.Count > 0 ? $"回收站 ({TrashedRecordings.Count})" : "回收站";

    private void NotifyTrashChanged()
    {
        RaisePropertyChanged(nameof(TrashedRecordingsCount));
        RaisePropertyChanged(nameof(HasTrashedRecordings));
        RaisePropertyChanged(nameof(TrashButtonLabel));
    }

    private static string GetProjectTrashRoot(ResearchProject project) =>
        Path.Combine(project.DirectoryPath, ".trash", "recordings");

    private void ReloadLocalTrashCount()
    {
        TrashedRecordings.Clear();
        if (SelectedProject is { } project)
        {
            foreach (var row in ReadLocalTrashRows(project))
                TrashedRecordings.Add(row);
        }
        NotifyTrashChanged();
    }

    public async Task RefreshTrashAsync(CancellationToken cancellationToken = default)
    {
        if (SelectedProject is not { } project)
        {
            TrashedRecordings.Clear();
            NotifyTrashChanged();
            return;
        }

        var rows = ReadLocalTrashRows(project).ToList();
        if (backendClient is { SupportsProjectTrash: true } client)
        {
            try
            {
                await client.EnsureProjectAsync(project.Id, project.Name, project.Description, cancellationToken);
                var sessions = await client.ListTrashedSessionsAsync(project.Id, cancellationToken);
                if (SelectedProject?.Id != project.Id) return;
                foreach (var session in sessions)
                {
                    if (SelectedProject?.Id != project.Id) return;
                    string name = string.IsNullOrWhiteSpace(session.Label) ? session.RecordingId : session.Label;
                    string durationText = "—";
                    string sfreqText = "—";
                    try
                    {
                        var rec = await client.GetRecordingAsync(session.RecordingId, cancellationToken);
                        if (string.IsNullOrWhiteSpace(session.Label)) name = rec.OriginalName;
                        if (rec.DurationSeconds.HasValue)
                            durationText = TimeSpan.FromSeconds(rec.DurationSeconds.Value).ToString(@"hh\:mm\:ss");
                        if (rec.SamplingRateHz.HasValue)
                            sfreqText = $"{rec.SamplingRateHz.Value:0.##} Hz";
                    }
                    catch (Exception) when (SelectedProject?.Id == project.Id) { }

                    DateTimeOffset? trashedAt = DateTimeOffset.TryParse(session.TrashedAt, out var parsed) ? parsed : null;
                    var subject = new RecordingSubject(session.SubjectCode ?? "", session.SubjectName).DisplayText;
                    rows.Add(new ProjectTrashedRecordingRow(
                        session.SessionId, name, "backend", subject, durationText, sfreqText,
                        trashedAt.HasValue ? trashedAt.Value.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss") : "—",
                        trashedAt, string.Empty, string.Empty, session.RecordingId));
                }
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex) { notifications.PublishError($"读取项目回收站失败：{ex.Message}"); }
        }

        if (SelectedProject?.Id != project.Id) return;
        TrashedRecordings.Clear();
        foreach (var row in rows.OrderByDescending(r => r.TrashedAtUtc ?? DateTimeOffset.MinValue))
            TrashedRecordings.Add(row);
        NotifyTrashChanged();
    }

    public async Task MoveRecordingToTrashAsync(ProjectRecordingRow recording)
    {
        if (recording.SourceKind == "backend")
        {
            var backendProject = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
            var client = backendClient ?? throw new InvalidOperationException("项目服务尚未连接后端。");
            if (client.SupportsProjectTrash)
            {
                await client.TrashSessionAsync(backendProject.Id, recording.SessionId, CancellationToken.None);
                if (SelectedProject?.Id == backendProject.Id)
                {
                    importedRefreshRevision++;
                    RemoveRecordingFromView(recording);
                    await RefreshTrashAsync();
                }
                notifications.PublishSuccess($"已将导入记录“{recording.Name}”移入项目回收站，可随时恢复或清空。");
                return;
            }
            var result = await client.DeleteImportedRecordingAsync(backendProject.Id, recording.SessionId, CancellationToken.None);
            if (SelectedProject?.Id == backendProject.Id)
            {
                importedRefreshRevision++;
                RemoveRecordingFromView(recording);
            }
            notifications.PublishSuccess(result.RecordingDeleted
                ? $"已删除导入记录“{recording.Name}”及其原始文件。"
                : $"已从项目移除导入记录“{recording.Name}”；原始文件仍有其他引用或无法安全删除，因此已保留。");
            return;
        }

        EnsureRecordingBelongsToSelectedProject(recording);
        var project = SelectedProject!;
        var trashRoot = GetProjectTrashRoot(project);
        Directory.CreateDirectory(trashRoot);
        var originalFolderName = Path.GetFileName(recording.RecordingDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        var destination = Path.Combine(trashRoot, $"{recording.SessionId}-{DateTimeOffset.UtcNow:yyyyMMddHHmmss}");
        if (Directory.Exists(destination))
            destination = $"{destination}-{Guid.NewGuid().ToString("N")[..6]}";
        var meta = new LocalTrashMetadata(
            recording.SessionId, originalFolderName, recording.Name, DateTimeOffset.UtcNow,
            recording.SubjectCode, recording.SubjectName, recording.DurationText, recording.SamplingRateText);
        await Task.Run(() =>
        {
            Directory.Move(recording.RecordingDirectory, destination);
            File.WriteAllText(Path.Combine(destination, TrashMetaFileName), JsonSerializer.Serialize(meta, TrashJsonOptions));
        });
        if (SelectedProject?.Id == project.Id)
        {
            RemoveRecordingFromView(recording);
            await RefreshAsync();
            await RefreshTrashAsync();
        }
        notifications.PublishSuccess($"已将数据记录“{recording.Name}”移入项目回收站，可随时恢复或清空。");
    }

    private void RemoveRecordingFromView(ProjectRecordingRow recording)
    {
        var row = Recordings.FirstOrDefault(item =>
            item.SourceKind == recording.SourceKind && item.SessionId == recording.SessionId);
        if (row is null) return;
        UpdateRecordingRow(row, null);
        RefreshRecordingView();
        SyncSelectedProjectRecordingCount(updateImportedCountFromRows: recording.SourceKind == "backend");
    }

    public async Task RestoreTrashedRecordingAsync(ProjectTrashedRecordingRow item)
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        if (item.SourceKind == "backend")
        {
            var client = backendClient ?? throw new InvalidOperationException("项目服务尚未连接后端。");
            await client.RestoreTrashedSessionAsync(project.Id, item.SessionId, CancellationToken.None);
            await RefreshImportedRecordingsAsync();
            await RefreshTrashAsync();
            notifications.PublishSuccess($"已从回收站恢复记录“{item.Name}”。");
            return;
        }

        EnsureDirectoryUnderTrashRoot(project, item.TrashDirectory);
        var recordingsRoot = project.RecordingsDirectory;
        Directory.CreateDirectory(recordingsRoot);
        var targetName = string.IsNullOrWhiteSpace(item.OriginalFolderName)
            ? Path.GetFileName(item.TrashDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar))
            : item.OriginalFolderName;
        var destination = Path.Combine(recordingsRoot, targetName);
        if (Directory.Exists(destination))
            destination = Path.Combine(recordingsRoot, $"{targetName}-restored-{DateTimeOffset.UtcNow:yyyyMMddHHmmss}");
        await Task.Run(() =>
        {
            Directory.Move(item.TrashDirectory, destination);
            var metaPath = Path.Combine(destination, TrashMetaFileName);
            if (File.Exists(metaPath)) File.Delete(metaPath);
        });
        await RefreshAsync();
        await RefreshTrashAsync();
        notifications.PublishSuccess($"已从回收站恢复记录“{item.Name}”。");
    }

    public async Task PermanentlyDeleteTrashedRecordingAsync(ProjectTrashedRecordingRow item)
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        if (item.SourceKind == "backend")
        {
            var client = backendClient ?? throw new InvalidOperationException("项目服务尚未连接后端。");
            var result = await client.PurgeTrashedSessionAsync(project.Id, item.SessionId, CancellationToken.None);
            await RefreshTrashAsync();
            notifications.PublishSuccess(result.RecordingDeleted
                ? $"已彻底删除“{item.Name}”及其原始文件。"
                : $"已彻底删除“{item.Name}”；原始文件仍有其他引用或无法安全删除，已保留。");
            return;
        }

        EnsureDirectoryUnderTrashRoot(project, item.TrashDirectory);
        await Task.Run(() => Directory.Delete(item.TrashDirectory, recursive: true));
        await RefreshTrashAsync();
        notifications.PublishSuccess($"已彻底删除回收站中的记录“{item.Name}”。");
    }

    public async Task EmptyTrashAsync()
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        var trashRoot = GetProjectTrashRoot(project);
        var localDeleted = 0;
        if (Directory.Exists(trashRoot))
        {
            await Task.Run(() =>
            {
                foreach (var dir in Directory.EnumerateDirectories(trashRoot))
                {
                    EnsureDirectoryUnderTrashRoot(project, dir);
                    Directory.Delete(dir, recursive: true);
                    localDeleted++;
                }
            });
        }

        var backendDeleted = 0;
        if (backendClient is { SupportsProjectTrash: true } client)
        {
            await client.EnsureProjectAsync(project.Id, project.Name, project.Description, CancellationToken.None);
            var result = await client.EmptyProjectTrashAsync(project.Id, CancellationToken.None);
            backendDeleted = result.DeletedSessions;
        }

        await RefreshTrashAsync();
        notifications.PublishSuccess($"已清空项目“{project.Name}”的回收站（共清除 {localDeleted + backendDeleted} 条记录）。");
    }

    private static IEnumerable<ProjectTrashedRecordingRow> ReadLocalTrashRows(ResearchProject project)
    {
        var trashRoot = GetProjectTrashRoot(project);
        if (!Directory.Exists(trashRoot)) yield break;
        foreach (var dir in Directory.EnumerateDirectories(trashRoot))
        {
            var folderName = Path.GetFileName(dir);
            var meta = TryReadTrashMeta(dir);
            var displayName = meta?.DisplayName ?? ReadDisplayName(dir, folderName);
            var trashedAt = meta?.TrashedAtUtc ?? new DateTimeOffset(Directory.GetLastWriteTimeUtc(dir), TimeSpan.Zero);
            var subject = meta is not null
                ? new RecordingSubject(meta.SubjectCode, meta.SubjectName).DisplayText
                : "—";
            yield return new ProjectTrashedRecordingRow(
                meta?.SessionId ?? folderName,
                displayName,
                "wpf",
                subject,
                meta?.DurationText ?? "—",
                meta?.SamplingRateText ?? "—",
                trashedAt.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss"),
                trashedAt,
                dir,
                meta?.OriginalFolderName ?? folderName);
        }
    }

    private static LocalTrashMetadata? TryReadTrashMeta(string dir)
    {
        try
        {
            var path = Path.Combine(dir, TrashMetaFileName);
            return File.Exists(path) ? JsonSerializer.Deserialize<LocalTrashMetadata>(File.ReadAllText(path)) : null;
        }
        catch (IOException) { return null; }
        catch (JsonException) { return null; }
    }

    private static void EnsureDirectoryUnderTrashRoot(ResearchProject project, string directory)
    {
        var trashRoot = Path.GetFullPath(GetProjectTrashRoot(project)).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var target = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        if (!target.StartsWith(trashRoot, StringComparison.OrdinalIgnoreCase) || !Directory.Exists(directory))
            throw new InvalidOperationException("该回收站记录不属于当前项目，或目录已不存在。");
    }
}
