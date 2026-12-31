using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Channels.Stores;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed partial class ProjectWorkspaceViewModel
{
    private int importedRefreshRevision;

    public Task<IReadOnlyList<ImportChannelSuggestion>> InspectImportChannelsAsync(
        IReadOnlyList<ImportChannelHeader> channels, CancellationToken cancellationToken) =>
        (backendClient ?? throw new InvalidOperationException("项目导入服务尚未连接后端。"))
            .InspectImportChannelsAsync(channels, cancellationToken);

    public Task<JsonElement> ConvertContinuousAsync(string source, string destination, string unit, string layout, CancellationToken token) =>
        (backendClient ?? throw new InvalidOperationException("项目导入服务尚未连接后端。"))
            .ConvertContinuousAsync(source, destination, unit, layout, token);

    public async Task RefreshImportedRecordingsAsync(CancellationToken cancellationToken = default)
    {
        if (backendClient is null || SelectedProject is not { } project) return;
        var revision = ++importedRefreshRevision;
        try
        {
            var backendProject = await backendClient.EnsureProjectAsync(project.Id, project.Name, project.Description, cancellationToken);
            var sessions = await backendClient.ListSessionsAsync(backendProject.ProjectId, cancellationToken);
            if (revision != importedRefreshRevision) return;
            await RefreshLocalSubjectsAsync(project.Id, cancellationToken);
            var previous = Recordings.Where(row => row.SourceKind == "backend").ToDictionary(row => row.SessionId);
            var rows = new List<(ProjectRecordingRow? Previous, ProjectRecordingRow Current)>();
            foreach (var session in sessions)
            {
                if (revision != importedRefreshRevision) return;
                if (previous.Remove(session.SessionId, out var existing))
                {
                    rows.Add((existing, existing with
                    {
                        Name = string.IsNullOrWhiteSpace(session.Label) ? existing.Name : session.Label,
                        SubjectCode = session.SubjectCode ?? "", SubjectName = session.SubjectName,
                        SubjectId = session.SubjectId, SubjectSex = session.SubjectSex,
                        AgeAtRecordingYears = session.AgeAtRecordingYears,
                    }));
                    continue;
                }
                var recording = await backendClient.GetRecordingAsync(session.RecordingId, cancellationToken);
                if (recording.Extension is not (".edf" or ".bdf")) continue;
                var created = DateTimeOffset.TryParse(recording.CreatedAt, out var parsed) ? parsed : DateTimeOffset.MinValue;
                var row = new ProjectRecordingRow(session.SessionId,
                    string.IsNullOrWhiteSpace(session.Label) ? recording.OriginalName : session.Label,
                    created == DateTimeOffset.MinValue ? "未知" : created.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss"),
                    TimeSpan.FromSeconds(recording.DurationSeconds ?? 0).ToString(@"hh\:mm\:ss"),
                    $"{recording.SamplingRateHz:0.##} Hz", $"{recording.Channels.Count} 信号通道", "已完成", string.Empty,
                    created == DateTimeOffset.MinValue ? null : created, recording.Id, "backend", recording.SourceSha256,
                    recording.Channels, (int)Math.Round(recording.SamplingRateHz ?? 0), recording.DurationSeconds ?? 0,
                    session.SubjectCode ?? "", session.SubjectName, session.SubjectId, session.SubjectSex, session.AgeAtRecordingYears,
                    recording.Channels.Count);
                rows.Add((null, row));
            }
            cancellationToken.ThrowIfCancellationRequested();
            if (revision != importedRefreshRevision) return;
            foreach (var removed in previous.Values)
                UpdateRecordingRow(removed, null);
            foreach (var (oldRow, newRow) in rows)
                UpdateRecordingRow(oldRow, newRow);
            RefreshRecordingView();
            SyncSelectedProjectRecordingCount(updateImportedCountFromRows: true);
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception exception)
        {
            if (revision == importedRefreshRevision)
                notifications.PublishError($"同步项目导入记录失败：{exception.Message}");
        }
    }

    public async Task<BackendImportedRecording> ImportRecordingAsync(string filePath, string? subjectId,
        string? newSubjectLocalCode, IProgress<long>? progress, CancellationToken cancellationToken, string? newSubjectName = null,
        string? newSubjectSex = null, int? ageAtRecordingYears = null, string? physicalRangeOverridesJson = null, string? importSettings = null)
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        var client = backendClient ?? throw new InvalidOperationException("项目导入服务尚未连接后端。");
        var backendProject = await client.EnsureProjectAsync(project.Id, project.Name, project.Description, cancellationToken);
        var snapshot = importSettings;
        var imported = await client.ImportRecordingAsync(backendProject.ProjectId, filePath, subjectId,
            newSubjectLocalCode, snapshot, progress, cancellationToken, newSubjectName, newSubjectSex, ageAtRecordingYears,
            physicalRangeOverridesJson);
        await RefreshImportedRecordingsAsync(cancellationToken);
        SelectedRecording = Recordings.FirstOrDefault(row => row.RecordingId == imported.RecordingId);
        return imported;
    }

    private async Task RenameImportedRecordingAsync(ProjectRecordingRow recording, string displayName)
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        if (!Recordings.Contains(recording)) throw new InvalidOperationException("这条记录不属于当前项目。");
        var client = backendClient ?? throw new InvalidOperationException("项目服务尚未连接后端。");
        var session = await client.RenameSessionAsync(project.Id, recording.SessionId, displayName, CancellationToken.None);
        if (SelectedProject?.Id != project.Id) return;
        importedRefreshRevision++;
        var current = Recordings.FirstOrDefault(row => row.SourceKind == "backend" && row.SessionId == session.SessionId);
        if (current is not null) UpdateRecordingRow(current, current with { Name = session.Label });
        RefreshRecordingView(resetPage: false);
    }

    public async Task<IReadOnlyList<BackendResearchSubject>> ListSubjectsAsync(CancellationToken cancellationToken)
    {
        var project = SelectedProject ?? throw new InvalidOperationException("请先选择项目。");
        var client = backendClient ?? throw new InvalidOperationException("项目服务尚未连接后端。");
        await client.EnsureProjectAsync(project.Id, project.Name, project.Description, cancellationToken);
        RequireSubjectProject(project.Id);
        return await RefreshLocalSubjectsAsync(project.Id, cancellationToken);
    }
}
