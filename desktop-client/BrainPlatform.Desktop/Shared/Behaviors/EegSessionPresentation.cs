using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Shared.Behaviors;

/// <summary>Page-owned caption content; contains no session or scientific state.</summary>
public static class EegSessionPresentation
{
    public static readonly DependencyProperty MenuProperty = DependencyProperty.RegisterAttached(
        "Menu", typeof(Menu), typeof(EegSessionPresentation));

    public static readonly DependencyProperty ToolbarControllerProperty = DependencyProperty.RegisterAttached(
        "ToolbarController", typeof(SessionToolbarController), typeof(EegSessionPresentation));

    public static Menu? GetMenu(DependencyObject element) => (Menu?)element.GetValue(MenuProperty);
    public static void SetMenu(DependencyObject element, Menu? value) => element.SetValue(MenuProperty, value);

    public static SessionToolbarController? GetToolbarController(DependencyObject element) =>
        (SessionToolbarController?)element.GetValue(ToolbarControllerProperty);
    public static void SetToolbarController(DependencyObject element, SessionToolbarController? value) =>
        element.SetValue(ToolbarControllerProperty, value);
}
