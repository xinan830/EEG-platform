namespace BrainPlatform.Desktop.Modules.Channels.ViewModels;

using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Channels.Domain;

public sealed record PhysiologicalIdentityOption(string Value, string Label);

public sealed class ChannelConfigurationDraftRow : ObservableObject
{
    private static readonly PhysiologicalIdentityOption[] DefaultPrimaryOptions =
    {
        new(PhysiologicalPrimaryTypes.Eeg, "EEG 脑电"),
        new(PhysiologicalPrimaryTypes.DedicatedEog, "专用 EOG 眼电"),
        new(PhysiologicalPrimaryTypes.Ecg, "专用 ECG 心电"),
        new(PhysiologicalPrimaryTypes.Emg, "专用 EMG 肌电"),
        new(PhysiologicalPrimaryTypes.Unconfirmed, "待确认"),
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

    private string electrodeLabel;
    private bool isEnabled;
    private int displayOrder;
    private ElectrodeLocationSnapshot? electrodeLocation;
    private ElectrodeLocationSnapshot? templateElectrodeLocation;
    private ElectrodeMapPosition? manualMapPosition;
    private long electrodeLabelRevision;
    private string physiologicalPrimaryType;
    private string physiologicalSite;
    private bool useAsEogProxy;

    public ChannelConfigurationDraftRow(
        int nativeChannelIndex,
        string role,
        string deviceUnit,
        string displayUnit,
        string electrodeLabel,
        bool isEnabled,
        int displayOrder,
        bool isEegInput,
        ElectrodeLocationSnapshot? electrodeLocation = null,
        ElectrodeMapPosition? manualMapPosition = null,
        PhysiologicalChannelIdentity? physiologicalIdentity = null)
    {
        NativeChannelIndex = nativeChannelIndex;
        Role = role;
        DeviceUnit = deviceUnit;
        DisplayUnit = displayUnit;
        this.electrodeLabel = electrodeLabel;
        this.isEnabled = isEnabled;
        this.displayOrder = displayOrder;
        IsEegInput = isEegInput;
        this.electrodeLocation = electrodeLocation;
        templateElectrodeLocation = electrodeLocation;
        this.manualMapPosition = manualMapPosition;
        var effective = physiologicalIdentity ?? PhysiologicalChannelIdentity.DefaultEeg;
        physiologicalPrimaryType = effective.PrimaryType;
        physiologicalSite = effective.Site ?? string.Empty;
        useAsEogProxy = effective.IsEogProxy;
    }

    public int NativeChannelIndex { get; }
    public string Role { get; }
    public string DeviceUnit { get; }
    public string DisplayUnit { get; }
    public bool IsEegInput { get; }
    public bool CanEdit => IsEegInput;
    public long ElectrodeLabelRevision => electrodeLabelRevision;
    public IReadOnlyList<PhysiologicalIdentityOption> PrimaryTypeOptions => DefaultPrimaryOptions;

    public string PhysiologicalPrimaryType
    {
        get => physiologicalPrimaryType;
        set
        {
            var normalized = string.IsNullOrWhiteSpace(value) ? PhysiologicalPrimaryTypes.Eeg : value.Trim().ToLowerInvariant();
            if (!SetProperty(ref physiologicalPrimaryType, normalized)) return;
            if (normalized != PhysiologicalPrimaryTypes.Eeg && useAsEogProxy)
            {
                useAsEogProxy = false;
                RaisePropertyChanged(nameof(UseAsEogProxy));
            }
            if (normalized is not (PhysiologicalPrimaryTypes.DedicatedEog or PhysiologicalPrimaryTypes.Emg))
            {
                if (!string.IsNullOrEmpty(physiologicalSite))
                {
                    physiologicalSite = string.Empty;
                    RaisePropertyChanged(nameof(PhysiologicalSite));
                }
            }
            else if (!SiteOptions.Any(opt => opt.Value == physiologicalSite))
            {
                physiologicalSite = string.Empty;
                RaisePropertyChanged(nameof(PhysiologicalSite));
            }
            if (normalized != PhysiologicalPrimaryTypes.Eeg)
            {
                templateElectrodeLocation = null;
                ElectrodeLocation = null;
                ManualMapPosition = null;
            }
            RaisePropertyChanged(nameof(SiteOptions));
            RaisePropertyChanged(nameof(CanSelectSite));
            RaisePropertyChanged(nameof(CanUseAsEogProxy));
            RaisePropertyChanged(nameof(PhysiologicalIdentitySummary));
        }
    }

    public string PhysiologicalSite
    {
        get => physiologicalSite;
        set
        {
            var normalized = value ?? string.Empty;
            if (SetProperty(ref physiologicalSite, normalized))
            {
                RaisePropertyChanged(nameof(PhysiologicalIdentitySummary));
            }
        }
    }

    public bool UseAsEogProxy
    {
        get => useAsEogProxy;
        set
        {
            var target = CanUseAsEogProxy && value;
            if (SetProperty(ref useAsEogProxy, target))
            {
                RaisePropertyChanged(nameof(PhysiologicalIdentitySummary));
            }
        }
    }

    public IReadOnlyList<PhysiologicalIdentityOption> SiteOptions => PhysiologicalPrimaryType switch
    {
        PhysiologicalPrimaryTypes.DedicatedEog => EogSiteOptions,
        PhysiologicalPrimaryTypes.Emg => EmgSiteOptions,
        _ => EmptySiteOptions,
    };

    public bool CanSelectSite =>
        IsEegInput && PhysiologicalPrimaryType is PhysiologicalPrimaryTypes.DedicatedEog or PhysiologicalPrimaryTypes.Emg;

    public bool CanUseAsEogProxy =>
        IsEegInput && PhysiologicalPrimaryType == PhysiologicalPrimaryTypes.Eeg;

    public string PhysiologicalIdentitySummary =>
        PhysiologicalChannelIdentity.Create(PhysiologicalPrimaryType, PhysiologicalSite, UseAsEogProxy).FormatDisplaySummary();

    public PhysiologicalChannelIdentity? BuildPhysiologicalIdentity()
    {
        if (!IsEegInput) return null;
        var built = PhysiologicalChannelIdentity.Create(PhysiologicalPrimaryType, PhysiologicalSite, UseAsEogProxy);
        return built.IsDefaultEeg ? null : built;
    }

    public ElectrodeLocationSnapshot? ElectrodeLocation
    {
        get => electrodeLocation;
        private set
        {
            if (SetProperty(ref electrodeLocation, value))
            {
                RaisePropertyChanged(nameof(LocationText));
            }
        }
    }

    public string LocationText => ManualMapPosition is not null
        ? "手动示意位置"
        : ElectrodeLocation is { } location
            ? $"{location.CanonicalSite} · 标准模板"
            : "不可用 / 未解析";

    public ElectrodeMapPosition? ManualMapPosition
    {
        get => manualMapPosition;
        private set
        {
            if (SetProperty(ref manualMapPosition, value))
            {
                RaisePropertyChanged(nameof(LocationText));
            }
        }
    }

    public void SetManualMapPosition(ElectrodeMapPosition? position) => ManualMapPosition = position;

    public void SetElectrodeLocation(ElectrodeLocationSnapshot? location)
    {
        templateElectrodeLocation = location;
        ElectrodeLocation = location;
    }

    /// <summary>Restores the immutable standard-template position and removes the diagram override.</summary>
    public void ResetToTemplatePosition()
    {
        ElectrodeLocation = templateElectrodeLocation;
        ManualMapPosition = null;
    }

    public string ConfigurationStatus => IsEnabled ? "已显示" : "未显示";

    public string ElectrodeLabel
    {
        get => electrodeLabel;
        set
        {
            if (SetProperty(ref electrodeLabel, value))
            {
                electrodeLabelRevision++;
                RaisePropertyChanged(nameof(ElectrodeLabelRevision));
                templateElectrodeLocation = null;
                ElectrodeLocation = null;
                ManualMapPosition = null;
            }
        }
    }

    public bool IsEnabled
    {
        get => isEnabled;
        set
        {
            if (SetProperty(ref isEnabled, value))
            {
                RaisePropertyChanged(nameof(ConfigurationStatus));
            }
        }
    }

    public int DisplayOrder
    {
        get => displayOrder;
        set => SetProperty(ref displayOrder, Math.Max(0, value));
    }
}
