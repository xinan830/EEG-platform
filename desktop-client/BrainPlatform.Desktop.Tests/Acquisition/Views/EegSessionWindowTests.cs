using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Shell;
using BrainPlatform.Desktop.Modules.Acquisition.Views;
using BrainPlatform.Desktop.Shared.Dialogs;
using BrainPlatform.Desktop.Tests.Shared;

namespace BrainPlatform.Desktop.Tests.Views;

[Collection("WPF application resources")]
public sealed class EegSessionWindowTests(WpfApplicationFixture fixture)
{
    [Fact]
    public void Native_frame_keeps_rounding_preference_and_resizing_after_restore()
    {
        fixture.Run(() =>
        {
            var resources = new ResourceDictionary
            {
                Source = new Uri("/BrainPlatform.Desktop;component/Shared/Styles/InstrumentWorkspaceStyles.xaml",
                    UriKind.RelativeOrAbsolute),
            };
            System.Windows.Application.Current.Resources.MergedDictionaries.Add(resources);
            var owner = new Window();
            EegSessionWindow? window = null;
            try
            {
                _ = new WindowInteropHelper(owner).EnsureHandle();
                window = new EegSessionWindow(owner, "数据回溯", new Border(),
                    SessionCloseRequest.Review, () => Task.CompletedTask);
                var chrome = WindowChrome.GetWindowChrome(window);
                Assert.False(window.AllowsTransparency);
                Assert.Equal(ResizeMode.CanResize, window.ResizeMode);
                Assert.Equal(new CornerRadius(8), chrome.CornerRadius);
                Assert.Equal(new Thickness(1), chrome.GlassFrameThickness);
                Assert.Equal(new Thickness(6), chrome.ResizeBorderThickness);

                // Create an invisible HWND, without opening a session on the user's desktop.
                var handle = new WindowInteropHelper(window).EnsureHandle();
                foreach (var state in new[] { WindowState.Normal, WindowState.Maximized, WindowState.Normal })
                {
                    window.WindowState = state;
                    Assert.Equal(state, window.WindowState);
                    if (OperatingSystem.IsWindowsVersionAtLeast(10, 0, 22000))
                    {
                        Assert.Equal(0, DwmGetWindowAttribute(handle, 33, out var preference, sizeof(int)));
                        Assert.Equal(2, preference);
                    }
                }
            }
            finally
            {
                window?.CloseCompletedSession();
                owner.Close();
                System.Windows.Application.Current.Resources.MergedDictionaries.Remove(resources);
            }
        });
    }

    [Fact]
    public void Caption_buttons_remain_inside_window_bounds_at_minimum_width()
    {
        fixture.Run(() =>
        {
            var resources = new ResourceDictionary
            {
                Source = new Uri("/BrainPlatform.Desktop;component/Shared/Styles/InstrumentWorkspaceStyles.xaml",
                    UriKind.RelativeOrAbsolute),
            };
            System.Windows.Application.Current.Resources.MergedDictionaries.Add(resources);
            var owner = new Window();
            EegSessionWindow? window = null;
            try
            {
                _ = new WindowInteropHelper(owner).EnsureHandle();
                window = new EegSessionWindow(owner, "数据回溯", new Border(),
                    SessionCloseRequest.Review, () => Task.CompletedTask);
                var menu = new Menu();
                foreach (var label in new[] { "文件", "视图", "预处理", "频谱分析", "非线性分析", "脑指标", "脑网络", "睡眠分析", "事件检测", "扩展" })
                {
                    menu.Items.Add(new MenuItem { Header = label, Padding = new Thickness(9, 4, 9, 4) });
                }
                var captionMenuHost = (ContentPresenter)window.FindName("CaptionMenuHost");
                var captionSearchBox = (FrameworkElement)window.FindName("CaptionSearchBox");
                var captionSearchColumn = (ColumnDefinition)window.FindName("CaptionSearchColumn");
                var templateBadge = (UIElement)window.FindName("TemplateBadgeText");
                var breadcrumb = (UIElement)window.FindName("TitleBreadcrumbPanel");
                var minBtn = (Button)window.FindName("CaptionMinimizeButton");
                var maxBtn = (Button)window.FindName("CaptionMaximizeButton");
                var closeBtn = (Button)window.FindName("CaptionCloseButton");

                captionMenuHost.Content = menu;
                captionSearchBox.Visibility = Visibility.Visible;
                captionSearchColumn.Width = new GridLength(1, GridUnitType.Star);
                captionSearchColumn.MaxWidth = 222;

                var root = (UIElement)window.Content;
                window.UpdateResponsiveCaptionLayout(1000);
                root.Measure(new Size(1000, 640));
                root.Arrange(new Rect(0, 0, 1000, 640));
                root.UpdateLayout();

                Assert.Equal(Visibility.Collapsed, templateBadge.Visibility);
                Assert.Equal(Visibility.Collapsed, breadcrumb.Visibility);
                Assert.Equal(Visibility.Visible, minBtn.Visibility);
                Assert.Equal(Visibility.Visible, maxBtn.Visibility);
                Assert.Equal(Visibility.Visible, closeBtn.Visibility);
                Assert.True(minBtn.ActualWidth > 0 && maxBtn.ActualWidth > 0 && closeBtn.ActualWidth > 0);
                Assert.True(closeBtn.TranslatePoint(new Point(closeBtn.ActualWidth, 0), root).X <= 1000.5);

                window.UpdateResponsiveCaptionLayout(1440);
                root.Measure(new Size(1440, 820));
                root.Arrange(new Rect(0, 0, 1440, 820));
                root.UpdateLayout();

                Assert.Equal(Visibility.Visible, templateBadge.Visibility);
                Assert.Equal(Visibility.Visible, breadcrumb.Visibility);
            }
            finally
            {
                window?.CloseCompletedSession();
                owner.Close();
                System.Windows.Application.Current.Resources.MergedDictionaries.Remove(resources);
            }
        });
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out int value, int size);
}
