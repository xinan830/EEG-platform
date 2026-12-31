using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.RegularExpressions;

namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed partial class ProjectWorkspaceViewModel
{
    private const string RecordingSourceAll = "全部来源";
    private const string RecordingSourceAcquired = "采集";
    private const string RecordingSourceImported = "导入";
    private const string RecordingStatusAll = "全部状态";
    private const string RecordingSubjectAll = "全部受试者";
    private const string RecordingSubjectLinked = "已关联";
    private const string RecordingSubjectUnlinked = "未关联";
    private const string RecordingTimeAll = "全部时间";

    private const string SortColumnStartedAt = "started_at";
    private const string SortColumnName = "name";
    private const string SortColumnSubject = "subject";
    private const string SortColumnStatus = "status";
    private const string SortColumnDuration = "duration";
    private const string SortColumnSamplingRate = "sampling_rate";
    private const string SortColumnChannelCount = "channel_count";

    private static readonly (string Key, string Label, bool DefaultDescending)[] SortColumnDefinitions =
    [
        (SortColumnStartedAt, "采集时间", true), (SortColumnName, "记录名称", false),
        (SortColumnSubject, "受试者", false), (SortColumnStatus, "记录状态", false),
        (SortColumnDuration, "时长", true), (SortColumnSamplingRate, "采样率", true),
        (SortColumnChannelCount, "信号通道数", true),
    ];

    private static readonly Regex LeadingNumberRegex = new(@"^\s*(\d+(?:\.\d+)?)", RegexOptions.Compiled);

    private string recordingSearchText = string.Empty;
    private string recordingSourceFilter = RecordingSourceAll;
    private string recordingStatusFilter = RecordingStatusAll;
    private string recordingSubjectFilter = RecordingSubjectAll;
    private string recordingTimeFilter = RecordingTimeAll;
    private string recordingSortColumn = SortColumnStartedAt;
    private bool recordingSortDescending = true;

    public ObservableCollection<ProjectRecordingRow> FilteredRecordings { get; } = [];

    public IReadOnlyList<string> RecordingSourceFilterOptions { get; } =
        [RecordingSourceAll, RecordingSourceAcquired, RecordingSourceImported];

    public IReadOnlyList<string> RecordingStatusFilterOptions { get; } =
        [RecordingStatusAll, "已完成", "已中止", "记录中"];

    public IReadOnlyList<string> RecordingSubjectFilterOptions { get; } =
        [RecordingSubjectAll, RecordingSubjectLinked, RecordingSubjectUnlinked];

    public IReadOnlyList<string> RecordingTimeFilterOptions { get; } =
        [RecordingTimeAll, "今天", "近7天", "近30天", "本月"];

    public IReadOnlyList<string> RecordingSortFieldOptions { get; } =
        SortColumnDefinitions.Select(item => item.Label).ToArray();

    public string RecordingSearchText
    {
        get => recordingSearchText;
        set
        {
            if (SetProperty(ref recordingSearchText, value ?? string.Empty))
            {
                RaisePropertyChanged(nameof(HasRecordingSearchText));
                RaisePropertyChanged(nameof(HasActiveRecordingFilters));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingSourceFilter
    {
        get => recordingSourceFilter;
        set
        {
            var normalized = RecordingSourceFilterOptions.Contains(value) ? value : RecordingSourceAll;
            if (SetProperty(ref recordingSourceFilter, normalized))
            {
                RaisePropertyChanged(nameof(HasActiveRecordingFilters));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingStatusFilter
    {
        get => recordingStatusFilter;
        set
        {
            var normalized = RecordingStatusFilterOptions.Contains(value) ? value : RecordingStatusAll;
            if (SetProperty(ref recordingStatusFilter, normalized))
            {
                RaisePropertyChanged(nameof(HasActiveRecordingFilters));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingSubjectFilter
    {
        get => recordingSubjectFilter;
        set
        {
            var normalized = RecordingSubjectFilterOptions.Contains(value) ? value : RecordingSubjectAll;
            if (SetProperty(ref recordingSubjectFilter, normalized))
            {
                RaisePropertyChanged(nameof(HasActiveRecordingFilters));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingTimeFilter
    {
        get => recordingTimeFilter;
        set
        {
            var normalized = RecordingTimeFilterOptions.Contains(value) ? value : RecordingTimeAll;
            if (SetProperty(ref recordingTimeFilter, normalized))
            {
                RaisePropertyChanged(nameof(HasActiveRecordingFilters));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingSortColumn => recordingSortColumn;

    public string RecordingSortField
    {
        get => SortColumnDefinitions.FirstOrDefault(item => item.Key == recordingSortColumn).Label ?? "采集时间";
        set
        {
            var match = SortColumnDefinitions.FirstOrDefault(item => item.Label == value);
            if (match.Key is null || match.Key == recordingSortColumn) return;
            recordingSortColumn = match.Key;
            recordingSortDescending = match.DefaultDescending;
            RaiseSortProperties();
            RefreshRecordingView(resetPage: true);
        }
    }

    public bool RecordingSortDescending
    {
        get => recordingSortDescending;
        set
        {
            if (SetProperty(ref recordingSortDescending, value))
            {
                RaisePropertyChanged(nameof(RecordingSortDirectionText));
                RefreshRecordingView(resetPage: true);
            }
        }
    }

    public string RecordingSortDirectionText => RecordingSortDescending ? "降序" : "升序";

    public bool HasRecordingSearchText => !string.IsNullOrWhiteSpace(recordingSearchText);

    public bool HasActiveRecordingFilters =>
        HasRecordingSearchText ||
        recordingSourceFilter != RecordingSourceAll ||
        recordingStatusFilter != RecordingStatusAll ||
        recordingSubjectFilter != RecordingSubjectAll ||
        recordingTimeFilter != RecordingTimeAll;

    public bool HasNoRecordings => Recordings.Count == 0;

    public bool HasNoMatchingRecordings =>
        Recordings.Count > 0 && FilteredRecordings.Count == 0 && PagedRecordings.Count == 0;

    public string RecordingSummaryText => HasActiveRecordingFilters
        ? $"显示 {FilteredRecordings.Count} / 共 {Recordings.Count} 条数据记录"
        : $"共 {Recordings.Count} 条数据记录";

    public void ToggleRecordingSort(string columnKey)
    {
        var match = SortColumnDefinitions.FirstOrDefault(item => item.Key == columnKey);
        if (match.Key is null) return;
        if (recordingSortColumn == match.Key) recordingSortDescending = !recordingSortDescending;
        else { recordingSortColumn = match.Key; recordingSortDescending = match.DefaultDescending; }
        RaiseSortProperties();
        RefreshRecordingView(resetPage: true);
    }

    public void ToggleRecordingSortDirection() => RecordingSortDescending = !RecordingSortDescending;

    public void ResetRecordingFilters()
    {
        recordingSearchText = string.Empty;
        recordingSourceFilter = RecordingSourceAll;
        recordingStatusFilter = RecordingStatusAll;
        recordingSubjectFilter = RecordingSubjectAll;
        recordingTimeFilter = RecordingTimeAll;
        RaiseFilterProperties();
        RefreshRecordingView(resetPage: true);
    }

    private void ResetRecordingQueryForProjectSwitch()
    {
        recordingSearchText = string.Empty;
        recordingSourceFilter = RecordingSourceAll;
        recordingStatusFilter = RecordingStatusAll;
        recordingSubjectFilter = RecordingSubjectAll;
        recordingTimeFilter = RecordingTimeAll;
        recordingSortColumn = SortColumnStartedAt;
        recordingSortDescending = true;
        RaiseFilterProperties();
        RaiseSortProperties();
    }

    private void RaiseFilterProperties()
    {
        RaisePropertyChanged(nameof(RecordingSearchText));
        RaisePropertyChanged(nameof(RecordingSourceFilter));
        RaisePropertyChanged(nameof(RecordingStatusFilter));
        RaisePropertyChanged(nameof(RecordingSubjectFilter));
        RaisePropertyChanged(nameof(RecordingTimeFilter));
        RaisePropertyChanged(nameof(HasRecordingSearchText));
        RaisePropertyChanged(nameof(HasActiveRecordingFilters));
    }

    private void RaiseSortProperties()
    {
        RaisePropertyChanged(nameof(RecordingSortColumn));
        RaisePropertyChanged(nameof(RecordingSortField));
        RaisePropertyChanged(nameof(RecordingSortDescending));
        RaisePropertyChanged(nameof(RecordingSortDirectionText));
    }

    private void RefreshRecordingView(bool resetPage = false)
    {
        var query = recordingSearchText.Trim();
        var (from, to) = GetEffectiveRecordingDateRange();
        var matched = Recordings.Where(row => MatchesRecordingFilters(row, query, from, to));
        var ordered = SortRecordings(matched).ToArray();

        if (!FilteredRecordings.SequenceEqual(ordered))
        {
            FilteredRecordings.Clear();
            foreach (var row in ordered)
                FilteredRecordings.Add(row);
        }

        if (SelectedRecording is not null && !FilteredRecordings.Contains(SelectedRecording))
            SelectedRecording = null;

        if (resetPage && recordingCurrentPage != 1)
        {
            recordingCurrentPage = 1;
            RaisePropertyChanged(nameof(RecordingCurrentPage));
        }

        ApplyRecordingPage();
        RaisePropertyChanged(nameof(HasNoRecordings));
        RaisePropertyChanged(nameof(HasNoMatchingRecordings));
        RaisePropertyChanged(nameof(HasActiveRecordingFilters));
        RaisePropertyChanged(nameof(HasRecordingSearchText));
        RaisePropertyChanged(nameof(RecordingSummaryText));
    }

    private bool MatchesRecordingFilters(ProjectRecordingRow row, string query, DateTime? from, DateTime? to)
    {
        if (query.Length > 0 && !MatchesRecordingSearch(row, query)) return false;
        if (recordingSourceFilter == RecordingSourceAcquired && row.SourceKind == "backend") return false;
        if (recordingSourceFilter == RecordingSourceImported && row.SourceKind != "backend") return false;
        if (recordingStatusFilter != RecordingStatusAll)
        {
            var statusMatches = recordingStatusFilter == "记录中"
                ? row.Status.StartsWith("记录中", StringComparison.Ordinal)
                : string.Equals(row.Status, recordingStatusFilter, StringComparison.Ordinal);
            if (!statusMatches) return false;
        }
        if (recordingSubjectFilter == RecordingSubjectLinked && !HasLinkedSubject(row)) return false;
        if (recordingSubjectFilter == RecordingSubjectUnlinked && HasLinkedSubject(row)) return false;
        if (from.HasValue || to.HasValue)
        {
            var startedAt = GetEffectiveStartedAtUtc(row);
            if (startedAt == DateTimeOffset.MinValue) return false;
            var localDate = startedAt.ToLocalTime().Date;
            if (from.HasValue && localDate < from.Value) return false;
            if (to.HasValue && localDate > to.Value) return false;
        }
        return true;
    }

    private static bool MatchesRecordingSearch(ProjectRecordingRow row, string query)
    {
        var sourceLabel = row.SourceKind == "backend" ? RecordingSourceImported : RecordingSourceAcquired;
        return row.Name.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.SubjectText.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.SubjectCode.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.SubjectName.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.SamplingRateText.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.Status.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               row.StartedAtText.Contains(query, StringComparison.OrdinalIgnoreCase) ||
               sourceLabel.Contains(query, StringComparison.OrdinalIgnoreCase);
    }

    private IEnumerable<ProjectRecordingRow> SortRecordings(IEnumerable<ProjectRecordingRow> rows)
    {
        var ordered = recordingSortColumn switch
        {
            SortColumnName => recordingSortDescending
                ? rows.OrderByDescending(row => row.Name, StringComparer.CurrentCultureIgnoreCase)
                : rows.OrderBy(row => row.Name, StringComparer.CurrentCultureIgnoreCase),
            SortColumnSubject => recordingSortDescending
                ? rows.OrderBy(row => HasLinkedSubject(row) ? 0 : 1)
                    .ThenByDescending(row => row.SubjectText, StringComparer.CurrentCultureIgnoreCase)
                : rows.OrderBy(row => HasLinkedSubject(row) ? 0 : 1)
                    .ThenBy(row => row.SubjectText, StringComparer.CurrentCultureIgnoreCase),
            SortColumnStatus => recordingSortDescending
                ? rows.OrderByDescending(row => row.Status, StringComparer.CurrentCultureIgnoreCase)
                : rows.OrderBy(row => row.Status, StringComparer.CurrentCultureIgnoreCase),
            SortColumnDuration => recordingSortDescending
                ? rows.OrderByDescending(GetEffectiveDurationSeconds)
                : rows.OrderBy(GetEffectiveDurationSeconds),
            SortColumnSamplingRate => recordingSortDescending
                ? rows.OrderByDescending(GetEffectiveSamplingRateHz)
                : rows.OrderBy(GetEffectiveSamplingRateHz),
            SortColumnChannelCount => recordingSortDescending
                ? rows.OrderByDescending(GetEffectiveChannelCount)
                : rows.OrderBy(GetEffectiveChannelCount),
            _ => recordingSortDescending
                ? rows.OrderByDescending(GetEffectiveStartedAtUtc)
                : rows.OrderBy(GetEffectiveStartedAtUtc),
        };
        return ordered
            .ThenByDescending(GetEffectiveStartedAtUtc)
            .ThenBy(row => row.Name, StringComparer.CurrentCultureIgnoreCase);
    }

    private (DateTime? From, DateTime? To) GetEffectiveRecordingDateRange()
    {
        var today = DateTime.Today;
        return recordingTimeFilter switch
        {
            "今天" => (today, today),
            "近7天" => (today.AddDays(-6), today),
            "近30天" => (today.AddDays(-29), today),
            "本月" => (new DateTime(today.Year, today.Month, 1), today),
            _ => (null, null),
        };
    }

    private static bool HasLinkedSubject(ProjectRecordingRow row) =>
        !string.IsNullOrWhiteSpace(row.SubjectId) ||
        !string.IsNullOrWhiteSpace(row.SubjectCode) ||
        !string.IsNullOrWhiteSpace(row.SubjectName);

    private static DateTimeOffset GetEffectiveStartedAtUtc(ProjectRecordingRow row) =>
        row.RecordingStartUtc ??
        (DateTimeOffset.TryParse(row.StartedAtText, CultureInfo.CurrentCulture, DateTimeStyles.AssumeLocal, out var parsed)
            ? parsed
            : DateTimeOffset.MinValue);

    private static double GetEffectiveSamplingRateHz(ProjectRecordingRow row) =>
        row.SamplingRateHz > 0 ? row.SamplingRateHz : ParseLeadingDouble(row.SamplingRateText);

    private static int GetEffectiveChannelCount(ProjectRecordingRow row) =>
        row.SignalChannelCount > 0
            ? row.SignalChannelCount
            : row.Channels is { Count: > 0 } channels
                ? channels.Count
                : (int)ParseLeadingDouble(row.ChannelCountText);

    private static double GetEffectiveDurationSeconds(ProjectRecordingRow row)
    {
        if (row.DurationSeconds > 0) return row.DurationSeconds;
        var text = row.DurationText?.Trim();
        if (string.IsNullOrEmpty(text)) return 0;
        if (TimeSpan.TryParse(text, CultureInfo.InvariantCulture, out var span)) return span.TotalSeconds;
        var parts = text.Split(':');
        if (parts.Length == 2 &&
            int.TryParse(parts[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out var minutes) &&
            double.TryParse(parts[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var seconds))
        {
            return minutes * 60 + seconds;
        }
        return 0;
    }

    private static double ParseLeadingDouble(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return 0;
        var match = LeadingNumberRegex.Match(text);
        return match.Success && double.TryParse(match.Groups[1].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var value)
            ? value
            : 0;
    }
}
