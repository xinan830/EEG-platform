using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.Domain;
using BrainPlatform.Desktop.Modules.Projects.Stores;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using BrainPlatform.Desktop.Shared.Notifications;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class ProjectRecordingCountTests
{
    [Fact]
    public async Task RefreshAsync_sums_local_and_backend_imported_counts_for_all_projects()
    {
        var root = Directory.CreateTempSubdirectory("project-count-all-").FullName;
        try
        {
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            var p1Dir = Path.Combine(root, "p1");
            var p2Dir = Path.Combine(root, "p2");
            var p1 = NewProject("p-1", "P20261229001", "Project One", p1Dir, DateTimeOffset.UtcNow);
            var p2 = NewProject("p-2", "P20261229002", "Project Two", p2Dir, DateTimeOffset.UtcNow.AddMinutes(-1));
            await store.SaveAsync(p1, CancellationToken.None);
            await store.SaveAsync(p2, CancellationToken.None);

            var client = new CountingProjectClient
            {
                Projects =
                [
                    new("p-1", "Project One", "", "2026-12-29T00:00:00Z", "2026-12-29T00:00:00Z", ImportedRecordingCount: 2),
                    new("p-2", "Project Two", "", "2026-12-28T00:00:00Z", "2026-12-28T00:00:00Z", ImportedRecordingCount: 5),
                ],
            };
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store, backendClient: client);

            await workspace.RefreshAsync();

            Assert.Equal(2, workspace.Projects.Single(p => p.Id == "p-1").RecordingCount);
            Assert.Equal(5, workspace.Projects.Single(p => p.Id == "p-2").RecordingCount);
            Assert.Equal(2, workspace.FilteredProjects.Single(p => p.Id == "p-1").RecordingCount);
            Assert.Equal(5, workspace.PagedProjects.Single(p => p.Id == "p-2").RecordingCount);
            Assert.Equal(2, workspace.SelectedProject!.RecordingCount);
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task Import_trash_and_restore_keep_project_recording_count_in_sync()
    {
        var root = Directory.CreateTempSubdirectory("project-count-sync-").FullName;
        try
        {
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            var p1 = NewProject("p-1", "P20261229001", "Project One", Path.Combine(root, "p1"), DateTimeOffset.UtcNow);
            await store.SaveAsync(p1, CancellationToken.None);

            var client = new CountingProjectClient();
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store, backendClient: client);
            await workspace.RefreshAsync();
            Assert.Equal(0, workspace.Projects.Single().RecordingCount);

            await workspace.ImportRecordingAsync("demo.edf", null, null, null, CancellationToken.None);
            Assert.Equal(1, workspace.Projects.Single().RecordingCount);
            Assert.Equal(1, workspace.FilteredProjects.Single().RecordingCount);
            Assert.Equal(1, workspace.PagedProjects.Single().RecordingCount);

            var imported = Assert.Single(workspace.Recordings);
            await workspace.MoveRecordingToTrashAsync(imported);
            Assert.Equal(0, workspace.Projects.Single().RecordingCount);
            Assert.Equal(0, workspace.PagedProjects.Single().RecordingCount);

            var trashed = Assert.Single(workspace.TrashedRecordings);
            await workspace.RestoreTrashedRecordingAsync(trashed);
            Assert.Equal(1, workspace.Projects.Single().RecordingCount);
            Assert.Equal(1, workspace.PagedProjects.Single().RecordingCount);
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task RefreshAsync_succeeds_with_local_counts_when_backend_list_fails()
    {
        var root = Directory.CreateTempSubdirectory("project-count-offline-").FullName;
        try
        {
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            await store.SaveAsync(NewProject("p-1", "P20261229001", "Offline", Path.Combine(root, "p1"), DateTimeOffset.UtcNow), CancellationToken.None);
            var client = new CountingProjectClient { ThrowOnListProjects = true };
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store, backendClient: client);

            await workspace.RefreshAsync();

            Assert.Equal(0, workspace.Projects.Single().RecordingCount);
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    private static ResearchProject NewProject(string id, string number, string name, string dir, DateTimeOffset createdAt) =>
        new(id, number, name, "", "", [], "tester", dir, createdAt, createdAt, ResearchProjectStatuses.InProgress, "");

    private sealed class CountingProjectClient : IResearchProjectClient
    {
        private readonly List<BackendResearchSession> active = [];
        private readonly List<BackendResearchSession> trashed = [];

        public List<BackendResearchProject> Projects { get; init; } = [];
        public bool ThrowOnListProjects { get; init; }
        public bool SupportsProjectTrash => true;

        public Task<IReadOnlyList<BackendResearchProject>> ListProjectsAsync(CancellationToken cancellationToken) =>
            ThrowOnListProjects
                ? throw new HttpRequestException("offline")
                : Task.FromResult<IReadOnlyList<BackendResearchProject>>(Projects.ToArray());

        public Task<BackendResearchProject> EnsureProjectAsync(string projectId, string name, string description, CancellationToken cancellationToken) =>
            Task.FromResult(new BackendResearchProject(projectId, name, description, "", "", active.Count));

        public Task<IReadOnlyList<BackendResearchSession>> ListSessionsAsync(string projectId, CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<BackendResearchSession>>(active.ToArray());

        public Task<IReadOnlyList<BackendResearchSession>> ListTrashedSessionsAsync(string projectId, CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<BackendResearchSession>>(trashed.ToArray());

        public Task<BackendResearchSession> TrashSessionAsync(string projectId, string sessionId, CancellationToken cancellationToken)
        {
            var session = active.Single(s => s.SessionId == sessionId);
            active.Remove(session);
            var moved = session with { TrashedAt = "2026-12-31T00:00:00Z" };
            trashed.Add(moved);
            return Task.FromResult(moved);
        }

        public Task<BackendResearchSession> RestoreTrashedSessionAsync(string projectId, string sessionId, CancellationToken cancellationToken)
        {
            var session = trashed.Single(s => s.SessionId == sessionId);
            trashed.Remove(session);
            var restored = session with { TrashedAt = null };
            active.Add(restored);
            return Task.FromResult(restored);
        }

        public Task<BackendImportedRecording> ImportRecordingAsync(string projectId, string filePath, string? subjectId,
            string? newSubjectLocalCode, string? channelConfigurationSnapshotJson, IProgress<long>? progress,
            CancellationToken cancellationToken, string? newSubjectName = null, string? newSubjectSex = null,
            int? ageAtRecordingYears = null, string? physicalRangeOverridesJson = null)
        {
            active.Add(new("s-1", projectId, null, "r-1", null, "demo.edf", "2026-12-31T00:00:00Z"));
            return Task.FromResult(new BackendImportedRecording(projectId, "s-1", null, "r-1", "demo.edf", ".edf",
                "2026-12-31T00:00:00Z", 500, 10, ["F3"], ["eeg"], ["V"], "sha", 128));
        }

        public Task<BackendRecording> GetRecordingAsync(string recordingId, CancellationToken cancellationToken) =>
            Task.FromResult(new BackendRecording(recordingId, "demo.edf", ".edf", "2026-12-31T00:00:00Z", 500, 10, ["F3"], ["eeg"], ["V"], "sha", 128));

        public Task<IReadOnlyList<BackendResearchSubject>> ListSubjectsAsync(string projectId, CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<BackendResearchSubject>>([]);
        public Task<BackendResearchSubject> CreateSubjectAsync(string projectId, string localCode, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<SubjectResolutionResponse> ResolveSubjectAsync(string projectId, CreateSubjectRequest request, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendResearchSubject> UpdateSubjectAsync(string projectId, string subjectId, CreateSubjectRequest request, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<SubjectDeletionResponse> DeleteSubjectAsync(string projectId, string subjectId, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendResearchSession> BindSessionSubjectAsync(string projectId, string sessionId, BindResearchSessionRequest request, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendResearchSession> CreateSessionAsync(string projectId, CreateResearchSessionRequest request, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendResearchSession> RenameSessionAsync(string projectId, string sessionId, string name, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendResearchSession> EditSessionAsync(string projectId, string sessionId, EditResearchSessionRequest request, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendProjectRecordingDeletion> DeleteImportedRecordingAsync(string projectId, string sessionId, CancellationToken cancellationToken) => throw new NotSupportedException();
        public Task<BackendRawSampleRange> ReadRawSamplesAsync(string recordingId, long startSample, long endSample, CancellationToken cancellationToken) => throw new NotSupportedException();
    }
}
