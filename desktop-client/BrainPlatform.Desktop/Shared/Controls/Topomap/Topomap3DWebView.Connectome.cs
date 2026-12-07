using System.Text.Json;
using System.Text.Json.Serialization;
using System.Windows;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

public sealed record Topomap3DConnectomeEdge(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("target")] string Target,
    [property: JsonPropertyName("weight")] double Weight);

public sealed record Topomap3DConnectomePayload(
    [property: JsonPropertyName("metricLabel")] string MetricLabel,
    [property: JsonPropertyName("threshold")] double Threshold,
    [property: JsonPropertyName("edges")] IReadOnlyList<Topomap3DConnectomeEdge> Edges,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels);

public partial class Topomap3DWebView
{
    public static readonly DependencyProperty ConnectomeDataProperty = DependencyProperty.Register(
        nameof(ConnectomeData), typeof(Topomap3DConnectomePayload), typeof(Topomap3DWebView),
        new PropertyMetadata(null, OnConnectomeDataChanged));

    public Topomap3DConnectomePayload? ConnectomeData
    {
        get => (Topomap3DConnectomePayload?)GetValue(ConnectomeDataProperty);
        set => SetValue(ConnectomeDataProperty, value);
    }

    private static void OnConnectomeDataChanged(DependencyObject d, DependencyPropertyChangedEventArgs e) =>
        ((Topomap3DWebView)d).PostConnectomeData();

    internal void PostConnectomeData()
    {
        if (!viewerReady || usingFallback || WebView.CoreWebView2 is null) return;
        var msg = JsonSerializer.Serialize(
            new { type = "setConnectomeData", data = ConnectomeData },
            Topomap3DWebPayloadBuilder.CamelJsonOptions);
        WebView.CoreWebView2.PostWebMessageAsJson(msg);
    }
}
