using System.Windows;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>
/// Attached state and chevron properties for text-only action buttons in the Review parameter bar.
/// </summary>
public static class ReviewToolbarButton
{
    public static readonly DependencyProperty ShowChevronProperty =
        DependencyProperty.RegisterAttached(
            "ShowChevron", typeof(bool), typeof(ReviewToolbarButton), new PropertyMetadata(false));

    public static readonly DependencyProperty IsActiveProperty =
        DependencyProperty.RegisterAttached(
            "IsActive", typeof(bool), typeof(ReviewToolbarButton), new PropertyMetadata(false));

    public static readonly DependencyProperty ActiveToneProperty =
        DependencyProperty.RegisterAttached(
            "ActiveTone", typeof(string), typeof(ReviewToolbarButton), new PropertyMetadata("Blue"));

    public static bool GetShowChevron(DependencyObject element) => (bool)element.GetValue(ShowChevronProperty);
    public static void SetShowChevron(DependencyObject element, bool value) => element.SetValue(ShowChevronProperty, value);

    public static bool GetIsActive(DependencyObject element) => (bool)element.GetValue(IsActiveProperty);
    public static void SetIsActive(DependencyObject element, bool value) => element.SetValue(IsActiveProperty, value);

    public static string GetActiveTone(DependencyObject element) => (string)element.GetValue(ActiveToneProperty);
    public static void SetActiveTone(DependencyObject element, string value) => element.SetValue(ActiveToneProperty, value);
}
