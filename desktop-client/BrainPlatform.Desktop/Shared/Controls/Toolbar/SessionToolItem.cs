using System.Collections.Concurrent;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public sealed record SessionToolbarPreset(string Name, string Description, IReadOnlyList<string> PinnedIds);

public sealed record SessionToolCategoryGroup(string Category, IReadOnlyList<SessionToolItem> Items);

public sealed class SessionToolItem : ObservableObject
{
    private static readonly ConcurrentDictionary<string, ImageSource?> IconCache = new(StringComparer.Ordinal);

    private string title;
    private bool isPinned;
    private bool isActive;
    private bool isEnabled = true;
    private bool isVisibleInToolbar = true;

    public SessionToolItem(
        string id,
        string title,
        string category,
        string description,
        ICommand? executeCommand,
        string? menuTitle = null,
        string? iconUri = null,
        string glyph = "\uE9D9",
        bool defaultPinned = false,
        string keywords = "",
        string? iconKey = null)
    {
        Id = id;
        this.title = title;
        MenuTitle = string.IsNullOrWhiteSpace(menuTitle) ? title : menuTitle;
        Category = category;
        Description = description;
        ExecuteCommand = executeCommand;
        IconUri = iconUri;
        Glyph = glyph;
        DefaultPinned = defaultPinned;
        Keywords = keywords;
        IconKey = iconKey;
    }

    public string Id { get; }
    public string MenuTitle { get; }
    public string Category { get; }
    public string Description { get; }
    public string Keywords { get; }
    public string? IconUri { get; }
    public string? IconKey { get; }
    public string Glyph { get; }
    public bool DefaultPinned { get; }
    public ICommand? ExecuteCommand { get; }

    public Geometry? IconGeometry => SessionToolIcons.Resolve(IconKey);
    public ImageSource? IconSource => string.IsNullOrWhiteSpace(IconUri) ? null : IconCache.GetOrAdd(IconUri, LoadFrozenIcon);

    public string Title
    {
        get => title;
        set => SetProperty(ref title, value);
    }

    public bool IsPinned
    {
        get => isPinned;
        internal set => SetProperty(ref isPinned, value);
    }

    public bool IsActive
    {
        get => isActive;
        set => SetProperty(ref isActive, value);
    }

    public bool IsEnabled
    {
        get => isEnabled;
        set => SetProperty(ref isEnabled, value);
    }

    public bool IsVisibleInToolbar
    {
        get => isVisibleInToolbar;
        set => SetProperty(ref isVisibleInToolbar, value);
    }

    private static ImageSource? LoadFrozenIcon(string uriText)
    {
        try
        {
            if (!UriParser.IsKnownScheme("pack")) return null;
            var bmp = new BitmapImage();
            bmp.BeginInit();
            bmp.UriSource = new Uri(uriText, UriKind.Absolute);
            bmp.CacheOption = BitmapCacheOption.OnLoad;
            bmp.EndInit();
            bmp.Freeze();
            return bmp;
        }
        catch
        {
            return null;
        }
    }
}
