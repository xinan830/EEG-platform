using System.Collections.ObjectModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public sealed class SessionToolbarController : ObservableObject
{
    private readonly SessionToolbarProfileStore store;
    private readonly Dictionary<string, SessionToolItem> byId;
    private bool isToolbarVisible = true;
    private string searchQuery = string.Empty;

    public SessionToolbarController(
        string scope,
        IReadOnlyList<SessionToolItem> allTools,
        IReadOnlyList<SessionToolbarPreset> presets,
        SessionToolbarProfileStore? store = null,
        IReadOnlyDictionary<string, string>? pinnedIdMigrations = null)
    {
        Scope = scope;
        AllTools = allTools;
        Presets = presets;
        this.store = store ?? new SessionToolbarProfileStore();
        byId = allTools.ToDictionary(t => t.Id, StringComparer.Ordinal);
        CategoryGroups = allTools
            .GroupBy(t => t.Category, StringComparer.Ordinal)
            .Select(g => new SessionToolCategoryGroup(g.Key, g.ToArray()))
            .ToArray();

        LoadInitialProfile(pinnedIdMigrations);
        UpdateSearch(string.Empty);
    }

    public string Scope { get; }
    public IReadOnlyList<SessionToolItem> AllTools { get; }
    public IReadOnlyList<SessionToolCategoryGroup> CategoryGroups { get; }
    public IReadOnlyList<SessionToolbarPreset> Presets { get; }
    public ObservableCollection<SessionToolItem> PinnedTools { get; } = [];
    public ObservableCollection<SessionToolItem> SearchResults { get; } = [];

    public bool IsToolbarVisible
    {
        get => isToolbarVisible;
        set
        {
            if (SetProperty(ref isToolbarVisible, value))
                SaveProfile();
        }
    }

    public string SearchQuery
    {
        get => searchQuery;
        set
        {
            if (SetProperty(ref searchQuery, value ?? string.Empty))
                UpdateSearch(searchQuery);
        }
    }

    public SessionToolItem? FindTool(string id) => byId.GetValueOrDefault(id);

    public void SetPinned(string id, bool pinned)
    {
        if (!byId.TryGetValue(id, out var item) || item.IsPinned == pinned) return;
        item.IsPinned = pinned;
        if (pinned) PinnedTools.Add(item);
        else PinnedTools.Remove(item);
        SaveProfile();
    }

    public void MovePinned(string id, int delta)
    {
        if (!byId.TryGetValue(id, out var item)) return;
        var idx = PinnedTools.IndexOf(item);
        var target = idx + delta;
        if (idx < 0 || target < 0 || target >= PinnedTools.Count) return;
        PinnedTools.Move(idx, target);
        SaveProfile();
    }

    public void ApplyPreset(SessionToolbarPreset preset)
    {
        ArgumentNullException.ThrowIfNull(preset);
        ApplyPinnedOrder(preset.PinnedIds);
        IsToolbarVisible = true;
        SaveProfile();
    }

    public void ResetToDefault()
    {
        ApplyPinnedOrder(AllTools.Where(t => t.DefaultPinned).Select(t => t.Id));
        IsToolbarVisible = true;
        SaveProfile();
    }

    public void ToggleToolbarVisibility() => IsToolbarVisible = !IsToolbarVisible;

    public void UpdateSearch(string? query)
    {
        var q = (query ?? string.Empty).Trim();
        IEnumerable<SessionToolItem> ranked = string.IsNullOrEmpty(q)
            ? PinnedTools.Concat(AllTools.Where(t => !t.IsPinned)).Take(10)
            : AllTools
                .Select(t => (Item: t, Score: ScoreMatch(t, q)))
                .Where(x => x.Score > 0)
                .OrderByDescending(x => x.Score)
                .ThenBy(x => x.Item.MenuTitle, StringComparer.Ordinal)
                .Select(x => x.Item)
                .Take(12);

        SearchResults.Clear();
        foreach (var item in ranked) SearchResults.Add(item);
    }

    public void Execute(SessionToolItem? item)
    {
        if (item is null || !item.IsEnabled || item.ExecuteCommand is null) return;
        if (item.ExecuteCommand.CanExecute(null))
            item.ExecuteCommand.Execute(null);
    }

    public Menu BuildCaptionMenu(Action openCustomizeDialog)
    {
        var menu = new Menu();
        if (System.Windows.Application.Current?.TryFindResource("SessionCaptionMenuStyle") is Style menuStyle)
            menu.Style = menuStyle;

        var subStyle = System.Windows.Application.Current?.TryFindResource("SessionCaptionSubMenuItemStyle") as Style;

        foreach (var group in CategoryGroups)
        {
            var top = new MenuItem { Header = group.Category };
            foreach (var tool in group.Items)
            {
                var sub = new MenuItem
                {
                    Header = tool.MenuTitle,
                    Tag = tool,
                    ToolTip = tool.Description,
                };
                if (subStyle is not null) sub.Style = subStyle;
                sub.SetBinding(UIElement.IsEnabledProperty, new Binding(nameof(SessionToolItem.IsEnabled)) { Source = tool });
                sub.Click += (_, _) => Execute(tool);
                top.Items.Add(sub);
            }
            menu.Items.Add(top);
        }

        var extMenu = new MenuItem { Header = "扩展" };
        var customizeItem = new MenuItem { Header = "自定义快捷工具栏…" };
        if (subStyle is not null) customizeItem.Style = subStyle;
        customizeItem.Click += (_, _) => openCustomizeDialog();
        extMenu.Items.Add(customizeItem);

        var showBarItem = new MenuItem { Header = "显示快捷工具栏", IsCheckable = true };
        if (subStyle is not null) showBarItem.Style = subStyle;
        showBarItem.SetBinding(MenuItem.IsCheckedProperty, new Binding(nameof(IsToolbarVisible))
        {
            Source = this,
            Mode = BindingMode.TwoWay,
        });
        extMenu.Items.Add(showBarItem);
        extMenu.Items.Add(new Separator());

        foreach (var preset in Presets)
        {
            var presetItem = new MenuItem { Header = $"预设：{preset.Name}", ToolTip = preset.Description };
            if (subStyle is not null) presetItem.Style = subStyle;
            presetItem.Click += (_, _) => ApplyPreset(preset);
            extMenu.Items.Add(presetItem);
        }

        extMenu.Items.Add(new Separator());
        var resetItem = new MenuItem { Header = "恢复默认工具栏" };
        if (subStyle is not null) resetItem.Style = subStyle;
        resetItem.Click += (_, _) => ResetToDefault();
        extMenu.Items.Add(resetItem);

        menu.Items.Add(extMenu);
        return menu;
    }

    private void LoadInitialProfile(IReadOnlyDictionary<string, string>? pinnedIdMigrations)
    {
        var saved = store.Load(Scope);
        if (saved is null)
        {
            ApplyPinnedOrder(AllTools.Where(t => t.DefaultPinned).Select(t => t.Id));
            isToolbarVisible = true;
            return;
        }
        var ids = saved.PinnedIds;
        var migrated = false;
        if (pinnedIdMigrations is { Count: > 0 })
        {
            ids = new List<string>(saved.PinnedIds.Count);
            foreach (var id in saved.PinnedIds)
            {
                if (pinnedIdMigrations.TryGetValue(id, out var replacement))
                {
                    ids.Add(replacement);
                    migrated = true;
                }
                else
                {
                    ids.Add(id);
                }
            }
        }
        ApplyPinnedOrder(ids);
        isToolbarVisible = saved.IsToolbarVisible;
        if (migrated) SaveProfile();
    }

    private void ApplyPinnedOrder(IEnumerable<string> ids)
    {
        foreach (var tool in AllTools) tool.IsPinned = false;
        PinnedTools.Clear();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var id in ids)
        {
            if (seen.Add(id) && byId.TryGetValue(id, out var tool))
            {
                tool.IsPinned = true;
                PinnedTools.Add(tool);
            }
        }
    }

    private void SaveProfile() =>
        store.Save(Scope, new SessionToolbarProfile(PinnedTools.Select(t => t.Id).ToList(), isToolbarVisible));

    private static int ScoreMatch(SessionToolItem item, string query)
    {
        if (item.MenuTitle.StartsWith(query, StringComparison.OrdinalIgnoreCase) ||
            item.Title.StartsWith(query, StringComparison.OrdinalIgnoreCase)) return 4;
        if (item.MenuTitle.Contains(query, StringComparison.OrdinalIgnoreCase) ||
            item.Title.Contains(query, StringComparison.OrdinalIgnoreCase)) return 3;
        if (item.Keywords.Contains(query, StringComparison.OrdinalIgnoreCase) ||
            item.Category.Contains(query, StringComparison.OrdinalIgnoreCase)) return 2;
        if (item.Description.Contains(query, StringComparison.OrdinalIgnoreCase)) return 1;
        return 0;
    }
}
