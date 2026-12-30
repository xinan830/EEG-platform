using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.Views;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class ProjectTrashTests
{
    [Fact]
    public async Task LocalRecording_TrashRestorePurgeAndEmpty_AreIsolatedPerProject()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-platform-project-trash-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            var p1Dir = Path.Combine(root, "p1");
            var p2Dir = Path.Combine(root, "p2");
            var rec1Dir = Path.Combine(p1Dir, "recordings", "rec-1");
            var rec2Dir = Path.Combine(p2Dir, "recordings", "rec-2");
            Directory.CreateDirectory(rec1Dir);
            Directory.CreateDirectory(rec2Dir);
            await File.WriteAllTextAsync(Path.Combine(rec1Dir, "manifest.json"), "{}");
            await File.WriteAllTextAsync(Path.Combine(rec2Dir, "manifest.json"), "{}");

            var p1 = new ResearchProject("p1", "项目A", "P1", "", "", [], "tester", p1Dir, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
            var p2 = new ResearchProject("p2", "项目B", "P2", "", "", [], "tester", p2Dir, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
            await store.SaveAsync(p1, CancellationToken.None);
            await store.SaveAsync(p2, CancellationToken.None);

            var vm = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);
            await vm.RefreshAsync();
            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p1");

            var row1 = new ProjectRecordingRow("s1", "本地记录1", "2026-12-29", "00:01:00", "250 Hz", "19 信号通道", "已完成", rec1Dir);
            await vm.DeleteRecordingAsync(row1);
            Assert.False(Directory.Exists(rec1Dir));
            Assert.Single(vm.TrashedRecordings);
            Assert.Equal("回收站 (1)", vm.TrashButtonLabel);

            // Project B trash stays empty
            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p2");
            Assert.Empty(vm.TrashedRecordings);

            // Switch back to A and restore
            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p1");
            await vm.RestoreTrashedRecordingAsync(Assert.Single(vm.TrashedRecordings));
            Assert.True(Directory.Exists(rec1Dir));
            Assert.Empty(vm.TrashedRecordings);

            // Move both A and B to trash, empty A -> B remains intact
            await vm.DeleteRecordingAsync(row1);
            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p2");
            var row2 = new ProjectRecordingRow("s2", "本地记录2", "2026-12-29", "00:01:00", "250 Hz", "19 信号通道", "已完成", rec2Dir);
            await vm.DeleteRecordingAsync(row2);

            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p1");
            await vm.EmptyTrashAsync();
            Assert.Empty(vm.TrashedRecordings);

            vm.SelectedProject = vm.Projects.Single(p => p.Id == "p2");
            Assert.Single(vm.TrashedRecordings);
            await vm.PermanentlyDeleteTrashedRecordingAsync(Assert.Single(vm.TrashedRecordings));
            Assert.Empty(vm.TrashedRecordings);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    [Fact]
    public void ProjectTrashDialog_InstantiatesWithoutMissingResources()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var vm = new ProjectWorkspaceViewModel(new OperationNotificationCenter());
                var dialog = new ProjectTrashDialog(vm);
                dialog.Close();
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        Assert.Null(failure);
    }
}
