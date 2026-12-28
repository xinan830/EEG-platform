using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using BrainPlatform.Desktop.Modules.Settings.Services;
using BrainPlatform.Desktop.Modules.Settings.ViewModels;
using BrainPlatform.Desktop.Modules.Settings.Views;

namespace BrainPlatform.Desktop.Tests.Settings;

public sealed class SettingsCacheViewTests
{
    [Fact]
    public async Task SettingsRendersEntryCardAndDetailViewBindsGranularClearState()
    {
        var completion = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            try
            {
                SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
                var pending = new TaskCompletionSource<CacheClearResult>();
                var model = new CacheMaintenanceViewModel(() => pending.Task);
                var settings = new SettingsView { DataContext = new { CacheMaintenance = model }, Width = 1100, Height = 760 };
                settings.Measure(new Size(1100, 760));
                settings.Arrange(new Rect(0, 0, 1100, 760));
                settings.UpdateLayout();
                Pump();
                var entryButton = Descendants<Button>(settings).Single(item => item.Name == "CacheMaintenanceEntryButton");
                Assert.True(entryButton.IsEnabled);
                Assert.DoesNotContain(Descendants<Button>(settings), item => Equals(item.Content, "清除缓存"));

                var detail = new CacheMaintenanceView { DataContext = new { CacheMaintenance = model }, Width = 1100, Height = 760 };
                detail.Measure(new Size(1100, 760));
                detail.Arrange(new Rect(0, 0, 1100, 760));
                detail.UpdateLayout();
                Pump();
                var clearButton = Descendants<Button>(detail).Single(item => Equals(item.Content, "清理已选项目"));
                Assert.Same(model.ClearSelectedCommand, clearButton.Command);
                Assert.True(clearButton.IsEnabled);
                clearButton.Command.Execute(null);
                Pump();
                Assert.False(clearButton.IsEnabled);
                Assert.Equal("正在清理…", clearButton.Content);
                pending.SetResult(new CacheClearResult(2, 4, 1024 * 1024, 3));
                Pump();
                Assert.True(clearButton.IsEnabled);
                Assert.Equal("清理已选项目", clearButton.Content);
                Assert.Contains(Descendants<TextBlock>(detail), item => item.Text.Contains("已清除 2 个动态窗口"));
                var preview = Environment.GetEnvironmentVariable("BRAIN_SETTINGS_PREVIEW_PATH");
                if (!string.IsNullOrWhiteSpace(preview))
                {
                    detail.UpdateLayout();
                    var bitmap = new RenderTargetBitmap(1100, 760, 96, 96, PixelFormats.Pbgra32);
                    bitmap.Render(detail);
                    var png = new PngBitmapEncoder();
                    png.Frames.Add(BitmapFrame.Create(bitmap));
                    using var file = File.Create(preview);
                    png.Save(file);
                }
                completion.SetResult();
            }
            catch (Exception error) { completion.SetException(error); }
            finally { Dispatcher.CurrentDispatcher.InvokeShutdown(); }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        await completion.Task;
    }

    [Fact]
    public void UnifiedThirdPartyNoticesExistOnlyInRootAndLoadInSettingsDialog()
    {
        var (filePath, content) = ThirdPartyNoticesDialog.LoadNotices(AppContext.BaseDirectory);
        Assert.NotNull(filePath);
        Assert.Equal(Path.Combine(AppContext.BaseDirectory, "THIRD_PARTY_NOTICES.txt"), filePath);
        Assert.False(File.Exists(Path.Combine(AppContext.BaseDirectory, "Assets", "Topomap3D", "THIRD_PARTY_NOTICES.txt")));
        Assert.Contains("FreeSurfer Software License Agreement Version 1.0", content);
        Assert.Contains("NIIVUE (v0.54.0)", content);
        Assert.Contains("THREE.JS (r170)", content);
    }

    private static void Pump() => Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);

    private static IEnumerable<T> Descendants<T>(DependencyObject root) where T : DependencyObject
    {
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(root); index++)
        {
            var child = VisualTreeHelper.GetChild(root, index);
            if (child is T match) yield return match;
            foreach (var descendant in Descendants<T>(child)) yield return descendant;
        }
    }
}
