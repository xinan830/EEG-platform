using System.IO;
using System.Text.RegularExpressions;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Infrastructure;

public sealed class DesktopArchitectureBoundaryTests
{
    private static readonly string[] ProhibitedRootFolders =
    [
        "Services", "ViewModels", "Models", "Helpers", "Utils", "Managers", "Domain", "Configuration",
    ];

    private static string DesktopRoot()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null)
        {
            var candidate = Path.Combine(dir.FullName, "desktop-client", "BrainPlatform.Desktop");
            if (Directory.Exists(candidate))
            {
                return candidate;
            }

            dir = dir.Parent;
        }

        throw new DirectoryNotFoundException("Could not locate desktop-client/BrainPlatform.Desktop from test base directory.");
    }

    private static IEnumerable<string> SourceFiles(string root, params string[] extensions)
    {
        return Directory.EnumerateFiles(root, "*.*", SearchOption.AllDirectories)
            .Where(path =>
            {
                var rel = Path.GetRelativePath(root, path);
                if (rel.StartsWith("bin", StringComparison.OrdinalIgnoreCase) ||
                    rel.StartsWith("obj", StringComparison.OrdinalIgnoreCase) ||
                    rel.StartsWith("artifacts", StringComparison.OrdinalIgnoreCase))
                {
                    return false;
                }

                return extensions.Contains(Path.GetExtension(path), StringComparer.OrdinalIgnoreCase);
            });
    }

    [Fact]
    public void Desktop_has_no_prohibited_root_catch_all_folders()
    {
        var root = DesktopRoot();
        var present = ProhibitedRootFolders.Where(name => Directory.Exists(Path.Combine(root, name))).ToList();
        Assert.Empty(present);
    }

    [Fact]
    public void Desktop_has_no_retired_root_views_or_viewmodels_namespaces()
    {
        var root = DesktopRoot();
        var violations = new List<string>();
        foreach (var file in SourceFiles(root, ".cs", ".xaml"))
        {
            var text = File.ReadAllText(file);
            if (HasRetiredNamespace(text))
            {
                violations.Add(Path.GetRelativePath(root, file));
            }
        }

        Assert.Empty(violations);
    }

    [Fact]
    public void Feature_views_do_not_reference_MainWindow()
    {
        var root = DesktopRoot();
        var modulesDir = Path.Combine(root, "Modules");
        var violations = new List<string>();
        foreach (var file in SourceFiles(modulesDir, ".cs", ".xaml"))
        {
            var text = File.ReadAllText(file);
            if (HasDisallowedMainWindowReference(text))
            {
                violations.Add(Path.GetRelativePath(root, file));
            }
        }

        Assert.Empty(violations);
    }

    [Fact]
    public void Shared_and_Infrastructure_respect_layer_direction()
    {
        var root = DesktopRoot();
        var violations = new List<string>();
        // Explicit, path-scoped allowlist for existing DTO/diagnostics imports in Shared (tracked in verification.md).
        var allowedSharedTopomap = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            @"Shared\Controls\Topomap\Topomap3DModelProvider.cs",
            @"Shared\Controls\Topomap\Topomap3DScenePreparer.cs",
            @"Shared\Controls\Topomap\Topomap3DView.xaml.cs",
            @"Shared\Controls\Topomap\Topomap3DWebPayloadBuilder.cs",
            @"Shared\Controls\Topomap\Topomap3DWebView.xaml.cs",
            @"Shared\Controls\Topomap\TopomapCanvas.cs",
            @"Shared\Controls\Topomap\TopomapColorScaleState.cs",
            @"Shared\Controls\Topomap\TopomapSwitchableView.xaml.cs",
            @"Shared\Controls\Topomap\TopomapVisualPreparer.cs",
        };
        foreach (var file in SourceFiles(Path.Combine(root, "Shared"), ".cs"))
        {
            var rel = Path.GetRelativePath(root, file);
            var text = File.ReadAllText(file);
            if (Regex.IsMatch(text, @"\busing\s+BrainPlatform\.Desktop\.Modules\b") && !allowedSharedTopomap.Contains(rel))
            {
                violations.Add($"Shared -> {rel}");
            }
            if (Regex.IsMatch(text, @"\busing\s+BrainPlatform\.Desktop\.Infrastructure\.(?!Diagnostics\b)"))
            {
                violations.Add($"Shared -> non-Diagnostics Infrastructure in {rel}");
            }
        }

        foreach (var file in SourceFiles(Path.Combine(root, "Infrastructure"), ".cs"))
        {
            var text = File.ReadAllText(file);
            if (Regex.IsMatch(text, @"\busing\s+BrainPlatform\.Desktop\.Modules\b"))
            {
                violations.Add($"Infrastructure -> {Path.GetRelativePath(root, file)}");
            }
        }

        Assert.Empty(violations);
    }

    [Fact]
    public void Acquisition_does_not_import_vendor_drivers_directly()
    {
        var root = DesktopRoot();
        var violations = new List<string>();
        foreach (var file in SourceFiles(Path.Combine(root, "Modules", "Acquisition"), ".cs"))
        {
            var text = File.ReadAllText(file);
            if (text.Contains("BrainPlatform.Desktop.Modules.Devices.Drivers", StringComparison.Ordinal))
            {
                violations.Add(Path.GetRelativePath(root, file));
            }
        }

        Assert.Empty(violations);
    }

    [Fact]
    public void Production_HttpClient_constructions_use_DiagnosticHttpMessageHandler()
    {
        var root = DesktopRoot();
        var violations = new List<string>();
        foreach (var file in SourceFiles(root, ".cs"))
        {
            var text = File.ReadAllText(file);
            if (HasBareHttpClientConstruction(text))
            {
                violations.Add(Path.GetRelativePath(root, file));
            }
        }

        Assert.Empty(violations);
    }

    [Theory]
    [InlineData("namespace BrainPlatform.Desktop.Views;")]
    [InlineData("x:Class=\"BrainPlatform.Desktop.ViewModels.Foo\"")]
    public void Boundary_helper_rejects_retired_namespaces(string sample) => Assert.True(HasRetiredNamespace(sample));

    [Fact]
    public void Boundary_helper_rejects_MainWindow_cast() =>
        Assert.True(HasDisallowedMainWindowReference("if (owner is BrainPlatform.Desktop.MainWindow mw) { }"));

    [Fact]
    public void Boundary_helper_rejects_bare_HttpClient() =>
        Assert.True(HasBareHttpClientConstruction("var client = new HttpClient { BaseAddress = uri };"));

    private static bool HasRetiredNamespace(string text) =>
        Regex.IsMatch(text, @"\bnamespace\s+BrainPlatform\.Desktop\.(Views|ViewModels)\b") ||
        Regex.IsMatch(text, @"x:Class=""BrainPlatform\.Desktop\.(Views|ViewModels)\.");

    private static bool HasDisallowedMainWindowReference(string text) =>
        Regex.IsMatch(text, @"\b(?:is|as)\s+(?:BrainPlatform\.Desktop\.)?MainWindow\b") ||
        Regex.IsMatch(text, @"\(\s*(?:BrainPlatform\.Desktop\.)?MainWindow\s*\)");

    private static bool HasBareHttpClientConstruction(string text)
    {
        foreach (Match match in Regex.Matches(text, @"new\s+HttpClient\s*(\([^)]*\))?\s*\{?"))
        {
            var args = match.Groups[1].Value;
            if (!args.Contains("DiagnosticHttpMessageHandler", StringComparison.Ordinal) &&
                !args.Contains("handler", StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }

        return false;
    }
}
