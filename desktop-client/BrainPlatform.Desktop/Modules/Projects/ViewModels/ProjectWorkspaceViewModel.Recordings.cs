namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed partial class ProjectWorkspaceViewModel
{
    public void RefreshRecordings() => RefreshRecordings(projectChanged: false);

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
