using System.Globalization;
using System.Windows;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

/// <summary>Modal dialog for creating or editing a project subject without squeezing parent layouts.</summary>
public sealed partial class SubjectEditorDialog : Window
{
    private readonly SubjectSelectorViewModel model;
    private readonly bool isEdit;
    private readonly CancellationTokenSource lifetime = new();
    private bool isSaving;

    public SubjectEditorDialog(SubjectSelectorViewModel model, bool isEdit)
    {
        InitializeComponent();
        this.model = model;
        this.isEdit = isEdit;

        SexComboBox.ItemsSource = model.SexOptions.ToArray();
        if (isEdit && model.Selected is { } current)
        {
            Title = "编辑受试者";
            DialogTitleText.Text = "编辑受试者";
            DialogSubtitleText.Text = "修改受试者基础信息，保存后将同步到该受试者的关联记录。";
            SaveButton.Content = "保存修改";
            NewCodeBox.Text = current.LocalCode ?? "";
            NewNameBox.Text = current.Name ?? "";
            SexComboBox.SelectedValue = current.Sex ?? "";
        }
        else
        {
            Title = "新建受试者";
            DialogTitleText.Text = "新建受试者";
            DialogSubtitleText.Text = "填写受试者编号或姓名（至少一项），创建后自动选中。";
            SaveButton.Content = "创建并选中";
            SexComboBox.SelectedValue = "";
        }
        DialogAgeBox.Text = model.AgeText ?? "";

        Closing += (_, _) => lifetime.Cancel();
        Closed += (_, _) => lifetime.Dispose();
        Loaded += (_, _) => NewCodeBox.Focus();
    }

    public string CodeInput => NewCodeBox.Text;
    public string NameInput => NewNameBox.Text;
    public string SexInput => SexComboBox.SelectedValue as string ?? "";
    public string AgeInput => DialogAgeBox.Text;

    private void OnHeaderMouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private async void OnSaveClick(object sender, RoutedEventArgs e)
    {
        if (isSaving) return;
        ErrorBanner.Visibility = Visibility.Collapsed;
        var trimmedAge = DialogAgeBox.Text.Trim();
        if (!string.IsNullOrEmpty(trimmedAge) &&
            (!int.TryParse(trimmedAge, NumberStyles.None, CultureInfo.InvariantCulture, out var age) || age is < 0 or > 150))
        {
            ErrorText.Text = "采集时年龄须为 0–150 之间的整数，或留空。";
            ErrorBanner.Visibility = Visibility.Visible;
            DialogAgeBox.Focus();
            return;
        }

        SetInputsEnabled(false);
        isSaving = true;
        try
        {
            var sex = SexComboBox.SelectedValue as string;
            if (isEdit)
                await model.UpdateSelectedSubjectAsync(NewCodeBox.Text, NewNameBox.Text, sex, lifetime.Token);
            else
                await model.CreateSubjectAsync(NewCodeBox.Text, NewNameBox.Text, sex, lifetime.Token);

            model.AgeText = trimmedAge;
            DialogResult = true;
        }
        catch (OperationCanceledException)
        {
        }
        catch (Exception exception)
        {
            ErrorText.Text = exception.Message;
            ErrorBanner.Visibility = Visibility.Visible;
        }
        finally
        {
            isSaving = false;
            SetInputsEnabled(true);
        }
    }

    private void SetInputsEnabled(bool enabled)
    {
        NewCodeBox.IsEnabled = enabled;
        NewNameBox.IsEnabled = enabled;
        SexComboBox.IsEnabled = enabled;
        DialogAgeBox.IsEnabled = enabled;
        SaveButton.IsEnabled = enabled;
        CancelButton.IsEnabled = enabled;
    }
}
