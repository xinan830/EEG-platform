using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public partial class ToolbarCustomizationDialog : Window
{
    private readonly SessionToolbarController controller;

    public ToolbarCustomizationDialog(SessionToolbarController controller)
    {
        this.controller = controller;
        InitializeComponent();
        PresetsList.ItemsSource = controller.Presets;
        PinnedList.ItemsSource = controller.PinnedTools;
        ShowToolbarCheck.SetBinding(CheckBox.IsCheckedProperty,
            new Binding(nameof(SessionToolbarController.IsToolbarVisible)) { Source = controller, Mode = BindingMode.TwoWay });
        RefreshCategories();
    }

    private void RefreshCategories()
    {
        var q = (FilterBox.Text ?? string.Empty).Trim();
        if (string.IsNullOrEmpty(q))
        {
            CategoriesList.ItemsSource = controller.CategoryGroups;
            return;
        }
        CategoriesList.ItemsSource = controller.CategoryGroups
            .Select(g => new SessionToolCategoryGroup(
                g.Category,
                g.Items.Where(t =>
                    t.MenuTitle.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                    t.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                    t.Category.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                    t.Description.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                    t.Keywords.Contains(q, StringComparison.OrdinalIgnoreCase)).ToArray()))
            .Where(g => g.Items.Count > 0)
            .ToArray();
    }

    private void OnFilterChanged(object sender, TextChangedEventArgs e) => RefreshCategories();

    private void OnToolPinClick(object sender, RoutedEventArgs e)
    {
        if (sender is CheckBox { Tag: SessionToolItem item } cb)
            controller.SetPinned(item.Id, cb.IsChecked == true);
    }

    private void OnPresetClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: SessionToolbarPreset preset })
            controller.ApplyPreset(preset);
    }

    private void OnResetClick(object sender, RoutedEventArgs e) => controller.ResetToDefault();

    private void OnMoveUpClick(object sender, RoutedEventArgs e)
    {
        if (PinnedList.SelectedItem is SessionToolItem item)
        {
            controller.MovePinned(item.Id, -1);
            PinnedList.SelectedItem = item;
        }
    }

    private void OnMoveDownClick(object sender, RoutedEventArgs e)
    {
        if (PinnedList.SelectedItem is SessionToolItem item)
        {
            controller.MovePinned(item.Id, 1);
            PinnedList.SelectedItem = item;
        }
    }

    private void OnRemovePinnedClick(object sender, RoutedEventArgs e)
    {
        if (PinnedList.SelectedItem is SessionToolItem item)
            controller.SetPinned(item.Id, false);
    }

    private void OnDoneClick(object sender, RoutedEventArgs e) => Close();
}
