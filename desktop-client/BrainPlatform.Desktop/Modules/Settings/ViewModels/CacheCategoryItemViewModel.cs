using BrainPlatform.Desktop.Modules.Settings.Services;

namespace BrainPlatform.Desktop.Modules.Settings.ViewModels;

public sealed class CacheCategoryItemViewModel : ObservableObject
{
    private readonly Action onSelectionChanged;
    private bool isSelected;
    private int itemCount;
    private int fileCount;
    private long bytes;
    private double shareRatio;

    public CacheCategoryItemViewModel(CacheCategorySnapshot snapshot, Action onSelectionChanged)
    {
        this.onSelectionChanged = onSelectionChanged;
        Id = snapshot.Id;
        Group = snapshot.Group;
        Label = snapshot.Label;
        Description = snapshot.Description;
        StorageKind = snapshot.StorageKind;
        DefaultSelected = snapshot.DefaultSelected;
        RebuildCost = snapshot.RebuildCost;
        itemCount = snapshot.ItemCount;
        fileCount = snapshot.FileCount;
        bytes = snapshot.Bytes;
        isSelected = snapshot.DefaultSelected;
    }

    public string Id { get; }
    public string Group { get; }
    public string Label { get; }
    public string Description { get; }
    public string StorageKind { get; }
    public bool DefaultSelected { get; }
    public string RebuildCost { get; }

    public bool ShowSlowRebuildBadge => string.Equals(RebuildCost, "high", StringComparison.OrdinalIgnoreCase);

    public string StorageKindLabel => StorageKind switch
    {
        "memory" => "内存",
        "index" => "复用索引",
        _ => "磁盘",
    };

    public string BadgeBackground => StorageKind switch
    {
        "memory" => "#F5F3FF",
        "index" => "#F0FDFA",
        _ => "#EFF6FF",
    };

    public string BadgeForeground => StorageKind switch
    {
        "memory" => "#6D28D9",
        "index" => "#0F766E",
        _ => "#1D4ED8",
    };

    public string IconGlyph => Id switch
    {
        "local_review_waveform" => "M 2,12 H 5 L 8,5 L 12,19 L 16,8 L 19,14 L 22,12",
        "local_review_display" => "M 3,5 H 21 V 16 H 3 Z M 8,20 H 16 M 12,16 V 20",
        "local_temp_files" => "M 6,3 H 14 L 18,7 V 21 H 6 Z M 14,3 V 7 H 18 M 9,13 H 15 M 9,17 H 13",
        "local_webview_cache" => "M 12,3 A 9,9 0 1 1 11.99,3 M 3,12 H 21 M 12,3 C 14.8,6 16,9 16,12 C 16,15 14.8,18 12,21 M 12,3 C 9.2,6 8,9 8,12 C 8,15 9.2,18 12,21",
        "dynamic_windows" => "M 3,5 H 12 V 12 H 3 Z M 14,5 H 21 V 12 H 14 Z M 3,14 H 12 V 20 H 3 Z M 14,14 H 21 V 20 H 14 Z",
        "memory_caches" => "M 7,7 H 17 V 17 H 7 Z M 10,3 V 7 M 14,3 V 7 M 10,17 V 21 M 14,17 V 21 M 3,10 H 7 M 3,14 H 7 M 17,10 H 21 M 17,14 H 21",
        "temp_exports" => "M 12,4 V 15 M 8,11 L 12,15 L 16,11 M 4,18 V 20 H 20 V 18",
        "mri_registration" => "M 12,3 C 8.5,3 6,5.3 6,8.2 C 4.5,9 3.8,10.6 4.2,12.4 C 3.8,14.5 5.1,16.5 7.2,17 C 7.8,19.2 9.8,20.5 12,20.5 M 12,3 C 15.5,3 18,5.3 18,8.2 C 19.5,9 20.2,10.6 19.8,12.4 C 20.2,14.5 18.9,16.5 16.8,17 C 16.2,19.2 14.2,20.5 12,20.5 M 12,3 V 20.5",
        "local_desktop_logs" or "backend_logs" => "M 6,3 H 18 V 21 H 6 Z M 9,8 H 15 M 9,12 H 15 M 9,16 H 13",
        "run_reuse" => "M 19,8 A 7,7 0 1 0 20,13 M 19,4 V 8 H 15",
        _ => "M 4,7 H 20 M 6,7 L 7,20 H 17 L 18,7 M 9,7 V 4 H 15 V 7",
    };

    public bool HasBytes => Bytes > 0;

    public double ShareRatio
    {
        get => shareRatio;
        private set => SetProperty(ref shareRatio, value);
    }

    public void UpdateShare(long referenceMaxBytes)
    {
        ShareRatio = StorageKind == "index" || Bytes <= 0 || referenceMaxBytes <= 0
            ? 0.0
            : Math.Clamp(Bytes / (double)referenceMaxBytes, 0.04, 1.0);
    }

    public bool IsSelected
    {
        get => isSelected;
        set
        {
            if (SetProperty(ref isSelected, value))
                onSelectionChanged();
        }
    }

    public int ItemCount
    {
        get => itemCount;
        private set
        {
            if (SetProperty(ref itemCount, value))
                RaisePropertyChanged(nameof(MetricDetailText));
        }
    }

    public int FileCount
    {
        get => fileCount;
        private set
        {
            if (SetProperty(ref fileCount, value))
                RaisePropertyChanged(nameof(MetricDetailText));
        }
    }

    public long Bytes
    {
        get => bytes;
        private set
        {
            if (SetProperty(ref bytes, value))
            {
                RaisePropertyChanged(nameof(FormattedSize));
                RaisePropertyChanged(nameof(HasBytes));
            }
        }
    }

    public string FormattedSize => StorageKind == "index"
        ? $"{ItemCount} 条"
        : CacheMaintenanceViewModel.FormatBytes(Bytes);

    public string MetricDetailText => StorageKind switch
    {
        "memory" => $"{ItemCount} 项缓存对象",
        "index" => $"{ItemCount} 个可复用结果",
        _ => FileCount == ItemCount || Id.StartsWith("local_", StringComparison.Ordinal)
            ? $"{FileCount} 个文件"
            : $"{ItemCount} 个窗口 · {FileCount} 个文件",
    };

    public void UpdateFrom(CacheCategorySnapshot snapshot)
    {
        ItemCount = snapshot.ItemCount;
        FileCount = snapshot.FileCount;
        Bytes = snapshot.Bytes;
    }

    public static IReadOnlyList<CacheCategorySnapshot> BuildDefaultSnapshots() =>
    [
        new("local_review_waveform", "local", "本地回放波形缓存",
            "复阅时生成的本地波形分块文件，清理后重新打开自动生成。", "disk", 0, 0, 0, true, "low"),
        new("local_review_display", "local", "本地显示渲染缓存",
            "复阅视图的滤波与显示中间缓存，不影响原始信号。", "disk", 0, 0, 0, true, "low"),
        new("local_temp_files", "local", "配置写入残留临时文件",
            "桌面端设置保存中断后遗留的 *.tmp 临时文件。", "disk", 0, 0, 0, true, "low"),
        new("local_webview_cache", "local", "WebView2 渲染缓存",
            "3D 脑图谱与 MRI 视口的浏览器静态/着色器缓存，运行中占用的文件将自动跳过。", "disk", 0, 0, 0, false, "low"),
        new("dynamic_windows", "backend", "动态分析窗口缓存",
            "按需浏览生成的动态窗口结果文件、断点与索引记录。", "disk", 0, 0, 0, true, "medium"),
        new("memory_caches", "backend", "后端分析内存缓存",
            "预处理、有界窗口、滤波检查点、录音元数据与研究响应内存缓存（不含人工 ICA）。", "memory", 0, 0, 0, true, "low"),
        new("temp_exports", "backend", "临时导出残留文件",
            "录音导出过程产生的临时目录与中断残留文件。", "disk", 0, 0, 0, true, "low"),
        new("mri_registration", "backend", "个体 MRI 配准缓存",
            "已缓存的个体 T1 影像显示配准变换文件，清理后需重新计算。", "disk", 0, 0, 0, false, "high"),
        new("local_desktop_logs", "logs", "桌面端历史运行日志",
            "历史滚动归档的桌面端诊断日志（自动保留当日活动日志）。", "disk", 0, 0, 0, false, "low"),
        new("backend_logs", "logs", "后端历史运行日志",
            "滚动归档的后端诊断日志（自动保留当前正在写入的日志）。", "disk", 0, 0, 0, false, "low"),
        new("run_reuse", "reuse", "完整分析结果复用索引",
            "仅重置后续相同参数的自动复用标记，不删除任何历史分析结果。", "index", 0, 0, 0, true, "low"),
    ];
}
