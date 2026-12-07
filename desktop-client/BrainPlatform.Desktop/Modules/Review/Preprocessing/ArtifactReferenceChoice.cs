using BrainPlatform.Desktop.Modules.Channels.Domain;
using BrainPlatform.Desktop.Modules.Channels.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Preprocessing;

public sealed class ArtifactReferenceChoice : ObservableObject
{
    private static readonly PhysiologicalIdentityOption[] DefaultPrimaryOptions =
    {
        new(PhysiologicalPrimaryTypes.Eeg, "EEG 脑电（参与脑电分析，可兼任 EOG 代理）"),
        new(PhysiologicalPrimaryTypes.DedicatedEog, "专用 EOG 眼电（独立眼电，移出 EEG）"),
        new(PhysiologicalPrimaryTypes.Ecg, "专用 ECG 心电（独立心电，移出 EEG）"),
        new(PhysiologicalPrimaryTypes.Emg, "专用 EMG 肌电（独立肌电，移出 EEG）"),
        new(PhysiologicalPrimaryTypes.Unconfirmed, "待确认（暂不参与 EEG）"),
    };

    private static readonly PhysiologicalIdentityOption[] EogSiteOptions =
    {
        new(string.Empty, "未指定部位"),
        new(PhysiologicalSites.LeftEye, "左眼 (left_eye)"),
        new(PhysiologicalSites.RightEye, "右眼 (right_eye)"),
    };

    private static readonly PhysiologicalIdentityOption[] EmgSiteOptions =
    {
        new(string.Empty, "未指定部位"),
        new(PhysiologicalSites.Chin, "下巴 (chin)"),
        new(PhysiologicalSites.LimbLeft, "左腿 (limb_left)"),
        new(PhysiologicalSites.LimbRight, "右腿 (limb_right)"),
    };

    private static readonly PhysiologicalIdentityOption[] EmptySiteOptions =
    {
        new(string.Empty, "无"),
    };

    private bool isEog;
    private string primaryType;
    private string site;
    private bool useAsEogProxy;
    private string identitySource;
    private readonly Action? identityChanged;
    private readonly Action changed;

    public ArtifactReferenceChoice(
        string name,
        Action changed,
        bool isEog = false,
        string primaryType = PhysiologicalPrimaryTypes.Unconfirmed,
        Action? identityChanged = null,
        string? site = null,
        bool useAsEogProxy = false,
        int sourceColumn = 0,
        string sourceKey = "",
        string identitySource = "unconfirmed")
    {
        Name = name;
        this.changed = changed;
        this.isEog = isEog;
        var norm = (primaryType ?? string.Empty).Trim().ToLowerInvariant();
        this.primaryType = norm == "eog" ? PhysiologicalPrimaryTypes.DedicatedEog : norm;
        if (!DefaultPrimaryOptions.Any(o => o.Value == this.primaryType))
            this.primaryType = PhysiologicalPrimaryTypes.Unconfirmed;
        this.site = string.IsNullOrWhiteSpace(site) ? string.Empty : site.Trim().ToLowerInvariant();
        this.useAsEogProxy = this.primaryType == PhysiologicalPrimaryTypes.Eeg && useAsEogProxy;
        SourceColumn = sourceColumn;
        SourceKey = sourceKey;
        this.identitySource = identitySource;
        this.identityChanged = identityChanged;
    }

    public string Name { get; }
    public int SourceColumn { get; }
    public string SourceKey { get; }
    public string SourceIndexLabel => $"#{SourceColumn}";
    public IReadOnlyList<PhysiologicalIdentityOption> PrimaryTypeOptions => DefaultPrimaryOptions;

    public string IdentitySource
    {
        get => identitySource;
        internal set
        {
            if (SetProperty(ref identitySource, value))
                RaisePropertyChanged(nameof(IdentitySourceLabel));
        }
    }

    public string IdentitySourceLabel => IdentitySource switch
    {
        "user_confirmed" => "录音修正",
        "acquisition_snapshot" => "采集快照",
        "recorded_metadata" => "源文件元数据",
        _ => "待确认",
    };

    public string PrimaryType
    {
        get => primaryType;
        set
        {
            var normalized = (value ?? string.Empty).Trim().ToLowerInvariant();
            if (normalized == "eog") normalized = PhysiologicalPrimaryTypes.DedicatedEog;
            if (!DefaultPrimaryOptions.Any(opt => opt.Value == normalized))
                throw new ArgumentException("无效通道身份。");
            if (!SetProperty(ref primaryType, normalized)) return;
            if (normalized != PhysiologicalPrimaryTypes.Eeg && useAsEogProxy)
            {
                useAsEogProxy = false;
                RaisePropertyChanged(nameof(UseAsEogProxy));
            }
            if (normalized is not (PhysiologicalPrimaryTypes.DedicatedEog or PhysiologicalPrimaryTypes.Emg))
            {
                if (!string.IsNullOrEmpty(site))
                {
                    site = string.Empty;
                    RaisePropertyChanged(nameof(Site));
                }
            }
            else if (!SiteOptions.Any(opt => opt.Value == site))
            {
                site = string.Empty;
                RaisePropertyChanged(nameof(Site));
            }
            RaisePropertyChanged(nameof(Identity));
            RaisePropertyChanged(nameof(SiteOptions));
            RaisePropertyChanged(nameof(CanSelectSite));
            RaisePropertyChanged(nameof(CanUseAsEogProxy));
            RaisePropertyChanged(nameof(ShortIdentityBadge));
            RaisePropertyChanged(nameof(HasNonEegBadge));
            identityChanged?.Invoke();
        }
    }

    public string Identity
    {
        get => PrimaryType;
        set => PrimaryType = value;
    }

    public string Site
    {
        get => site;
        set
        {
            var normalized = value ?? string.Empty;
            if (!SetProperty(ref site, normalized)) return;
            RaisePropertyChanged(nameof(ShortIdentityBadge));
            identityChanged?.Invoke();
        }
    }

    public bool UseAsEogProxy
    {
        get => useAsEogProxy;
        set
        {
            var target = CanUseAsEogProxy && value;
            if (!SetProperty(ref useAsEogProxy, target)) return;
            RaisePropertyChanged(nameof(ShortIdentityBadge));
            RaisePropertyChanged(nameof(HasNonEegBadge));
            identityChanged?.Invoke();
        }
    }

    public IReadOnlyList<PhysiologicalIdentityOption> SiteOptions => PrimaryType switch
    {
        PhysiologicalPrimaryTypes.DedicatedEog => EogSiteOptions,
        PhysiologicalPrimaryTypes.Emg => EmgSiteOptions,
        _ => EmptySiteOptions,
    };

    public bool CanSelectSite =>
        PrimaryType is PhysiologicalPrimaryTypes.DedicatedEog or PhysiologicalPrimaryTypes.Emg;

    public bool CanUseAsEogProxy => PrimaryType == PhysiologicalPrimaryTypes.Eeg;

    public string ShortIdentityBadge => (PrimaryType, Site, UseAsEogProxy) switch
    {
        (PhysiologicalPrimaryTypes.Eeg, _, true) => "EOG代理",
        (PhysiologicalPrimaryTypes.DedicatedEog, PhysiologicalSites.LeftEye, _) => "专用EOG·左",
        (PhysiologicalPrimaryTypes.DedicatedEog, PhysiologicalSites.RightEye, _) => "专用EOG·右",
        (PhysiologicalPrimaryTypes.DedicatedEog, _, _) => "专用EOG",
        (PhysiologicalPrimaryTypes.Ecg, _, _) => "专用ECG",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.Chin, _) => "EMG·下巴",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.LimbLeft, _) => "EMG·左腿",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.LimbRight, _) => "EMG·右腿",
        (PhysiologicalPrimaryTypes.Emg, _, _) => "专用EMG",
        (PhysiologicalPrimaryTypes.Unconfirmed, _, _) => "待确认",
        _ => "",
    };

    public bool HasNonEegBadge => PrimaryType != PhysiologicalPrimaryTypes.Eeg || UseAsEogProxy;

    public bool IsEog
    {
        get => isEog;
        set { if (SetProperty(ref isEog, value)) changed(); }
    }
}
