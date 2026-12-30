using System.Collections.Specialized;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class RbpReviewPresentationTests
{
    [Fact]
    public void New_window_preserves_channel_graph_and_appends_once_per_channel()
    {
        var model = new RbpReviewAnalysisViewModel();
        model.Apply(Ready(5), 5);
        Assert.Equal("0–5 s", model.CurrentWindowRangeText);
        var histories = model.ChannelHistories;
        var changes = new List<string?>();
        model.PropertyChanged += (_, e) => changes.Add(e.PropertyName);
        var collections = 0;
        foreach (var history in histories)
            history.Windows.CollectionChanged += (_, e) =>
            {
                Assert.Equal(NotifyCollectionChangedAction.Add, e.Action);
                collections++;
            };

        model.Apply(Ready(6), 6);

        Assert.Same(histories, model.ChannelHistories);
        Assert.DoesNotContain(nameof(model.ChannelHistories), changes);
        Assert.Equal(21, collections);
        Assert.All(histories, history => Assert.Equal(new[] { 5d, 6d }, history.Windows.Select(w => w.EndSeconds)));
    }

    [Fact]
    public void Missing_backend_window_range_is_not_inferred_from_the_cursor()
    {
        var model = new RbpReviewAnalysisViewModel();

        model.Apply(new WindowPreviewResponse("session", "recording", 1600, 8, "insufficient_data", [],
            null, false, null, null, null, null, null, null, "rbp-fixture", "fixture"), 8);

        Assert.Equal("分析范围不可用", model.CurrentWindowRangeText);
    }

    [Fact]
    public void First_available_window_appends_to_prepared_channel_histories_after_insufficient_data()
    {
        var model = new RbpReviewAnalysisViewModel();
        model.InitializeChannels(Enumerable.Range(1, 21).Select(index => $"CH{index}"));
        var histories = model.ChannelHistories;

        model.Apply(new WindowPreviewResponse("session", "recording", 600, 3, "insufficient_data", [],
            null, false, null, null, null, null, null, null, "rbp-fixture", "fixture"), 3);

        Assert.Same(histories, model.ChannelHistories);
        Assert.All(histories, history => Assert.Empty(history.Windows));
        model.Apply(Ready(5), 5);

        Assert.Same(histories, model.ChannelHistories);
        Assert.Equal(21, model.ChannelHistories.Count);
        Assert.All(histories, history => Assert.Single(history.Windows));
    }

    [Fact]
    public void Reapplying_same_response_does_not_touch_history_or_notify_charts()
    {
        var model = new RbpReviewAnalysisViewModel();
        var response = Ready(5);
        model.Apply(response, 5);
        var changes = 0;
        model.PropertyChanged += (_, _) => changes++;
        foreach (var history in model.ChannelHistories)
            history.Windows.CollectionChanged += (_, _) => changes++;

        model.Apply(response, 5);

        Assert.Equal(0, changes);
    }

    [Fact]
    public void Backfill_replaces_actual_window_and_new_session_or_detach_clears_history()
    {
        var model = new RbpReviewAnalysisViewModel();
        model.Apply(Ready(5), 5);
        model.Apply(Ready(7), 7);
        var histories = model.ChannelHistories;
        model.Apply(Ready(5, alpha: 0.5), 5);

        Assert.Same(histories, model.ChannelHistories);
        Assert.All(histories, history =>
        {
            Assert.Equal(2, history.Windows.Count);
            Assert.Equal(0.5, history.Windows[0].Shares[2]);
            Assert.Equal(0.6, history.Windows[1].Shares[2]);
        });
        model.Apply(Ready(9) with { RunId = "new-session" }, 9);
        Assert.NotSame(histories, model.ChannelHistories);
        Assert.All(model.ChannelHistories, history => Assert.Single(history.Windows));
        model.Apply(null, 0);
        Assert.Empty(model.ChannelHistories);
        Assert.False(model.HasResult);
    }

    [Fact]
    public void Topomap_payload_contains_all_bands_without_client_side_selection()
    {
        var model = new RbpReviewAnalysisViewModel();
        var bands = new[] { "delta", "theta", "alpha", "beta", "gamma" }
            .Select(id => new TopomapField($"rbp.relative.{id}", id, "ratio", null, [], null, "ready", [], [], null, null)).ToArray();
        var response = new TopomapResponse("window-1", "recording", 5, 10,
            "ready", "rbp-v2", "build", "mne.colin27_1020", "mri", "m",
            bands, null, null);
        model.ApplyTopomap(response);

        Assert.Same(response, model.Topomap);
        Assert.Equal(5, model.Topomap!.Fields.Count);
        Assert.True(model.IsAllTopomapBandsSelected);
        Assert.Contains("标准模板位置", model.TopomapStatusText);
        Assert.Contains("5", model.TopomapWindowText);
        Assert.Equal("5–10 s", model.TopomapWindowText);

        var firstBandSlot = model.TopomapBands[0];
        var nextBands = bands.Select(band => band with { Points = new List<TopomapPoint>() }).ToArray();
        var next = response with
        {
            RunId = "window-2",
            WindowStartSeconds = 10,
            WindowEndSeconds = 15,
            Fields = nextBands,
        };
        Assert.True(model.ApplyTopomapIfAvailable(next));
        Assert.Same(firstBandSlot, model.TopomapBands[0]);
        Assert.Same(nextBands[0], firstBandSlot.Field);
        Assert.False(model.ApplyTopomapIfAvailable(null));
        Assert.Same(next, model.Topomap);

        model.ClearTopomap();
        Assert.Empty(model.TopomapBands);
        Assert.Null(model.Topomap);
    }

    [Fact]
    public void Displayed_window_range_tracks_the_visible_topomap_not_an_older_cursor_lookup()
    {
        var model = new RbpReviewAnalysisViewModel();
        model.Apply(Ready(29), 29);
        model.SelectedChart = "脑电地形图";
        Assert.Equal((24d, 29d), model.DisplayedWindowRange);

        var field = new TopomapField("rbp.relative.alpha", "alpha", "ratio", null, [], null,
            "ready", [], [], null, null);
        model.ApplyTopomap(new TopomapResponse("map-27-37", "recording", 27, 37,
            "ready", "rbp-v2", "build", "montage", "surface", "m", [field], null, null));

        Assert.Equal((27d, 37d), model.DisplayedWindowRange);
    }

    [Fact]
    public void Chart_selector_switches_between_stacked_history_and_topomap_pages()
    {
        var model = new RbpReviewAnalysisViewModel();

        Assert.True(model.IsStackedChartSelected);
        Assert.False(model.IsTopomapSelected);

        model.SelectedChart = "脑电地形图";

        Assert.False(model.IsStackedChartSelected);
        Assert.True(model.IsTopomapSelected);
    }

    [Fact]
    public void Topomap_band_selector_keeps_the_selected_single_band_response()
    {
        var model = new RbpReviewAnalysisViewModel();
        var bands = new[] { "delta", "theta", "alpha", "beta", "gamma" }
            .Select(id => new TopomapField($"rbp.relative.{id}", id, "ratio", null, [], null, "ready", [], [], null, null)).ToArray();
        var response = new TopomapResponse("window", "recording", 0, 5, "ready", "v1", "build",
            "mne", "mri", "m", bands, null, null);
        model.ApplyTopomap(response);

        var bandPropertyChanged = false;
        model.PropertyChanged += (_, e) =>
            bandPropertyChanged |= e.PropertyName == nameof(model.SelectedTopomapBandId);
        model.SelectedTopomapBandId = "alpha";

        Assert.Equal("rbp.relative.alpha", model.SelectedTopomapField!.FieldId);
        Assert.Equal("window", model.Topomap!.RunId);
        Assert.True(bandPropertyChanged);

        var singleBandResponse = response with { Fields = [bands[2]] };
        model.ApplyTopomap(singleBandResponse);

        Assert.Equal("rbp.relative.alpha", model.SelectedTopomapField!.FieldId);
        Assert.Single(model.TopomapBands);
    }

    [Fact]
    public void Topomap_power_selector_is_independent_from_band_selector()
    {
        var model = new RbpReviewAnalysisViewModel();

        model.SelectedTopomapBandId = "alpha";
        model.SelectedTopomapPowerType = "absolute";

        Assert.Equal("alpha", model.SelectedTopomapBandId);
        Assert.Equal("absolute", model.SelectedTopomapPowerType);
        Assert.Equal("uV^2", model.SelectedTopomapPowerUnit);

        model.SelectedTopomapPowerType = "relative";
        Assert.Equal("ratio", model.SelectedTopomapPowerUnit);
    }

    [Fact]
    public void Topomap_power_selector_displays_the_option_label()
    {
        Assert.Equal("相对功率", new TopomapPowerTypeOption("relative", "相对功率").ToString());
        Assert.Equal("绝对功率", new TopomapPowerTypeOption("absolute", "绝对功率").ToString());
    }

    internal static WindowPreviewResponse LockedResult() => Ready(80) with
    {
        Window = new WindowPreviewWindow("linked", 0, 10000, 16000, "ready", "clean", []),
        WindowStartSeconds = 50,
    };

    [Theory]
    [InlineData(0)]
    [InlineData(52)]
    [InlineData(79)]
    [InlineData(80)]
    [InlineData(110)]
    public void Locked_rbp_displays_only_the_accepted_window_regardless_of_panel_open_time(double cursor)
    {
        var model = new RbpReviewAnalysisViewModel();
        model.Apply(Ready(45), 45);
        model.LockWindow(50, 80);
        model.Apply(LockedResult(), cursor);
        Assert.True(model.HasResult);
        Assert.Equal((50d, 80d), model.DisplayedWindowRange);
        Assert.Equal(0.6, model.Bands[2].Share);
        Assert.Single(model.Trend);
        Assert.All(model.ChannelHistories, history => Assert.Single(history.Windows));
        model.UpdateCursor(30);
        Assert.Equal((50d, 80d), model.CurrentCursorWindowRange);
        Assert.True(model.HasResult);
    }

    [Theory]
    [InlineData("rejected")]
    [InlineData("unavailable")]
    [InlineData("available")]
    public void Invalid_locked_result_cannot_reuse_a_previous_success(string status)
    {
        var model = new RbpReviewAnalysisViewModel();
        model.LockWindow(50, 80);
        model.Apply(LockedResult(), 80);
        model.Apply(status == "available" ? Ready(80) : LockedResult() with { Status = status }, 85);
        Assert.False(model.HasResult);
        Assert.Null(model.DisplayedWindowRange);
        Assert.Empty(model.ChannelHistories);
        Assert.Empty(model.Trend);
        Assert.DoesNotContain("已锁定", model.LockedWindowText);
    }

    [Fact]
    public void Linked_interval_is_pinned_only_when_backend_returns_the_same_actual_range()
    {
        var model = new RbpReviewAnalysisViewModel();
        model.LockWindow(50, 70);

        model.Apply(Ready(70) with
        {
            Window = new WindowPreviewWindow("linked", 0, 10_000, 14_000, "ready", "clean", []),
            WindowStartSeconds = 50,
            WindowEndSeconds = 70,
        }, 70);

        Assert.True(model.IsWindowLocked);
        Assert.Contains("50–70 s", model.LockedWindowText);
        Assert.Contains("已锁定", model.LockedWindowText);

        model.Apply(Ready(71), 71);
        Assert.Contains("未能核实", model.LockedWindowText);

        model.UnlockWindow();
        Assert.False(model.IsWindowLocked);
        Assert.Equal(string.Empty, model.LockedWindowText);
    }

    [Fact]
    public void Topomap_absolute_scale_is_cleared_only_when_analysis_session_changes()
    {
        var model = new RbpReviewAnalysisViewModel();
        var band = new TopomapField("rbp.absolute.alpha", "alpha", "uV^2", null, [], null, "ready", [], [], null, null);
        model.Apply(Ready(5) with { RunId = "session-1" }, 5);
        model.TopomapColorScales.Remember(band, 1, 5);
        Assert.Null(model.TopomapColorScales.GetBounds(band));

        model.TopomapColorScales.IsLocked = true;
        Assert.Equal((1d, 5d), model.TopomapColorScales.GetBounds(band));

        model.Apply(Ready(6) with { RunId = "session-1" }, 6);
        Assert.Equal((1d, 5d), model.TopomapColorScales.GetBounds(band));

        model.Apply(Ready(5) with { RunId = "session-2" }, 5);
        Assert.Null(model.TopomapColorScales.GetBounds(band));
    }

    internal static WindowPreviewResponse Ready(double end, double alpha = 0.6)
    {
        var channels = Enumerable.Range(1, 21).Select(i => $"CH{i}").ToArray();
        string[] names = ["delta", "theta", "alpha", "beta", "gamma"];
        double[] shares = [0.1, 0.1, alpha, 0.15, 0.65 - alpha];
        var arrays = names.Select((name, index) => (name, values: JsonSerializer.SerializeToElement(
            Enumerable.Repeat(shares[index], channels.Length).ToArray())))
            .ToDictionary(item => item.name, item => item.values);
        var metadata = names.ToDictionary(name => name, _ => JsonSerializer.SerializeToElement(new { unit = "ratio" }));
        foreach (var name in names)
        {
            arrays[$"{name}_absolute_power"] = JsonSerializer.SerializeToElement(
                Enumerable.Repeat(10d, channels.Length).ToArray());
            metadata[$"{name}_absolute_power"] = JsonSerializer.SerializeToElement(new { unit = "uV^2" });
        }
        return new WindowPreviewResponse("session", "recording", (long)(end * 200), end,
            "available", [], new WindowPreviewWindow($"w-{end}", 0,
                (long)((end - 5) * 200), (long)(end * 200), "ready", "clean", []), false, null, null,
            new Dictionary<string, JsonElement>
            {
                ["time_s"] = JsonSerializer.SerializeToElement(new[] { end }),
                ["channel_index"] = JsonSerializer.SerializeToElement(Enumerable.Range(0, channels.Length).ToArray()),
            }, null,
            arrays, metadata,
            "rbp-fixture", "fixture", Evidence: JsonSerializer.SerializeToElement(new
            {
                extensions = new { channel_order = new { channels } },
            }), WindowStartSeconds: end - 5, WindowEndSeconds: end);
    }
}
