using System.IO;
using System.Runtime.ExceptionServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Tests.Shared;

public sealed class SessionToolbarControllerTests : IDisposable
{
    private readonly string tempFile = Path.Combine(Path.GetTempPath(), $"toolbar-test-{Guid.NewGuid():N}.json");

    public void Dispose()
    {
        try { if (File.Exists(tempFile)) File.Delete(tempFile); } catch { }
    }

    private static (List<SessionToolItem> Tools, List<SessionToolbarPreset> Presets, List<string> Executed) CreateFixture()
    {
        var executed = new List<string>();
        var tools = new List<SessionToolItem>
        {
            new("t.psd", "PSD", "频谱分析", "功率谱密度", new RelayCommand(() => executed.Add("t.psd")), defaultPinned: true, keywords: "spectrum"),
            new("t.rbp", "RBP", "频谱分析", "相对频段功率", new RelayCommand(() => executed.Add("t.rbp")), defaultPinned: true, keywords: "band"),
            new("t.conn", "功能连接", "脑网络", "wPLI 功能连接", new RelayCommand(() => executed.Add("t.conn")), defaultPinned: false, keywords: "wpli connectivity"),
            new("t.faa", "FAA", "脑指标", "额叶不对称", new RelayCommand(() => executed.Add("t.faa")), defaultPinned: false, keywords: "alpha"),
        };
        var presets = new List<SessionToolbarPreset>
        {
            new("默认精简", "基础频谱", ["t.psd", "t.rbp"]),
            new("脑网络研究", "连接与指标", ["t.conn", "t.faa"]),
        };
        return (tools, presets, executed);
    }

    [Fact]
    public void Controller_loads_defaults_pins_reorders_presets_and_persists()
    {
        var (tools, presets, _) = CreateFixture();
        var store = new SessionToolbarProfileStore(tempFile);
        var ctrl = new SessionToolbarController("review", tools, presets, store);

        Assert.Equal(["t.psd", "t.rbp"], ctrl.PinnedTools.Select(t => t.Id));
        Assert.True(ctrl.IsToolbarVisible);

        ctrl.SetPinned("t.conn", true);
        ctrl.MovePinned("t.conn", -2);
        Assert.Equal(["t.conn", "t.psd", "t.rbp"], ctrl.PinnedTools.Select(t => t.Id));

        ctrl.IsToolbarVisible = false;

        // Reload from disk and ignore unknown tool IDs
        File.WriteAllText(tempFile, File.ReadAllText(tempFile).Replace("\"t.psd\"", "\"t.unknown\", \"t.psd\""));
        var (tools2, presets2, _) = CreateFixture();
        var reloaded = new SessionToolbarController("review", tools2, presets2, new SessionToolbarProfileStore(tempFile));
        Assert.Equal(["t.conn", "t.psd", "t.rbp"], reloaded.PinnedTools.Select(t => t.Id));
        Assert.False(reloaded.IsToolbarVisible);

        reloaded.ApplyPreset(presets2[1]);
        Assert.True(reloaded.IsToolbarVisible);
        Assert.Equal(["t.conn", "t.faa"], reloaded.PinnedTools.Select(t => t.Id));

        reloaded.ResetToDefault();
        Assert.Equal(["t.psd", "t.rbp"], reloaded.PinnedTools.Select(t => t.Id));
    }

    [Fact]
    public void Search_matches_title_keywords_and_category_and_executes_command()
    {
        var (tools, presets, executed) = CreateFixture();
        var ctrl = new SessionToolbarController("review", tools, presets, new SessionToolbarProfileStore(tempFile));

        ctrl.UpdateSearch("wpli");
        Assert.Single(ctrl.SearchResults);
        Assert.Equal("t.conn", ctrl.SearchResults[0].Id);

        ctrl.Execute(ctrl.SearchResults[0]);
        Assert.Equal(["t.conn"], executed);

        ctrl.UpdateSearch("频谱");
        Assert.Equal(2, ctrl.SearchResults.Count);
    }

    [Fact]
    public void SearchBox_dropdown_stays_open_shows_empty_state_and_closes_cleanly()
    {
        OnSta(() =>
        {
            var (tools, presets, executed) = CreateFixture();
            var ctrl = new SessionToolbarController("review", tools, presets, new SessionToolbarProfileStore(tempFile));
            var searchBox = new SessionCommandSearchBox { Controller = ctrl };
            var window = new Window
            {
                Content = searchBox,
                Width = 400,
                Height = 200,
                WindowStyle = WindowStyle.None,
                ShowInTaskbar = false,
                Left = -10000,
                Top = -10000,
            };

            try
            {
                window.Show();
                var popup = (Popup)searchBox.FindName("ResultsPopup");
                var list = (ListBox)searchBox.FindName("ResultsList");
                var emptyText = (TextBlock)searchBox.FindName("EmptyStateText");
                var queryBox = (TextBox)searchBox.FindName("QueryBox");

                Assert.True(popup.StaysOpen);
                Assert.False(popup.Focusable);

                searchBox.FocusSearch();
                Assert.True(popup.IsOpen);
                Assert.Equal(Visibility.Visible, list.Visibility);
                Assert.Equal(Visibility.Collapsed, emptyText.Visibility);

                queryBox.Text = "wpli";
                Assert.True(popup.IsOpen);
                Assert.Single(ctrl.SearchResults);
                Assert.Equal(Visibility.Visible, list.Visibility);
                Assert.Equal(Visibility.Collapsed, emptyText.Visibility);

                queryBox.Text = "nonexistent-tool-xyz";
                Assert.True(popup.IsOpen);
                Assert.Empty(ctrl.SearchResults);
                Assert.Equal(Visibility.Collapsed, list.Visibility);
                Assert.Equal(Visibility.Visible, emptyText.Visibility);

                queryBox.Text = "wpli";
                var source = PresentationSource.FromVisual(queryBox)!;
                queryBox.RaiseEvent(new KeyEventArgs(Keyboard.PrimaryDevice, source, 0, Key.Enter)
                {
                    RoutedEvent = Keyboard.PreviewKeyDownEvent,
                });
                Assert.False(popup.IsOpen);
                Assert.Equal(string.Empty, queryBox.Text);
                Assert.Equal(["t.conn"], executed);

                searchBox.FocusSearch();
                Assert.True(popup.IsOpen);
                queryBox.Text = "psd";
                queryBox.RaiseEvent(new KeyEventArgs(Keyboard.PrimaryDevice, source, 0, Key.Escape)
                {
                    RoutedEvent = Keyboard.PreviewKeyDownEvent,
                });
                Assert.False(popup.IsOpen);
                Assert.Equal(string.Empty, queryBox.Text);
            }
            finally
            {
                window.Close();
            }
        });
    }

    [Fact]
    public void SessionToolIcons_AllRegisteredKeysAndProperties_AreFrozenNonEmptyGeometries()
    {
        Assert.True(SessionToolIcons.AllKeys.Count >= 35);
        foreach (var key in SessionToolIcons.AllKeys)
        {
            var geom = SessionToolIcons.Resolve(key);
            Assert.NotNull(geom);
            Assert.True(geom!.IsFrozen, $"Geometry '{key}' should be frozen.");
            Assert.False(geom.Bounds.IsEmpty, $"Geometry '{key}' should have non-empty bounds.");
        }

        Assert.Null(SessionToolIcons.Resolve(null));
        Assert.Null(SessionToolIcons.Resolve("unknown_icon_key"));

        var staticIcons = new[]
        {
            SessionToolIcons.Annotation, SessionToolIcons.Customize, SessionToolIcons.Search,
            SessionToolIcons.Rbp, SessionToolIcons.Psd, SessionToolIcons.Stft,
            SessionToolIcons.Iapf, SessionToolIcons.Faa, SessionToolIcons.ThetaBeta,
            SessionToolIcons.Brainbeat, SessionToolIcons.CorticalHai, SessionToolIcons.Meditation,
            SessionToolIcons.BrainbeatInd, SessionToolIcons.Fatigue,
        };
        foreach (var geom in staticIcons)
        {
            Assert.True(geom.IsFrozen);
            Assert.False(geom.Bounds.IsEmpty);
        }
    }

    [Fact]
    public void ToolbarControls_WithVectorIcons_InstantiateAndArrangeOnSta()
    {
        OnSta(() =>
        {
            var toolbar = new CustomizableSessionToolbar();
            toolbar.Measure(new Size(960, 64));
            toolbar.Arrange(new Rect(0, 0, 960, 64));
            toolbar.UpdateLayout();

            var search = new SessionCommandSearchBox();
            search.Measure(new Size(220, 32));
            search.Arrange(new Rect(0, 0, 220, 32));

            var reviewAnn = new BrainPlatform.Desktop.Modules.Review.Views.ReviewAnnotationTool();
            reviewAnn.Measure(new Size(80, 56));
            reviewAnn.Arrange(new Rect(0, 0, 80, 56));

            var acqAnn = new BrainPlatform.Desktop.Modules.Acquisition.Views.AcquisitionAnnotationTool();
            acqAnn.Measure(new Size(80, 56));
            acqAnn.Arrange(new Rect(0, 0, 80, 56));

            var liveStrip = new BrainPlatform.Desktop.Modules.Acquisition.Views.LiveAnalysisToolbarStrip();
            liveStrip.Measure(new Size(900, 56));
            liveStrip.Arrange(new Rect(0, 0, 900, 56));
        });
    }

    private static void OnSta(Action action)
    {
        Exception? failure = null;
        var thread = new Thread(() => { try { action(); } catch (Exception error) { failure = error; } });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) ExceptionDispatchInfo.Capture(failure).Throw();
    }
}
