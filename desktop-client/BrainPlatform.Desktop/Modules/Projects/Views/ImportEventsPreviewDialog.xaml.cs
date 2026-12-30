using System.Globalization;
using System.Windows;
using System.Windows.Controls;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public sealed record ImportEventPreviewRow(
    int Index,
    double StartSeconds,
    double DurationSeconds,
    string Label)
{
    public string StartClockText
    {
        get
        {
            var t = TimeSpan.FromSeconds(Math.Max(0, StartSeconds));
            return $"{(long)t.TotalHours:00}:{t:mm\\:ss\\.fff}";
        }
    }

    public string StartSecondsText => StartSeconds.ToString("0.000", CultureInfo.InvariantCulture);

    public string DurationText => DurationSeconds > 0
        ? DurationSeconds.ToString("0.000", CultureInfo.InvariantCulture)
        : "—";
}

public partial class ImportEventsPreviewDialog : Window
{
    private readonly IReadOnlyList<ImportEventPreviewRow> allRows;
    private readonly int pointCount;
    private readonly int intervalCount;

    public ImportEventsPreviewDialog(IReadOnlyList<ImportEventPreviewRow> rows)
    {
        InitializeComponent();
        allRows = rows;
        pointCount = rows.Count(r => r.DurationSeconds <= 0);
        intervalCount = rows.Count - pointCount;
        TotalBadgeText.Text = $"共 {rows.Count} 条";
        ApplyFilter(string.Empty);
    }

    private void OnSearchTextChanged(object sender, TextChangedEventArgs e)
    {
        var query = SearchBox.Text ?? string.Empty;
        SearchPlaceholder.Visibility = query.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        ApplyFilter(query);
    }

    private void ApplyFilter(string rawQuery)
    {
        var query = rawQuery.Trim();
        var filtered = query.Length == 0
            ? allRows
            : allRows.Where(r => r.Label.Contains(query, StringComparison.OrdinalIgnoreCase)).ToList();

        EventsGrid.ItemsSource = filtered;
        EventsGrid.Visibility = filtered.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        EmptyStatePanel.Visibility = filtered.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        if (allRows.Count == 0)
        {
            EmptyStateTitle.Text = "文件中没有事件标注";
            EmptyStateHint.Text = "该记录可直接导入，不影响波形阅图与分析。";
            SummaryText.Text = "点事件 0 · 区间 0";
        }
        else if (filtered.Count == 0)
        {
            EmptyStateTitle.Text = "未找到匹配的事件标注";
            EmptyStateHint.Text = "请尝试更换或清空搜索关键词。";
            SummaryText.Text = $"匹配 0 / 总计 {allRows.Count} 条";
        }
        else
        {
            SummaryText.Text = query.Length == 0
                ? $"点事件 {pointCount} · 区间 {intervalCount}"
                : $"匹配 {filtered.Count} / 总计 {allRows.Count} 条";
        }
    }
}
