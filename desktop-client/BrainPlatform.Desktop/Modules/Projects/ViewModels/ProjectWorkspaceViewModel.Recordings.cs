namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed partial class ProjectWorkspaceViewModel
{
    private readonly Dictionary<string, int> importedRecordingCounts = new(StringComparer.Ordinal);
    private int projectCountRefreshRevision;

    public void RefreshRecordings() => RefreshRecordings(projectChanged: false);

    public async Task RefreshProjectRecordingCountsAsync(CancellationToken cancellationToken = default)
    {
        var revision = ++projectCountRefreshRevision;
        ApplyCurrentProjectCounts();
        await RefreshImportedProjectCountsMapAsync(cancellationToken);
        if (revision != projectCountRefreshRevision) return;
        ApplyCurrentProjectCounts();
    }

    private async Task RefreshImportedProjectCountsMapAsync(CancellationToken cancellationToken)
    {
        if (backendClient is null) return;
        try
        {
            var backendProjects = await backendClient.ListProjectsAsync(cancellationToken);
            foreach (var item in backendProjects)
                importedRecordingCounts[item.ProjectId] = Math.Max(0, item.ImportedRecordingCount);
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception) { }
    }

    private void ApplyCurrentProjectCounts()
    {
        foreach (var project in Projects.ToArray())
        {
            var total = recordingCatalog.Read(project.RecordingsDirectory).Count
                + importedRecordingCounts.GetValueOrDefault(project.Id);
            UpdateProjectRecordingCount(project.Id, total);
        }
    }

    private void SyncSelectedProjectRecordingCount(bool updateImportedCountFromRows)
    {
        if (SelectedProject is not { } project) return;
        var localCount = Recordings.Count(row => row.SourceKind != "backend");
        if (updateImportedCountFromRows)
            importedRecordingCounts[project.Id] = Recordings.Count(row => row.SourceKind == "backend");
        var total = updateImportedCountFromRows
            ? Recordings.Count
            : localCount + importedRecordingCounts.GetValueOrDefault(project.Id);
        UpdateProjectRecordingCount(project.Id, total);
    }

    private void UpdateProjectRecordingCount(string projectId, int totalCount)
    {
        ReplaceProjectCount(Projects, projectId, totalCount);
        ReplaceProjectCount(FilteredProjects, projectId, totalCount);
        ReplaceProjectCount(PagedProjects, projectId, totalCount);
        if (selectedProject is { } current && current.Id == projectId && current.RecordingCount != totalCount)
        {
            selectedProject = current with { RecordingCount = totalCount };
            RaisePropertyChanged(nameof(SelectedProject));
        }
    }

    private static void ReplaceProjectCount(IList<ResearchProject> list, string projectId, int totalCount)
    {
        for (var i = 0; i < list.Count; i++)
        {
            if (list[i].Id == projectId && list[i].RecordingCount != totalCount)
                list[i] = list[i] with { RecordingCount = totalCount };
        }
    }

    private void RefreshRecordings(bool projectChanged)
    {
        if (projectChanged)
        {
            importedRefreshRevision++;
            Recordings.Clear();
            CompletedRecordings.Clear();
            SelectedRecording = null;
        }
        ReloadLocalTrashCount();
        if (SelectedProject is { } project)
            RefreshLocalRecordingRows(project);
        RefreshRecordingView(resetPage: projectChanged);
    }

    private void RefreshLocalRecordingRows(ResearchProject project)
    {
        var previous = Recordings.Where(row => row.SourceKind != "backend")
            .ToDictionary(row => row.RecordingDirectory, StringComparer.OrdinalIgnoreCase);
        foreach (var recording in recordingCatalog.Read(project.RecordingsDirectory))
        {
            var subject = RecordingMetadataStore.ReadSubject(recording.RecordingDirectory);
            var row = new ProjectRecordingRow(
                recording.SessionId,
                ReadDisplayName(recording.RecordingDirectory, $"采集_{recording.RecordingStartUtc.ToLocalTime():yyyyMMdd_HHmmss}"),
                recording.RecordingStartUtc.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss"),
                recording.DurationText,
                $"{recording.SamplingRateHz} Hz",
                $"{recording.SignalChannelCount} 信号通道",
                recording.Status,
                recording.RecordingDirectory,
                recording.RecordingStartUtc,
                SamplingRateHz: recording.SamplingRateHz,
                DurationSeconds: recording.EffectiveDurationSeconds ?? 0,
                SubjectCode: subject.Code, SubjectName: subject.Name, SubjectId: subject.SubjectId,
                SubjectSex: subject.Sex, AgeAtRecordingYears: subject.AgeAtRecordingYears,
                SignalChannelCount: recording.SignalChannelCount);
            previous.Remove(row.RecordingDirectory, out var oldRow);
            UpdateRecordingRow(oldRow, row);
        }
        foreach (var removed in previous.Values)
            UpdateRecordingRow(removed, null);
        SyncSelectedProjectRecordingCount(updateImportedCountFromRows: false);
    }

    private void UpdateRecordingRow(ProjectRecordingRow? row, ProjectRecordingRow? updated)
    {
        if (row == updated) return;
        if (row is null) Recordings.Add(updated!);
        else if (updated is null) Recordings.Remove(row);
        else Recordings[Recordings.IndexOf(row)] = updated;

        var completed = row is null ? -1 : CompletedRecordings.IndexOf(row);
        if (updated is { Status: "已完成" })
        {
            if (completed >= 0) CompletedRecordings[completed] = updated;
            else CompletedRecordings.Add(updated);
        }
        else if (completed >= 0) CompletedRecordings.RemoveAt(completed);

        if (row is not null && SelectedRecording == row) SelectedRecording = updated;
    }

    private void UpdateRecordingPageRows(ProjectRecordingRow[] page)
    {
        var selected = SelectedRecording;
        var visible = page.ToHashSet();
        for (var index = PagedRecordings.Count - 1; index >= 0; index--)
        {
            if (!visible.Contains(PagedRecordings[index])) PagedRecordings.RemoveAt(index);
        }
        for (var index = 0; index < page.Length; index++)
        {
            var previous = PagedRecordings.IndexOf(page[index]);
            if (previous < 0) PagedRecordings.Insert(index, page[index]);
            else if (previous != index) PagedRecordings.Move(previous, index);
        }
        if (selected is not null && visible.Contains(selected))
            SelectedRecording = selected;
    }
}
