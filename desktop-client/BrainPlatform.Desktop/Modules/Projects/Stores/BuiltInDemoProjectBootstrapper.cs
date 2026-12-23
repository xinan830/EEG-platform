using System.IO;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Projects.Stores;

/// <summary>Installs the release demo recording into the user's writable project area.</summary>
public sealed class BuiltInDemoProjectBootstrapper
{
    private const string BuiltInProjectId = "builtin-demo-20261222";
    private const string BuiltInProjectNumber = "DEMO-20261222";
    private const string BuiltInProjectName = "内置演示项目";
    private const string BuiltInRecordingName = "内置数据";
    private readonly ResearchProjectStore projectStore;
    private readonly string packageRoot;
    private readonly string userRoot;

    public BuiltInDemoProjectBootstrapper(ResearchProjectStore projectStore, string? packageRoot = null,
        string? userRoot = null)
    {
        this.projectStore = projectStore ?? throw new ArgumentNullException(nameof(projectStore));
        this.packageRoot = packageRoot ?? Path.Combine(AppContext.BaseDirectory, "built-in-demo");
        this.userRoot = userRoot ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BrainPlatform", "built-in-demo");
    }

    public async Task<BuiltInDemoBootstrapResult> EnsureInstalledAsync(CancellationToken cancellationToken)
    {
        var sourceRecordings = Path.Combine(packageRoot, "recordings");
        var source = Directory.Exists(sourceRecordings)
            ? Directory.EnumerateDirectories(sourceRecordings).SingleOrDefault()
            : null;
        if (source is null || !File.Exists(Path.Combine(source, "manifest.json")))
            return BuiltInDemoBootstrapResult.Unavailable;

        var projects = (await projectStore.LoadAsync(cancellationToken)).ToList();
        var existing = projects.FirstOrDefault(project => project.Id == BuiltInProjectId);
        var targetProjectDirectory = existing?.DirectoryPath ?? Path.Combine(userRoot, "project");
        var targetRecordingDirectory = Path.Combine(targetProjectDirectory, "recordings", Path.GetFileName(source));
        var wasAlreadyVisible = existing is not null && Directory.Exists(targetRecordingDirectory);

        if (!wasAlreadyVisible)
            await CopyDirectoryAsync(source, targetRecordingDirectory, cancellationToken);
        await WriteBuiltInRecordingDisplayAsync(targetRecordingDirectory, cancellationToken);

        var now = DateTimeOffset.UtcNow;
        var project = existing ?? new ResearchProject(
            BuiltInProjectId,
            BuiltInProjectNumber,
            BuiltInProjectName,
            "随软件提供的真实 EEG 演示项目。",
            "用于首次启动、回溯和算法功能演示。",
            ["内置", "演示"],
            "BrainPlatform",
            targetProjectDirectory,
            now,
            now,
            ResearchProjectStatuses.InProgress,
            "内置数据只用于软件演示和功能验收。请勿将其当作临床结论。");

        if (existing is null)
        {
            projects.Add(project);
            await projectStore.SaveAsync(project, cancellationToken);
        }

        return new BuiltInDemoBootstrapResult(true, !wasAlreadyVisible && existing is null, project);
    }

    private static async Task WriteBuiltInRecordingDisplayAsync(
        string recordingDirectory,
        CancellationToken cancellationToken)
    {
        var displayPath = Path.Combine(recordingDirectory, "recording-display.json");
        if (File.Exists(displayPath))
        {
            try
            {
                using var existing = JsonDocument.Parse(await File.ReadAllTextAsync(displayPath, cancellationToken));
                if (existing.RootElement.TryGetProperty("displayName", out var name) &&
                    string.Equals(name.GetString(), BuiltInRecordingName, StringComparison.Ordinal))
                {
                    return;
                }
            }
            catch (JsonException)
            {
                // Rewrite a malformed sidecar to the safe built-in identity below.
            }
        }

        var display = new
        {
            displayName = BuiltInRecordingName,
            subjectCode = string.Empty,
            subjectName = string.Empty,
            subjectId = (string?)null,
            subjectSex = (string?)null,
            ageAtRecordingYears = (double?)null,
        };
        var json = JsonSerializer.Serialize(display, new JsonSerializerOptions { WriteIndented = true });
        var temporary = displayPath + $".{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllTextAsync(temporary, json, cancellationToken);
            File.Move(temporary, displayPath, true);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    private static async Task CopyDirectoryAsync(string source, string destination, CancellationToken cancellationToken)
    {
        var parent = Path.GetDirectoryName(destination) ?? throw new InvalidOperationException("内置项目目录无效。");
        Directory.CreateDirectory(parent);
        var temporary = Path.Combine(parent, $".demo-{Guid.NewGuid():N}.tmp");
        try
        {
            Directory.CreateDirectory(temporary);
            foreach (var sourcePath in Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories))
            {
                cancellationToken.ThrowIfCancellationRequested();
                var relative = Path.GetRelativePath(source, sourcePath);
                var targetPath = Path.Combine(temporary, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(targetPath)!);
                await using var input = File.OpenRead(sourcePath);
                await using var output = File.Create(targetPath);
                await input.CopyToAsync(output, cancellationToken);
            }

            cancellationToken.ThrowIfCancellationRequested();
            if (Directory.Exists(destination)) Directory.Delete(destination, true);
            Directory.Move(temporary, destination);
        }
        finally
        {
            if (Directory.Exists(temporary)) Directory.Delete(temporary, true);
        }
    }
}

public sealed record BuiltInDemoBootstrapResult(bool IsAvailable, bool WasInstalled, ResearchProject? Project = null)
{
    public static BuiltInDemoBootstrapResult Unavailable { get; } = new(false, false);
}
