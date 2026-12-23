using System.Text.Json;
using BrainPlatform.Desktop.Modules.Projects.Stores;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class BuiltInDemoProjectBootstrapperTests
{
    [Fact]
    public async Task Installs_demo_project_and_preserves_existing_installation()
    {
        var root = Path.Combine(Path.GetTempPath(), $"brain-demo-{Guid.NewGuid():N}");
        var package = Path.Combine(root, "package");
        var user = Path.Combine(root, "user");
        var source = Path.Combine(package, "recordings", "demo-recording");
        Directory.CreateDirectory(source);
        await File.WriteAllTextAsync(Path.Combine(source, "manifest.json"), "{}");
        await File.WriteAllTextAsync(Path.Combine(source, "samples-000001.bin"), "sample");
        await File.WriteAllTextAsync(
            Path.Combine(source, "recording-display.json"),
            "{\"displayName\":\"原始名称\"}");
        var index = Path.Combine(root, "projects.json");
        try
        {
            var store = new ResearchProjectStore(index);
            var bootstrapper = new BuiltInDemoProjectBootstrapper(store, package, user);
            var first = await bootstrapper.EnsureInstalledAsync(CancellationToken.None);
            var second = await bootstrapper.EnsureInstalledAsync(CancellationToken.None);

            Assert.True(first.WasInstalled);
            Assert.False(second.WasInstalled);
            var project = Assert.Single(await store.LoadAsync(CancellationToken.None));
            Assert.Equal("内置演示项目", project.Name);
            var installedRecording = Path.Combine(project.RecordingsDirectory, "demo-recording");
            Assert.True(File.Exists(Path.Combine(installedRecording, "manifest.json")));
            var display = await File.ReadAllTextAsync(Path.Combine(installedRecording, "recording-display.json"));
            using var displayDocument = JsonDocument.Parse(display);
            Assert.Equal("内置数据", displayDocument.RootElement.GetProperty("displayName").GetString());
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }
}
