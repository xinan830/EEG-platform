using BrainPlatform.Desktop.Infrastructure.Diagnostics;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record ReviewDisplaySamplingOption(int RateHz, string Label);

public sealed partial class RecordingReviewViewModel
{
    private static readonly int[] LowerDisplayRatesHz = [125, 250, 500];
    private IReadOnlyList<ReviewDisplaySamplingOption>? displaySamplingOptions;

    public IReadOnlyList<ReviewDisplaySamplingOption> DisplaySamplingOptions => displaySamplingOptions ??=
        [new(samplingRateHz, $"关闭 · {samplingRateHz} Hz"),
            .. LowerDisplayRatesHz.Where(rate => rate < samplingRateHz).Select(rate => new ReviewDisplaySamplingOption(rate, $"{rate} Hz"))];

    public int SelectedDisplaySamplingRateHz
    {
        get => session.DisplaySamplingRateHz;
        set
        {
            if (isDisposing || value == session.DisplaySamplingRateHz ||
                !DisplaySamplingOptions.Any(option => option.RateHz == value)) return;
            _ = ApplyDisplaySamplingRateAsync(value);
        }
    }

    internal async Task ApplyDisplaySamplingRateAsync(int rateHz)
    {
        InvalidatePreviewTarget();
        try
        {
            var load = session.SetDisplaySamplingRateAsync(rateHz, ViewportStartSeconds, playback.PositionSeconds);
            RaisePropertyChanged(nameof(SelectedDisplaySamplingRateHz));
            await load;
        }
        catch (ObjectDisposedException) when (isDisposing) { }
        catch (Exception exception)
        {
            DesktopLog.Error($"review_display_sampling_failed recording_id={reviewReader.Manifest.SessionId:N} rate_hz={rateHz}", exception);
            notifications?.PublishError("显示采样率切换失败，请重新选择。");
        }
    }
}
