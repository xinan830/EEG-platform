using System.Net.Http;
using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Montages.ViewModels;

namespace BrainPlatform.Desktop.Modules.Montages.Views;

public partial class MontageDirectionWindow : Window
{
    public MontageDirectionWindow(MontageConfigurationWorkspaceViewModel workspace, IElectrodeLocationClient? locationClient = null)
    {
        ArgumentNullException.ThrowIfNull(workspace);
        InitializeComponent();
        var configuration = workspace.DraftChannelConfiguration
            ?? throw new InvalidOperationException("请先选择导联适用的通道配置。");
        var averageLabels = workspace.AverageReferenceChannels
            .Where(option => option.IsIncluded)
            .Select(option => option.Label)
            .ToArray();
        var rows = workspace.DraftRows.Select(row => row.ToModel(averageLabels)).ToArray();
        var positions = MontageDirectionProjection.ConfiguredPositions(configuration);
        var missing = configuration.Channels
            .Where(channel => channel.EffectivePhysiologicalIdentity.IsEegPrimary)
            .Select(channel => channel.ElectrodeLabel.Trim())
            .Where(label => label.Length != 0 && !positions.ContainsKey(label))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        RenderDiagram();
        if (missing.Length == 0) return;
        if (locationClient is null)
        {
            DirectionStatus.Text = "标准电极位置服务未连接。图中仅显示已有位置。";
            return;
        }

        DirectionStatus.Text = "正在读取标准电极位置…";
        Loaded += LoadStandardPositions;

        async void LoadStandardPositions(object sender, RoutedEventArgs args)
        {
            Loaded -= LoadStandardPositions;
            using var cancellation = new CancellationTokenSource();
            void CancelLoad(object? sender, EventArgs args) => cancellation.Cancel();
            Closed += CancelLoad;
            try
            {
                var standard = await MontageDirectionProjection.ResolveStandardPositionsAsync(locationClient, missing, cancellation.Token);
                if (cancellation.IsCancellationRequested) return;
                foreach (var (label, position) in standard) positions.TryAdd(label, position);
                RenderDiagram();
            }
            catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
            catch (Exception exception) when (exception is HttpRequestException or JsonException or InvalidOperationException or OperationCanceledException)
            {
                DesktopLog.Error("montage_direction_position_resolution_failed", exception);
                if (!cancellation.IsCancellationRequested)
                    DirectionStatus.Text = "标准电极位置读取失败。图中仅显示已有位置，重新打开指向图可重试。";
            }
            finally { Closed -= CancelLoad; }
        }

        void RenderDiagram()
        {
            var arrows = MontageDirectionProjection.CreateArrows(positions, rows);
            DirectionMap.Arrows = arrows;
            DirectionMap.Points = positions.Select(item => new MontageDirectionPoint(item.Key, item.Value.X, item.Value.Y)).ToArray();
            var unresolved = missing.Where(label => !positions.ContainsKey(label)).ToArray();
            DirectionStatus.Text = unresolved.Length > 0
                ? $"无可用位置：{string.Join("、", unresolved)}"
                : arrows.Count == 0 ? "当前导联没有可绘制的指向关系。" : string.Empty;
            DirectionStatus.Visibility = string.IsNullOrEmpty(DirectionStatus.Text) ? Visibility.Collapsed : Visibility.Visible;
        }
    }
}
