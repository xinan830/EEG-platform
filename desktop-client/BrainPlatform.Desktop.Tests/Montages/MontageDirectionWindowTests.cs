using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Montages.Views;
using BrainPlatform.Desktop.Shared.Controls;
using BrainPlatform.Desktop.Tests.Shared;

namespace BrainPlatform.Desktop.Tests.Montages;

[Collection("WPF application resources")]
public sealed class MontageDirectionWindowTests(WpfApplicationFixture application)
{
    [Fact]
    public void ImportedChannelLabelsResolveForPreviewAndUnknownSitesStayUnplotted() => application.Run(() =>
    {
        var workspace = new MontageConfigurationWorkspaceViewModel(
            new ChannelConfigurationWorkspaceViewModel(new ChannelMappingViewModel()));
        var source = MontageAppearanceTests.Source();
        workspace.BeginSessionProfile(source with
        {
            Channels = [source.Channels[0], source.Channels[1] with { ElectrodeLabel = "UnknownSite" }],
        });
        var locationClient = new PreviewLocationClient();
        var window = new MontageDirectionWindow(workspace, locationClient);
        window.RaiseEvent(new RoutedEventArgs(FrameworkElement.LoadedEvent));

        var map = (MontageDirectionMap)window.FindName("DirectionMap");
        var arrow = Assert.Single(map.Arrows!);
        Assert.Equal(("F3", "REF"), (arrow.FromLabel, arrow.ToLabel));
        Assert.Contains(map.Points!, point => point is { Label: "F3", X: -0.33, Y: -0.46 });
        Assert.DoesNotContain(map.Points!, point => point.Label == "UnknownSite");
        Assert.Contains("UnknownSite", ((TextBlock)window.FindName("DirectionStatus")).Text);
        Assert.All(workspace.DraftChannelConfiguration!.Channels, channel => Assert.Null(channel.ElectrodeLocation));
        window.Close();
    });

    [Theory]
    [InlineData(620, 560)]
    [InlineData(820, 720)]
    [InlineData(1536, 864)]
    public void WindowStartsMaximizedAndEnlargedHeadFitsAvailableSpace(int width, int height) => application.Run(() =>
    {
        var workspace = new MontageConfigurationWorkspaceViewModel(
            new ChannelConfigurationWorkspaceViewModel(new ChannelMappingViewModel()));
        var source = MontageAppearanceTests.Source();
        workspace.BeginSessionProfile(source with
        {
            Channels = source.Channels.Select((channel, index) => channel with
            {
                ManualMapPosition = new(-0.3 - index * 0.3, -0.3),
            }).ToArray(),
        });
        var window = new MontageDirectionWindow(workspace);
        Assert.Equal(WindowState.Maximized, window.WindowState);
        var content = (FrameworkElement)window.Content;
        content.Measure(new Size(width, height));
        content.Arrange(new Rect(0, 0, width, height));
        content.UpdateLayout();
        var map = (MontageDirectionMap)window.FindName("DirectionMap");
        var head = VisualTreeHelper.GetDrawing(map).Children.OfType<GeometryDrawing>()
            .First(drawing => drawing.Geometry is EllipseGeometry).Geometry.Bounds;
        var expected = ScalpMapRenderer.GetHeadBounds(map.ActualWidth, map.ActualHeight, 5, 24, 0.46);
        Assert.Equal(expected, head);
        Assert.True(head.Top >= 25);
        Assert.True(head.Left >= 10);
        Assert.True(head.Right <= map.ActualWidth - 10);
        Assert.True(head.Bottom <= map.ActualHeight - 10);
        Assert.NotEmpty(map.Arrows!);
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(content);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var output = File.Create(Path.Combine(Path.GetTempPath(), $"eeg-montage-direction-{width}.png"));
        encoder.Save(output);
        window.Close();
    });

    private sealed class PreviewLocationClient : IElectrodeLocationClient
    {
        public Task<IReadOnlyList<ElectrodeLocationResolution>> ResolveAsync(
            IReadOnlyList<string> labels, CancellationToken cancellationToken)
        {
            Assert.Equal(new[] { "F3", "UnknownSite" }, labels);
            return Task.FromResult<IReadOnlyList<ElectrodeLocationResolution>>(
            [
                new("F3", "available", "F3", [-0.04, 0.04, 0.07], [-0.33, -0.46], "mri", "m", "mne.colin27_1020", "test"),
                new("UnknownSite", "unavailable", null, null, null, null, null, "mne.colin27_1020", "test"),
            ]);
        }

        public Task<ElectrodeScalpModel3D> GetScalpModel3DAsync(CancellationToken cancellationToken) => throw new NotSupportedException();
    }
}
