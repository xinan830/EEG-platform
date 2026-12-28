using System.Collections.ObjectModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Settings.Services;

namespace BrainPlatform.Desktop.Modules.Settings.ViewModels;

public sealed class CacheMaintenanceViewModel : ObservableObject
{
    private readonly CacheMaintenanceService? service;
    private readonly Func<Task<CacheClearResult>>? legacyClear;
    private bool isClearing;
    private bool isLoading;
    private bool isBackendBusy;
    private bool hasScanned;
    private bool hasClearedOnce;
    private string statusText = "清理后再次打开数据时，缓存会自动生成。";
    private string entrySummaryText = "按类别查看并清理回放、动态窗口与内存缓存";
    private string? warningText;
    private string protectedItemsText = "原始 EEG 录音 · 人工 ICA 决定 · 历史分析结果 · 项目与报告";
    private long totalDiskBytes;
    private int totalDiskFiles;
    private long totalMemoryBytes;
    private int totalMemoryItems;
    private long selectedBytes;
    private int selectedCount;
    private double selectedRatio;

    public CacheMaintenanceViewModel(Func<Task<CacheClearResult>> clear)
    {
        legacyClear = clear ?? throw new ArgumentNullException(nameof(clear));
        InitializeCollections(CacheCategoryItemViewModel.BuildDefaultSnapshots());
        RefreshCommand = new AsyncRelayCommand(RefreshAsync, ReportError);
        ClearCommand = new AsyncRelayCommand(ClearAsync, ReportError);
        ClearSelectedCommand = new AsyncRelayCommand(ClearSelectedAsync, ReportError);
        SelectRecommendedCommand = new RelayCommand(SelectRecommended);
        SelectAllCommand = new RelayCommand(SelectAll);
        ClearSelectionCommand = new RelayCommand(ClearSelection);
        RecalculateSelectionSummary();
    }

    public CacheMaintenanceViewModel(CacheMaintenanceService service)
    {
        this.service = service ?? throw new ArgumentNullException(nameof(service));
        InitializeCollections(CacheCategoryItemViewModel.BuildDefaultSnapshots());
        RefreshCommand = new AsyncRelayCommand(RefreshAsync, ReportError);
        ClearCommand = new AsyncRelayCommand(ClearAsync, ReportError);
        ClearSelectedCommand = new AsyncRelayCommand(ClearSelectedAsync, ReportError);
        SelectRecommendedCommand = new RelayCommand(SelectRecommended);
        SelectAllCommand = new RelayCommand(SelectAll);
        ClearSelectionCommand = new RelayCommand(ClearSelection);
        RecalculateSelectionSummary();
    }

    public ObservableCollection<CacheCategoryItemViewModel> AllCategories { get; } = [];
    public ObservableCollection<CacheCategoryItemViewModel> LocalCategories { get; } = [];
    public ObservableCollection<CacheCategoryItemViewModel> BackendCategories { get; } = [];
    public ObservableCollection<CacheCategoryItemViewModel> LogCategories { get; } = [];
    public ObservableCollection<CacheCategoryItemViewModel> ReuseCategories { get; } = [];

    public ICommand RefreshCommand { get; }
    public ICommand ClearCommand { get; }
    public ICommand ClearSelectedCommand { get; }
    public ICommand SelectRecommendedCommand { get; }
    public ICommand SelectAllCommand { get; }
    public ICommand ClearSelectionCommand { get; }

    public bool IsClearing
    {
        get => isClearing;
        private set
        {
            if (SetProperty(ref isClearing, value))
            {
                RaisePropertyChanged(nameof(ButtonText));
                RaisePropertyChanged(nameof(IsBusy));
                RaisePropertyChanged(nameof(CanClearSelected));
                RaiseStatusVisuals();
            }
        }
    }

    public bool IsLoading
    {
        get => isLoading;
        private set
        {
            if (SetProperty(ref isLoading, value))
            {
                RaisePropertyChanged(nameof(IsBusy));
                RaisePropertyChanged(nameof(CanClearSelected));
                RaiseStatusVisuals();
            }
        }
    }

    public bool IsBackendBusy
    {
        get => isBackendBusy;
        private set
        {
            if (SetProperty(ref isBackendBusy, value))
            {
                RaisePropertyChanged(nameof(CanClearSelected));
                RaiseStatusVisuals();
            }
        }
    }

    public bool IsBusy => IsClearing || IsLoading;
    public bool HasSelection => selectedCount > 0;
    public bool CanClearSelected => !IsBusy && !IsBackendBusy && HasSelection;

    public string ButtonText => IsClearing ? "正在清理…" : "清除缓存";
    public string ClearSelectedButtonText => IsClearing ? "正在清理…" : "清理已选项目";

    public string StatusBadgeText => IsClearing
        ? "清理中"
        : IsLoading
            ? "扫描中"
            : IsBackendBusy
                ? "后台忙碌"
                : !string.IsNullOrWhiteSpace(warningText)
                    ? "仅本地可用"
                    : "可安全清理";

    public string StatusDotColor => IsBusy ? "#2563EB" : IsBackendBusy || !string.IsNullOrWhiteSpace(warningText) ? "#D97706" : "#10B981";
    public string StatusBadgeBackground => IsBusy ? "#EFF6FF" : IsBackendBusy || !string.IsNullOrWhiteSpace(warningText) ? "#FFFBEB" : "#ECFDF5";
    public string StatusBadgeBorder => IsBusy ? "#BFDBFE" : IsBackendBusy || !string.IsNullOrWhiteSpace(warningText) ? "#FDE68A" : "#A7F3D0";
    public string StatusBadgeForeground => IsBusy ? "#1D4ED8" : IsBackendBusy || !string.IsNullOrWhiteSpace(warningText) ? "#B45309" : "#047857";

    public double SelectedRatio => selectedRatio;

    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string EntrySummaryText { get => entrySummaryText; private set => SetProperty(ref entrySummaryText, value); }
    public string? WarningText
    {
        get => warningText;
        private set
        {
            if (SetProperty(ref warningText, value))
                RaiseStatusVisuals();
        }
    }
    public string ProtectedItemsText { get => protectedItemsText; private set => SetProperty(ref protectedItemsText, value); }

    public string TotalDiskSizeText => FormatBytes(totalDiskBytes);
    public string TotalDiskFilesText => $"{totalDiskFiles} 个可重建文件";
    public string TotalMemorySizeText => FormatBytes(totalMemoryBytes);
    public string TotalMemoryItemsText => $"{totalMemoryItems} 项分析缓存对象";
    public string SelectedEstimateSizeText => FormatBytes(selectedBytes);
    public string SelectedSummaryText => selectedCount == 0
        ? "未选择任何项目"
        : $"已选 {selectedCount} 类项目";

    public async Task RefreshAsync()
    {
        if (service is null || IsBusy) return;
        IsLoading = true;
        WarningText = null;
        try
        {
            var snapshot = await service.InspectAsync();
            hasScanned = true;
            ApplySnapshot(snapshot);
            if (!hasClearedOnce)
            {
                StatusText = snapshot.BackendUnavailable
                    ? "已扫描本地缓存；后端暂不可达，仅可清理本地回放与显示缓存。"
                    : snapshot.BackendBusy
                        ? "检测到后台分析正在运行，请等待结束后再执行清理。"
                        : "已扫描最新缓存占用；勾选需要清理的类别后点击“清理已选项目”。";
            }
            UpdateEntrySummary();
        }
        catch (Exception exception)
        {
            DesktopLog.Error("cache_summary_failed", exception);
            WarningText = exception.Message;
            StatusText = $"扫描未完成：{exception.Message}";
        }
        finally
        {
            IsLoading = false;
            RaisePropertyChanged(nameof(ClearSelectedButtonText));
        }
    }

    public async Task ClearAsync()
    {
        if (IsClearing) return;
        IsClearing = true;
        RaisePropertyChanged(nameof(ClearSelectedButtonText));
        StatusText = "正在清理回放缓存并重置分析结果复用…";
        try
        {
            var result = legacyClear is not null
                ? await legacyClear()
                : await service!.ClearAsync();
            RecordClearResult(result);
            if (service is not null) await RefreshAfterClearAsync();
        }
        catch (Exception exception) { ReportError(exception); }
        finally
        {
            IsClearing = false;
            RaisePropertyChanged(nameof(ClearSelectedButtonText));
        }
    }

    public async Task ClearSelectedAsync()
    {
        if (IsBusy || !HasSelection) return;
        if (service is null)
        {
            await ClearAsync();
            return;
        }
        IsClearing = true;
        RaisePropertyChanged(nameof(ClearSelectedButtonText));
        StatusText = "正在清理所选缓存类别…";
        try
        {
            var result = await service.ClearAsync(BuildSelection());
            RecordClearResult(result);
            await RefreshAfterClearAsync();
        }
        catch (Exception exception) { ReportError(exception); }
        finally
        {
            IsClearing = false;
            RaisePropertyChanged(nameof(ClearSelectedButtonText));
        }
    }

    public void SelectRecommended()
    {
        foreach (var item in AllCategories) item.IsSelected = item.DefaultSelected;
    }

    public void SelectAll()
    {
        foreach (var item in AllCategories) item.IsSelected = true;
    }

    public void ClearSelection()
    {
        foreach (var item in AllCategories) item.IsSelected = false;
    }

    public CacheClearSelection BuildSelection()
    {
        var map = AllCategories.ToDictionary(item => item.Id, item => item.IsSelected, StringComparer.OrdinalIgnoreCase);
        return new CacheClearSelection(
            LocalReviewWaveform: map.GetValueOrDefault("local_review_waveform"),
            LocalReviewDisplay: map.GetValueOrDefault("local_review_display"),
            LocalTempFiles: map.GetValueOrDefault("local_temp_files"),
            LocalWebViewCache: map.GetValueOrDefault("local_webview_cache"),
            DynamicWindows: map.GetValueOrDefault("dynamic_windows"),
            MemoryCaches: map.GetValueOrDefault("memory_caches"),
            TempExports: map.GetValueOrDefault("temp_exports"),
            MriRegistration: map.GetValueOrDefault("mri_registration"),
            LocalDesktopLogs: map.GetValueOrDefault("local_desktop_logs"),
            BackendLogs: map.GetValueOrDefault("backend_logs"),
            RunReuse: map.GetValueOrDefault("run_reuse"));
    }

    private void RecordClearResult(CacheClearResult result)
    {
        hasClearedOnce = true;
        var summary = $"已清除 {result.DeletedWindows} 个动态窗口、{result.DeletedFiles} 个缓存文件，释放 {result.FreedBytes / (1024d * 1024):F2} MB；已重置 {result.InvalidatedRuns} 个完整分析结果的复用，历史结果保留。";
        if (result.ClearedMemoryEntries > 0)
            summary += $" 已释放 {result.ClearedMemoryEntries} 项内存缓存（{FormatBytes(result.FreedMemoryBytes)}）。";
        StatusText = summary;
        EntrySummaryText = $"上次清理释放 {FormatBytes(result.FreedBytes)} · 点击管理细项";
    }

    private async Task RefreshAfterClearAsync()
    {
        if (service is null) return;
        try
        {
            ApplySnapshot(await service.InspectAsync());
            hasScanned = true;
        }
        catch (Exception exception)
        {
            DesktopLog.Error("cache_post_clear_refresh_failed", exception);
        }
    }

    private void ApplySnapshot(CacheInventorySnapshot snapshot)
    {
        var byId = AllCategories.ToDictionary(item => item.Id, StringComparer.OrdinalIgnoreCase);
        foreach (var item in snapshot.Categories)
        {
            if (byId.TryGetValue(item.Id, out var existing))
                existing.UpdateFrom(item);
        }
        totalDiskBytes = snapshot.TotalDiskBytes;
        totalDiskFiles = snapshot.TotalDiskFiles;
        totalMemoryBytes = snapshot.TotalMemoryBytes;
        totalMemoryItems = snapshot.Categories
            .Where(c => c.StorageKind == "memory")
            .Sum(c => c.ItemCount);
        IsBackendBusy = snapshot.BackendBusy;
        WarningText = snapshot.BackendWarning;
        if (snapshot.ProtectedItems.Count > 0)
            ProtectedItemsText = string.Join(" · ", snapshot.ProtectedItems);
        var maxCategoryBytes = AllCategories
            .Where(item => item.StorageKind != "index")
            .Select(item => item.Bytes)
            .DefaultIfEmpty(0)
            .Max();
        foreach (var item in AllCategories)
            item.UpdateShare(maxCategoryBytes);
        RaisePropertyChanged(nameof(TotalDiskSizeText));
        RaisePropertyChanged(nameof(TotalDiskFilesText));
        RaisePropertyChanged(nameof(TotalMemorySizeText));
        RaisePropertyChanged(nameof(TotalMemoryItemsText));
        RecalculateSelectionSummary();
    }

    private void UpdateEntrySummary()
    {
        if (!hasScanned) return;
        var total = totalDiskBytes + totalMemoryBytes;
        EntrySummaryText = total > 0
            ? $"当前可释放 {FormatBytes(total)} · 点击管理细项"
            : "当前无待清理缓存 · 点击查看详情";
    }

    private void InitializeCollections(IReadOnlyList<CacheCategorySnapshot> snapshots)
    {
        foreach (var snapshot in snapshots)
        {
            var vm = new CacheCategoryItemViewModel(snapshot, RecalculateSelectionSummary);
            AllCategories.Add(vm);
            switch (vm.Group)
            {
                case "local": LocalCategories.Add(vm); break;
                case "logs": LogCategories.Add(vm); break;
                case "reuse": ReuseCategories.Add(vm); break;
                default: BackendCategories.Add(vm); break;
            }
        }
    }

    private void RecalculateSelectionSummary()
    {
        selectedCount = AllCategories.Count(item => item.IsSelected);
        selectedBytes = AllCategories
            .Where(item => item.IsSelected && item.StorageKind != "index")
            .Sum(item => item.Bytes);
        var totalAll = totalDiskBytes + totalMemoryBytes;
        selectedRatio = totalAll > 0 ? Math.Clamp(selectedBytes / (double)totalAll, 0.0, 1.0) : 0.0;
        RaisePropertyChanged(nameof(SelectedEstimateSizeText));
        RaisePropertyChanged(nameof(SelectedSummaryText));
        RaisePropertyChanged(nameof(SelectedRatio));
        RaisePropertyChanged(nameof(HasSelection));
        RaisePropertyChanged(nameof(CanClearSelected));
    }

    private void RaiseStatusVisuals()
    {
        RaisePropertyChanged(nameof(StatusBadgeText));
        RaisePropertyChanged(nameof(StatusDotColor));
        RaisePropertyChanged(nameof(StatusBadgeBackground));
        RaisePropertyChanged(nameof(StatusBadgeBorder));
        RaisePropertyChanged(nameof(StatusBadgeForeground));
    }

    private void ReportError(Exception exception)
    {
        DesktopLog.Error("cache_clear_failed", exception);
        StatusText = $"清理未完成：{exception.Message}";
    }

    public static string FormatBytes(long bytes)
    {
        if (bytes <= 0) return "0 B";
        if (bytes < 1024) return $"{bytes} B";
        if (bytes < 1024L * 1024) return $"{bytes / 1024d:F1} KB";
        if (bytes < 1024L * 1024 * 1024) return $"{bytes / (1024d * 1024):F2} MB";
        return $"{bytes / (1024d * 1024 * 1024):F2} GB";
    }
}
