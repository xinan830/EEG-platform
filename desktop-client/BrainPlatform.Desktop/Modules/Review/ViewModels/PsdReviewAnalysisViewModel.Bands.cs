namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class PsdReviewAnalysisViewModel
{
    public (double Low, double High) SpectrumRange => IsCustomBand ? (CustomBand.Low, CustomBand.High) : (0, 50);
    public ReviewBandRange CustomBand { get; } = new();
    public PsdReviewAnalysisViewModel() => CustomBand.Applied += () =>
    {
        RaisePropertyChanged(nameof(SelectedTopomapBandId));
        RaisePropertyChanged(nameof(SpectrumRange));
        RaisePropertyChanged(nameof(SelectedTopomapFieldId));
        RaisePropertyChanged(nameof(SelectedTopomapFieldIds));
        RaisePropertyChanged(nameof(TopomapField));
    };
    public bool IsCustomBand => SelectedTopomapBandId == "custom";
    public bool FilterSpectrum
    {
        get => IsCustomBand;
        set { if (value != IsCustomBand) SelectedTopomapBandId = value ? "custom" : ""; }
    }
    public IReadOnlyList<PsdTopomapBandOption> TopomapBandOptions { get; } =
    [
        new("", "全部频段"),
        new("delta", "Delta 波"),
        new("theta", "Theta 波"),
        new("alpha", "Alpha 波"),
        new("beta", "Beta 波"),
        new("gamma", "Gamma 波"),
        new("custom", "自定义频段"),
    ];
    public string SelectedTopomapBandId
    {
        get => selectedTopomapBandId;
        set
        {
            if (!TopomapBandOptions.Any(option => option.Id == value)) return;
            if (!SetProperty(ref selectedTopomapBandId, value)) return;
            RaisePropertyChanged(nameof(IsCustomBand));
            RaisePropertyChanged(nameof(FilterSpectrum));
            RaisePropertyChanged(nameof(SpectrumRange));
            RaisePropertyChanged(nameof(SelectedTopomapFieldId));
            RaisePropertyChanged(nameof(SelectedTopomapFieldIds));
            RaisePropertyChanged(nameof(IsAllTopomapBandsSelected));
            RaisePropertyChanged(nameof(TopomapField));
        }
    }
}
