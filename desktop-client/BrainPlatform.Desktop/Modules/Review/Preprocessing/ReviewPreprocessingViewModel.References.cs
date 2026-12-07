using System.Collections.ObjectModel;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Domain;

namespace BrainPlatform.Desktop.Modules.Review.Preprocessing;

public sealed partial class ReviewPreprocessingViewModel
{
    private string selectedEcgChannel = "";
    private bool isUpdatingReferenceChoices;
    private string referenceSourceSha256 = "";
    private bool hasUnsavedChannelIdentities;
    private IReadOnlyList<string> defaultEogChannels = [];
    private string? defaultEogSource;
    private IReadOnlyList<string> defaultEcgChannels = [];

    public bool HasUnsavedChannelIdentities => hasUnsavedChannelIdentities;
    public bool AreScientificInputsBlocked => ScientificInputBlockReason() is not null;

    private string? ScientificInputBlockReason(bool forIca = false)
    {
        if (HasUnsavedChannelIdentities) return "通道身份尚未保存，请先保存身份配置。";
        if (HasReferenceSelectionConflict) return "参考冲突：同一路不能同时作为眼电和心电参考，请重新选择。";
        if (ReferenceChannels.Any(row => row.IsEog && row.PrimaryType is not (PhysiologicalPrimaryTypes.Eeg or PhysiologicalPrimaryTypes.DedicatedEog)))
            return "眼电评分请选择 EEG 代理或专用 EOG，并保存身份。";
        if (!IsRemovalIca && !forIca) return null;
        if (ReferenceChannels.Any(row => SelectedEcgChannels.Contains(row.Name) && row.PrimaryType != PhysiologicalPrimaryTypes.Ecg))
            return "心电评分必须选择专用 ECG，并保存身份。";
        if (SelectedEcgChannels.Count == 0 && ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.Ecg) > 1)
            return "检测到多路专用 ECG，请在心电评分中指定一路";
        return null;
    }

    public System.Windows.Input.ICommand SaveChannelIdentitiesCommand { get; private set; } = null!;
    public System.Windows.Input.ICommand DiscardUnsavedChannelIdentitiesCommand { get; private set; } = null!;
    private string referenceStatusText = "留空将按统一通道身份（专用 EOG > EOG 代理 > 前额回退）自动解析；勾选仅用于本次伪迹打分，不改变通道身份。";
    public ObservableCollection<ArtifactReferenceChoice> ReferenceChannels { get; } = [];
    public ObservableCollection<string> EcgChannelOptions { get; } = [""];
    public IReadOnlyList<string> SelectedEogChannels => ReferenceChannels.Where(c => c.IsEog).Select(c => c.Name).ToArray();
    public IReadOnlyList<string> SelectedEcgChannels => string.IsNullOrEmpty(selectedEcgChannel) ? [] : [selectedEcgChannel];
    public bool HasReferenceSelectionConflict => SelectedEogChannels.Intersect(SelectedEcgChannels, StringComparer.OrdinalIgnoreCase).Any();
    public bool HasUnconfirmedChannelIdentities => ReferenceChannels.Any(row => row.PrimaryType == PhysiologicalPrimaryTypes.Unconfirmed);
    public bool HasDedicatedEogChannels => ReferenceChannels.Any(row => row.PrimaryType == PhysiologicalPrimaryTypes.DedicatedEog);
    public bool HasDedicatedEcgChannels => ReferenceChannels.Any(row => row.PrimaryType == PhysiologicalPrimaryTypes.Ecg);

    public string ResolvedDefaultReferenceSummary
    {
        get
        {
            var eog = SelectedEogChannels.Count > 0
                ? $"本次指定：{string.Join(", ", SelectedEogChannels)}"
                : defaultEogChannels.Count > 0
                    ? defaultEogSource switch
                    {
                        "dedicated_eog" => $"专用 EOG：{string.Join(", ", defaultEogChannels)}",
                        "configured_eog_proxy" => $"已配置 EOG 代理：{string.Join(", ", defaultEogChannels)}",
                        _ => string.Join(", ", defaultEogChannels),
                    }
                    : AllowFrontalEogProxy ? "无显式声明（允许前额 Fp1/Fp2 兼容回退）" : "未配置眼电参考";
            var ecg = SelectedEcgChannels.Count > 0
                ? $"本次指定：{string.Join(", ", SelectedEcgChannels)}"
                : defaultEcgChannels.Count > 0
                    ? $"专用 ECG：{string.Join(", ", defaultEcgChannels)}"
                    : "无专用 ECG";
            return $"默认参考解析 · EOG：{eog} ｜ ECG：{ecg}";
        }
    }

    public string ChannelIdentitySummaryText
    {
        get
        {
            if (ReferenceChannels.Count == 0) return "尚未读取录音通道";
            var eeg = ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.Eeg);
            var proxies = ReferenceChannels.Count(row => row.UseAsEogProxy);
            var eog = ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.DedicatedEog);
            var ecg = ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.Ecg);
            var emg = ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.Emg);
            var unconfirmed = ReferenceChannels.Count(row => row.PrimaryType == PhysiologicalPrimaryTypes.Unconfirmed);
            var summary = $"EEG {eeg} 路" +
                          (proxies > 0 ? $"（含 EOG 代理 {proxies}）" : "") +
                          $" · 专用 EOG {eog} 路 · 专用 ECG {ecg} 路" +
                          (emg > 0 ? $" · 专用 EMG {emg} 路" : "");
            if (unconfirmed > 0) return $"{summary} · 待确认 {unconfirmed} 路";
            return eog == 0 && ecg == 0 && emg == 0 && proxies == 0 ? $"{summary}（常规脑电帽无需修改）" : summary;
        }
    }

    public string EcgSelectorHintText => !IsRemovalIca
        ? "仅在启用 Infomax ICA 时生效"
        : !HasDedicatedEcgChannels
            ? "当前录音未标记专用 ECG；若接有外置心电电极，请在上方「配置通道身份…」中标记并保存"
            : "留空为自动匹配已标记的专用 ECG；有多路专用 ECG 时请指定一路";

    public string ReferenceStatusText { get => referenceStatusText; private set => SetProperty(ref referenceStatusText, value); }

    public string SelectedEcgChannel
    {
        get => selectedEcgChannel;
        set
        {
            if (isUpdatingReferenceChoices) return;
            value ??= "";
            if (!string.IsNullOrEmpty(value) && !EcgChannelOptions.Contains(value))
                throw new ArgumentException("心电参考不在当前录音通道中。");
            if (!SetProperty(ref selectedEcgChannel, value)) return;
            ReferenceSelectionChanged();
        }
    }

    public async Task LoadReferenceChannelsAsync()
    {
        var operation = BeginInspection();
        try
        {
            var (id, _, _) = await ensureBackendRecordingAsync(operation.Token);
            var response = await RequireClient().GetArtifactReferenceChannelsAsync(id, operation.Token);
            EnsureInspectionCurrent(operation);
            if (HasUnsavedChannelIdentities) return;
            ApplyReferenceCatalogue(response);
        }
        catch (OperationCanceledException) { }
        catch (Exception) when (operation.Token.IsCancellationRequested) { }
        catch (Exception ex) { ReferenceStatusText = $"辅助通道读取失败：{ex.Message}"; }
        finally { EndInspection(operation); }
    }

    private void ApplyReferenceCatalogue(ArtifactReferenceCatalogue response)
    {
        referenceSourceSha256 = response.SourceSha256;
        defaultEogChannels = response.DefaultEogChannels?.ToArray() ?? [];
        defaultEogSource = response.DefaultEogSource;
        defaultEcgChannels = response.DefaultEcgChannels?.ToArray() ?? [];
        var chosen = SelectedEogChannels.ToHashSet(StringComparer.OrdinalIgnoreCase);
        var ecg = selectedEcgChannel;
        isUpdatingReferenceChoices = true;
        try
        {
            ReferenceChannels.Clear();
            var options = response.Channels.Select(channel => channel.Name).Prepend("").ToArray();
            for (var i = EcgChannelOptions.Count - 1; i >= 0; i--)
                if (!options.Contains(EcgChannelOptions[i])) EcgChannelOptions.RemoveAt(i);
            for (var i = 0; i < options.Length; i++)
            {
                var existing = EcgChannelOptions.IndexOf(options[i]);
                if (existing < 0) EcgChannelOptions.Insert(i, options[i]);
                else if (existing != i) EcgChannelOptions.Move(existing, i);
            }
            foreach (var channel in response.Channels)
            {
                var isProxy = channel.SecondaryUses?.Contains(PhysiologicalSecondaryUses.EogProxy, StringComparer.OrdinalIgnoreCase) == true;
                ReferenceChannels.Add(new ArtifactReferenceChoice(
                    channel.Name,
                    ReferenceSelectionChanged,
                    chosen.Contains(channel.Name),
                    channel.PrimaryType,
                    ChannelIdentityChanged,
                    channel.Site,
                    isProxy,
                    channel.SourceColumn,
                    channel.SourceKey,
                    channel.IdentitySource));
            }
            selectedEcgChannel = EcgChannelOptions.Contains(ecg) ? ecg : "";
        }
        finally { isUpdatingReferenceChoices = false; }
        RaisePropertyChanged(nameof(SelectedEcgChannel));
        UpdateReferenceValidationState();
        if (!chosen.SetEquals(SelectedEogChannels) || ecg != selectedEcgChannel) ReferenceSelectionChanged();
    }

    private void ReferenceSelectionChanged()
    {
        InvalidateIcaFingerprint("辅助通道已变更，需重新审查 ICA 成分");
        InvalidateArtifactInspection();
        RaisePropertyChanged(nameof(ResolvedDefaultReferenceSummary));
        NotifyConfigAndVisuals();
    }

    private void UpdateReferenceValidationState()
    {
        RaisePropertyChanged(nameof(HasReferenceSelectionConflict));
        RaisePropertyChanged(nameof(AreScientificInputsBlocked));
        RaisePropertyChanged(nameof(HasUnconfirmedChannelIdentities));
        RaisePropertyChanged(nameof(HasDedicatedEogChannels));
        RaisePropertyChanged(nameof(HasDedicatedEcgChannels));
        RaisePropertyChanged(nameof(IsEogRegressionMissingDedicatedEog));
        RaisePropertyChanged(nameof(ChannelIdentitySummaryText));
        RaisePropertyChanged(nameof(EcgSelectorHintText));
        RaisePropertyChanged(nameof(ResolvedDefaultReferenceSummary));
        var reason = ScientificInputBlockReason();
        ReferenceStatusText = reason ??
            $"眼电评分：{string.Join(", ", SelectedEogChannels.DefaultIfEmpty("按统一身份解析"))} · 心电评分：{string.Join(", ", SelectedEcgChannels.DefaultIfEmpty("自动识别"))}";
        if (reason is not null)
        {
            StatusMessage = reason;
            if (IsOverlayCompareEnabled) OverlayStatusText = reason;
        }
    }

    private void ValidateReferenceSelection(bool forIca = false)
    {
        if (ScientificInputBlockReason(forIca) is { } error) throw new InvalidOperationException(error);
    }

    private void ResetReferenceChannels()
    {
        isUpdatingReferenceChoices = true;
        try
        {
            ReferenceChannels.Clear();
            EcgChannelOptions.Clear();
            EcgChannelOptions.Add("");
            selectedEcgChannel = "";
            hasUnsavedChannelIdentities = false;
            referenceSourceSha256 = "";
            defaultEogChannels = [];
            defaultEogSource = null;
            defaultEcgChannels = [];
        }
        finally { isUpdatingReferenceChoices = false; }
        RaisePropertyChanged(nameof(SelectedEcgChannel));
        RaisePropertyChanged(nameof(HasReferenceSelectionConflict));
        RaisePropertyChanged(nameof(HasUnsavedChannelIdentities));
        RaisePropertyChanged(nameof(AreScientificInputsBlocked));
        RaisePropertyChanged(nameof(HasUnconfirmedChannelIdentities));
        RaisePropertyChanged(nameof(HasDedicatedEogChannels));
        RaisePropertyChanged(nameof(HasDedicatedEcgChannels));
        RaisePropertyChanged(nameof(IsEogRegressionMissingDedicatedEog));
        RaisePropertyChanged(nameof(ChannelIdentitySummaryText));
        RaisePropertyChanged(nameof(EcgSelectorHintText));
        RaisePropertyChanged(nameof(ResolvedDefaultReferenceSummary));
    }

    private void ChannelIdentityChanged()
    {
        hasUnsavedChannelIdentities = true;
        RaisePropertyChanged(nameof(HasUnsavedChannelIdentities));
        RaisePropertyChanged(nameof(AreScientificInputsBlocked));
        ReferenceSelectionChanged();
    }

    public async Task DiscardUnsavedChannelIdentitiesAsync()
    {
        if (!HasUnsavedChannelIdentities) return;
        hasUnsavedChannelIdentities = false;
        RaisePropertyChanged(nameof(HasUnsavedChannelIdentities));
        await LoadReferenceChannelsAsync();
    }

    public async Task SaveChannelIdentitiesAsync()
    {
        if (!HasUnsavedChannelIdentities) return;
        var operation = BeginInspection();
        try
        {
            var (id, _, _) = await ensureBackendRecordingAsync(operation.Token);
            var update = new ChannelIdentityUpdate(referenceSourceSha256, ReferenceChannels
                .Select(row => new ChannelIdentitySelection(
                    row.Name,
                    row.PrimaryType,
                    string.IsNullOrWhiteSpace(row.Site) ? null : row.Site,
                    row.UseAsEogProxy ? [PhysiologicalSecondaryUses.EogProxy] : [],
                    row.SourceColumn))
                .ToArray());
            var response = await RequireClient().SaveChannelIdentitiesAsync(id, update, operation.Token);
            EnsureInspectionCurrent(operation);
            hasUnsavedChannelIdentities = false;
            ApplyReferenceCatalogue(response);
            RaisePropertyChanged(nameof(HasUnsavedChannelIdentities));
            RaisePropertyChanged(nameof(AreScientificInputsBlocked));
            ReferenceSelectionChanged();
            if (!AreScientificInputsBlocked)
                ReferenceStatusText = "通道身份已保存到当前录音；EEG 与兼任代理保留脑电身份，专用 EOG/ECG/EMG 移出 EEG 指标。";
        }
        catch (OperationCanceledException) { }
        catch (Exception ex) { ReferenceStatusText = $"身份保存失败：{ex.Message}"; }
        finally { EndInspection(operation); }
    }
}
