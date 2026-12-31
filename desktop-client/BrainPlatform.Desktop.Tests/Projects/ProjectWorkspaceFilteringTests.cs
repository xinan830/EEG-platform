using System.Text.Json;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class ProjectWorkspaceFilteringTests
{
    [Fact]
    public async Task DefaultsToShowingOnlyProjectsInProgress()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-project-default-filter-tests", Guid.NewGuid().ToString("N"));
        var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));

        try
        {
            await store.SaveAsync(CreateProject("active", "进行中项目", Path.Combine(root, "active"),
                new DateTimeOffset(2026, 9, 10, 9, 0, 0, TimeSpan.Zero), "进行中"), CancellationToken.None);
            await store.SaveAsync(CreateProject("finished", "已完成项目", Path.Combine(root, "finished"),
                new DateTimeOffset(2026, 9, 15, 9, 0, 0, TimeSpan.Zero), "已完成"), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);

            await workspace.RefreshAsync();

            Assert.Equal(ResearchProjectStatuses.InProgress, workspace.ProjectStatusFilter);
            Assert.Equal("进行中项目", Assert.Single(workspace.FilteredProjects).Name);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task FiltersProjectsBySearchStatusAndInclusiveCreatedDateRange()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-project-filter-tests", Guid.NewGuid().ToString("N"));
        var indexPath = Path.Combine(root, "projects.json");
        var store = new ResearchProjectStore(indexPath);
        var activeDirectory = Path.Combine(root, "active");
        var finishedDirectory = Path.Combine(root, "finished");
        Directory.CreateDirectory(activeDirectory);
        Directory.CreateDirectory(finishedDirectory);

        try
        {
            await store.SaveAsync(CreateProject("active", "睡眠研究", activeDirectory,
                new DateTimeOffset(2026, 9, 10, 9, 0, 0, TimeSpan.Zero), "进行中"), CancellationToken.None);
            await store.SaveAsync(CreateProject("finished", "癫痫研究", finishedDirectory,
                new DateTimeOffset(2026, 9, 15, 9, 0, 0, TimeSpan.Zero), "已完成"), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);

            await workspace.RefreshAsync();
            workspace.SearchText = "研究";
            workspace.ProjectStatusFilter = "已完成";
            workspace.CreatedFrom = new DateTime(2026, 9, 15);
            workspace.CreatedTo = new DateTime(2026, 9, 15);

            var result = Assert.Single(workspace.FilteredProjects);
            Assert.Equal("癫痫研究", result.Name);
            Assert.Equal("已完成", result.Status);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task CreatedTimePresetFiltersWithoutRequiringDateTextInput()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-project-time-preset-tests", Guid.NewGuid().ToString("N"));
        var indexPath = Path.Combine(root, "projects.json");
        var store = new ResearchProjectStore(indexPath);
        var today = new DateTimeOffset(DateTime.Today, TimeZoneInfo.Local.GetUtcOffset(DateTime.Today));

        try
        {
            await store.SaveAsync(CreateProject("today", "今日项目", Path.Combine(root, "today"), today, "进行中"), CancellationToken.None);
            await store.SaveAsync(CreateProject("older", "历史项目", Path.Combine(root, "older"), today.AddDays(-8), "进行中"), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);

            await workspace.RefreshAsync();
            workspace.CreatedTimeFilter = "近7天";

            var result = Assert.Single(workspace.FilteredProjects);
            Assert.Equal("今日项目", result.Name);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task RefreshProjectsCountsRecordingsInsteadOfProjectTags()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-project-count-tests", Guid.NewGuid().ToString("N"));
        var indexPath = Path.Combine(root, "projects.json");
        var directory = Path.Combine(root, "project");
        WriteRecordingManifest(Path.Combine(directory, "recordings", "one"));
        WriteRecordingManifest(Path.Combine(directory, "recordings", "two"));
        var store = new ResearchProjectStore(indexPath);

        try
        {
            await store.SaveAsync(CreateProject("project", "项目", directory,
                new DateTimeOffset(2026, 9, 10, 9, 0, 0, TimeSpan.Zero), "进行中", ["标签1", "标签2", "标签3"]), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);

            await workspace.RefreshAsync();

            var project = Assert.Single(workspace.Projects);
            Assert.Equal(2, project.RecordingCount);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task RecordingPagerShowsOnlyTheSelectedPageWithoutDroppingTheFullProjectRecordCount()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-recording-page-tests", Guid.NewGuid().ToString("N"));
        var indexPath = Path.Combine(root, "projects.json");
        var directory = Path.Combine(root, "project");
        foreach (var index in Enumerable.Range(1, 11))
        {
            WriteRecordingManifest(Path.Combine(directory, "recordings", index.ToString()));
        }
        var store = new ResearchProjectStore(indexPath);

        try
        {
            await store.SaveAsync(CreateProject("project", "项目", directory,
                new DateTimeOffset(2026, 9, 10, 9, 0, 0, TimeSpan.Zero), "进行中"), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);

            await workspace.RefreshAsync();
            workspace.NextRecordingPage();

            Assert.Equal(11, workspace.Recordings.Count);
            Assert.Equal(2, workspace.RecordingTotalPages);
            Assert.Equal(2, workspace.RecordingCurrentPage);
            Assert.Single(workspace.PagedRecordings);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task SearchesRecordingsByNameSubjectRateAndSource()
    {
        var (root, workspace) = await CreateWorkspaceWithSampleProjectAsync();
        try
        {
            SeedSampleRecordings(workspace);

            workspace.RecordingSearchText = "da00102";
            Assert.Equal("DA00102W.mat", Assert.Single(workspace.FilteredRecordings).Name);

            workspace.RecordingSearchText = "张三";
            Assert.Equal("sleep_01.edf", Assert.Single(workspace.FilteredRecordings).Name);

            workspace.RecordingSearchText = "1000 hz";
            Assert.Equal("high_rate.bdf", Assert.Single(workspace.FilteredRecordings).Name);

            workspace.RecordingSearchText = "导入";
            Assert.Equal(2, workspace.FilteredRecordings.Count);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task FiltersRecordingsBySourceStatusSubjectAndTime()
    {
        var (root, workspace) = await CreateWorkspaceWithSampleProjectAsync();
        try
        {
            SeedSampleRecordings(workspace);

            workspace.RecordingSourceFilter = "采集";
            Assert.Equal(2, workspace.FilteredRecordings.Count);

            workspace.RecordingStatusFilter = "已中止";
            Assert.Equal("high_rate.bdf", Assert.Single(workspace.FilteredRecordings).Name);

            workspace.RecordingStatusFilter = "全部状态";
            workspace.RecordingSourceFilter = "全部来源";
            workspace.RecordingSubjectFilter = "已关联";
            Assert.Equal("sleep_01.edf", Assert.Single(workspace.FilteredRecordings).Name);

            workspace.RecordingSubjectFilter = "未关联";
            Assert.Equal(3, workspace.FilteredRecordings.Count);

            workspace.RecordingSubjectFilter = "全部受试者";
            workspace.RecordingTimeFilter = "今天";
            Assert.Equal("today_rec.edf", Assert.Single(workspace.FilteredRecordings).Name);
            Assert.True(workspace.HasActiveRecordingFilters);
            Assert.Equal("显示 1 / 共 4 条数据记录", workspace.RecordingSummaryText);

            workspace.RecordingSearchText = "no-such-recording";
            Assert.Empty(workspace.FilteredRecordings);
            Assert.True(workspace.HasNoMatchingRecordings);

            workspace.ResetRecordingFilters();
            Assert.False(workspace.HasActiveRecordingFilters);
            Assert.Equal(4, workspace.FilteredRecordings.Count);
            Assert.Equal("共 4 条数据记录", workspace.RecordingSummaryText);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task SortsRecordingsByNumericFieldsAndTogglesColumnDirection()
    {
        var (root, workspace) = await CreateWorkspaceWithSampleProjectAsync();
        try
        {
            SeedSampleRecordings(workspace);

            workspace.ToggleRecordingSort("sampling_rate");
            Assert.Equal("采样率", workspace.RecordingSortField);
            Assert.True(workspace.RecordingSortDescending);
            Assert.Equal(["high_rate.bdf", "sleep_01.edf", "DA00102W.mat", "today_rec.edf"],
                workspace.FilteredRecordings.Select(r => r.Name).ToArray());

            workspace.ToggleRecordingSort("sampling_rate");
            Assert.False(workspace.RecordingSortDescending);
            Assert.Equal(["today_rec.edf", "DA00102W.mat", "sleep_01.edf", "high_rate.bdf"],
                workspace.FilteredRecordings.Select(r => r.Name).ToArray());

            workspace.RecordingSortField = "时长";
            Assert.Equal("duration", workspace.RecordingSortColumn);
            Assert.True(workspace.RecordingSortDescending);
            Assert.Equal("sleep_01.edf", workspace.FilteredRecordings[0].Name);

            workspace.ToggleRecordingSort("channel_count");
            Assert.Equal("high_rate.bdf", workspace.FilteredRecordings[0].Name);
            Assert.Equal("today_rec.edf", workspace.FilteredRecordings[^1].Name);

            workspace.ToggleRecordingSort("name");
            Assert.False(workspace.RecordingSortDescending);
            Assert.Equal(["DA00102W.mat", "high_rate.bdf", "sleep_01.edf", "today_rec.edf"],
                workspace.FilteredRecordings.Select(r => r.Name).ToArray());
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task PaginationUsesFilteredRecordingsAndResetsQueryOnProjectSwitch()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-recording-query-switch-tests", Guid.NewGuid().ToString("N"));
        var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
        var dirA = Path.Combine(root, "project-a");
        var dirB = Path.Combine(root, "project-b");
        foreach (var index in Enumerable.Range(1, 12))
            WriteRecordingManifest(Path.Combine(dirA, "recordings", index.ToString()));
        WriteRecordingManifest(Path.Combine(dirB, "recordings", "1"));

        try
        {
            await store.SaveAsync(CreateProject("a", "项目A", dirA,
                new DateTimeOffset(2026, 9, 10, 9, 0, 0, TimeSpan.Zero), "进行中"), CancellationToken.None);
            await store.SaveAsync(CreateProject("b", "项目B", dirB,
                new DateTimeOffset(2026, 9, 15, 9, 0, 0, TimeSpan.Zero), "进行中"), CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);
            await workspace.RefreshAsync();

            workspace.SelectedProject = workspace.Projects.Single(p => p.Id == "a");
            Assert.Equal(2, workspace.RecordingTotalPages);

            workspace.RecordingSearchText = "采集_";
            Assert.Equal(12, workspace.FilteredRecordings.Count);
            workspace.RecordingSearchText = "999999";
            Assert.Equal(1, workspace.RecordingTotalPages);
            Assert.Empty(workspace.PagedRecordings);

            workspace.SelectedProject = workspace.Projects.Single(p => p.Id == "b");
            Assert.Equal(string.Empty, workspace.RecordingSearchText);
            Assert.False(workspace.HasActiveRecordingFilters);
            Assert.Single(workspace.FilteredRecordings);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    private static async Task<(string Root, ProjectWorkspaceViewModel Workspace)> CreateWorkspaceWithSampleProjectAsync()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-recording-query-tests", Guid.NewGuid().ToString("N"));
        var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
        await store.SaveAsync(CreateProject("p1", "项目1", Path.Combine(root, "p1"),
            DateTimeOffset.UtcNow, "进行中"), CancellationToken.None);
        var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);
        await workspace.RefreshAsync();
        return (root, workspace);
    }

    private static void SeedSampleRecordings(ProjectWorkspaceViewModel workspace)
    {
        var now = DateTimeOffset.Now;
        workspace.Recordings.Clear();
        workspace.Recordings.Add(new ProjectRecordingRow(
            "s1", "DA00102W.mat", now.AddDays(-2).ToString("yyyy-MM-dd HH:mm:ss"), "00:18:22.000",
            "500 Hz", "29 信号通道", "已完成", "", now.AddDays(-2), "r1", "wpf",
            SamplingRateHz: 500, DurationSeconds: 1102, SignalChannelCount: 29));
        workspace.Recordings.Add(new ProjectRecordingRow(
            "s2", "sleep_01.edf", now.AddDays(-10).ToString("yyyy-MM-dd HH:mm:ss"), "01:05:00",
            "512 Hz", "19 信号通道", "已完成", "", now.AddDays(-10), "r2", "backend",
            SamplingRateHz: 512, DurationSeconds: 3900, SubjectCode: "S001", SubjectName: "张三", SubjectId: "sub1",
            SignalChannelCount: 19));
        workspace.Recordings.Add(new ProjectRecordingRow(
            "s3", "high_rate.bdf", now.AddDays(-40).ToString("yyyy-MM-dd HH:mm:ss"), "00:05:00",
            "1000 Hz", "35 信号通道", "已中止", "", now.AddDays(-40), "r3", "wpf",
            SamplingRateHz: 1000, DurationSeconds: 300, SignalChannelCount: 35));
        workspace.Recordings.Add(new ProjectRecordingRow(
            "s4", "today_rec.edf", now.ToString("yyyy-MM-dd HH:mm:ss"), "00:10:00",
            "200 Hz", "9 信号通道", "已完成", "", now, "r4", "backend",
            SamplingRateHz: 200, DurationSeconds: 600, SignalChannelCount: 9));
        workspace.RecordingSearchText = " ";
        workspace.RecordingSearchText = string.Empty;
    }

    private static ResearchProject CreateProject(
        string id,
        string name,
        string directory,
        DateTimeOffset createdAt,
        string status,
        IReadOnlyList<string>? tags = null) =>
        new(id, $"P{id}", name, "说明", "目的", tags ?? [], "tester", directory, createdAt, createdAt, status);

    private static void WriteRecordingManifest(string directory)
    {
        Directory.CreateDirectory(directory);
        File.WriteAllText(Path.Combine(directory, "manifest.json"), JsonSerializer.Serialize(new
        {
            SessionId = Guid.NewGuid(),
            RecordingStartUtc = DateTimeOffset.UtcNow,
            DeviceName = "设备",
            SamplingRateHz = 500,
            Channels = Array.Empty<object>(),
        }));
    }
}
