using System.Globalization;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed class ReviewBandRange : ObservableObject
{
    private string error = "";
    public string LowText { get; set; } = "1";
    public string HighText { get; set; } = "40";
    public double Low { get; private set; } = 1;
    public double High { get; private set; } = 40;
    public string Id => FormattableString.Invariant($"custom_{Low:R}_{High:R}");
    public string Caption => $"已应用 {Low}–{High} Hz";
    public string Error { get => error; private set => SetProperty(ref error, value); }
    public ICommand ApplyCommand { get; }
    internal event Action? Applied;

    public ReviewBandRange() => ApplyCommand = new RelayCommand(Apply);

    internal static bool Valid(double low, double high) => 1 <= low && low < high && high <= 50;

    internal void Restore(double low, double high)
    {
        if (!Valid(low, high)) throw new InvalidOperationException("自定义频段超出 1–50 Hz 或边界无效。");
        LowText = low.ToString("R", CultureInfo.InvariantCulture);
        HighText = high.ToString("R", CultureInfo.InvariantCulture);
        RaisePropertyChanged(nameof(LowText));
        RaisePropertyChanged(nameof(HighText));
        Apply();
    }

    private void Apply()
    {
        if (!double.TryParse(LowText.Trim(), NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var low)
            || !double.TryParse(HighText.Trim(), NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var high)
            || !Valid(low, high))
        {
            Error = "请输入 1 ≤ 下限 < 上限 ≤ 50 Hz 的范围";
            return;
        }
        Error = "";
        if (Low == low && High == high) return;
        Low = low;
        High = high;
        RaisePropertyChanged(nameof(Caption));
        Applied?.Invoke();
    }
}
