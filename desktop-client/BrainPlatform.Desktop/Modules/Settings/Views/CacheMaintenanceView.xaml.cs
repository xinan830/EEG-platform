using System.Windows;
using System.Windows.Controls;
using System.Windows.Media.Animation;

namespace BrainPlatform.Desktop.Modules.Settings.Views;

public partial class CacheMaintenanceView : UserControl
{
    public CacheMaintenanceView()
    {
        InitializeComponent();
        Loaded += (_, _) => PlayEntranceAnimation();
        IsVisibleChanged += (_, e) =>
        {
            if (e.NewValue is true && IsLoaded) PlayEntranceAnimation();
        };
    }

    private void PlayEntranceAnimation()
    {
        var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
        RootContent.BeginAnimation(OpacityProperty, new DoubleAnimation(0.0, 1.0, TimeSpan.FromMilliseconds(220))
        {
            EasingFunction = ease,
        });
        PageEntranceOffset.BeginAnimation(
            System.Windows.Media.TranslateTransform.YProperty,
            new DoubleAnimation(10.0, 0.0, TimeSpan.FromMilliseconds(240)) { EasingFunction = ease });
    }

    private void OnBackClick(object sender, RoutedEventArgs e)
    {
        if (Window.GetWindow(this) is IDesktopNavigation navigation)
        {
            navigation.ShowSettingsView();
        }
    }
}
