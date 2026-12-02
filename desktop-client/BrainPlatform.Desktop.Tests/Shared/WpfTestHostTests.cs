using System.Windows;
using System.Windows.Threading;

namespace BrainPlatform.Desktop.Tests.Shared;

[Collection("WPF application resources")]
public sealed class WpfTestHostTests(WpfApplicationFixture fixture)
{
    [Fact]
    public void Pumping_startup_and_closing_a_window_keeps_resource_host_alive()
    {
        fixture.Run(() =>
        {
            Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
            Assert.Equal(ShutdownMode.OnExplicitShutdown, System.Windows.Application.Current.ShutdownMode);
            var window = new Window { ShowInTaskbar = false, ShowActivated = false };
            window.Show();
            window.Close();
        });
        fixture.Run(() => Assert.False(System.Windows.Application.Current.Dispatcher.HasShutdownStarted));
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Calibration_from_a_worker_updates_waveforms_on_their_dispatcher(bool review)
    {
        Window window = null!;
        fixture.Run(() =>
        {
            window = new Window
            {
                Content = review ? new Modules.Review.Waveform.RecordingReviewSciChartCanvas()
                    : new Modules.Acquisition.Waveform.LiveSciChartCanvas(),
                ShowInTaskbar = false, ShowActivated = false,
            };
            window.Show();
        });
        try
        {
            await Task.Run(BrainPlatform.Desktop.Shared.Display.ScreenCalibrationMetrics.NotifyCalibrationChanged);
            fixture.Run(() => window.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle));
        }
        finally { fixture.Run(window.Close); }
    }

    [Fact]
    public void Application_resources_resolve_all_styles_and_construct_main_window_views()
    {
        fixture.Run(() =>
        {
            static void RealizeAll(ResourceDictionary dictionary)
            {
                foreach (var key in dictionary.Keys)
                    _ = dictionary[key];
                foreach (var merged in dictionary.MergedDictionaries)
                    RealizeAll(merged);
            }

            RealizeAll(System.Windows.Application.Current.Resources);
            var channelDetail = new BrainPlatform.Desktop.Modules.Channels.Views.ChannelDetailView();
            var montageDetail = new BrainPlatform.Desktop.Modules.Montages.Views.MontageDetailView();
            var algorithmWorkspace = new BrainPlatform.Desktop.Modules.Algorithms.Views.AlgorithmWorkspaceView();
            Assert.NotNull(channelDetail);
            Assert.NotNull(montageDetail);
            Assert.NotNull(algorithmWorkspace);
        });
    }
}
