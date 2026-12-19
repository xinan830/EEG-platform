using System.Collections.Concurrent;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Shared.Controls.Topomap;
using Microsoft.Web.WebView2.Core;

namespace BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

public partial class SourceCortexWebViewControl : UserControl
{
    private const string VirtualHostName = "sourceloc3d.local";
    private const string ViewerUrl = $"https://{VirtualHostName}/source_viewer.html";
    private static readonly object EnvironmentGate = new();
    private static Task<CoreWebView2Environment>? sharedEnvironmentTask;

    public static readonly DependencyProperty SurfaceGeometryProperty = DependencyProperty.Register(
        nameof(SurfaceGeometry), typeof(SourceSurfaceGeometry), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(null, OnInputChanged));

    public static readonly DependencyProperty RawCortexJsonProperty = DependencyProperty.Register(
        nameof(RawCortexJson), typeof(string), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(null, OnInputChanged));

    public static readonly DependencyProperty ResponseProperty = DependencyProperty.Register(
        nameof(Response), typeof(SourceLocalizationResponse), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(null, OnInputChanged));

    public static readonly DependencyProperty IsAnalysisStaleProperty = DependencyProperty.Register(
        nameof(IsAnalysisStale), typeof(bool), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(false, OnInputChanged));

    public bool IsAnalysisStale
    {
        get => (bool)GetValue(IsAnalysisStaleProperty);
        set => SetValue(IsAnalysisStaleProperty, value);
    }

    public static readonly DependencyProperty ActiveFrameIndexProperty = DependencyProperty.Register(
        nameof(ActiveFrameIndex), typeof(int), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(-1, OnInputChanged));

    public static readonly DependencyProperty GateStatusMessageProperty = DependencyProperty.Register(
        nameof(GateStatusMessage), typeof(string), typeof(SourceCortexWebViewControl),
        new PropertyMetadata("等待检查标准模板源定位门禁…", OnInputChanged));

    public static readonly DependencyProperty CompatibilityErrorProperty = DependencyProperty.Register(
        nameof(CompatibilityError), typeof(string), typeof(SourceCortexWebViewControl),
        new PropertyMetadata(string.Empty, OnInputChanged));

    private readonly ConcurrentDictionary<string, TaskCompletionSource<byte[]?>> pendingCaptures = new();
    private CancellationTokenSource? syncCts;
    private bool initStarted;
    private bool viewerReady;
    private bool usingFallback;
    private SourceCortexCanvasControl? fallbackCanvas;
    private string? sentScalpIdentity;
    private bool cortexSent;

    public SourceCortexWebViewControl()
    {
        InitializeComponent();
        WebView.DefaultBackgroundColor = System.Drawing.Color.FromArgb(255, 248, 250, 252);
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
    }

    public SourceSurfaceGeometry? SurfaceGeometry
    {
        get => (SourceSurfaceGeometry?)GetValue(SurfaceGeometryProperty);
        set => SetValue(SurfaceGeometryProperty, value);
    }

    public string? RawCortexJson
    {
        get => (string?)GetValue(RawCortexJsonProperty);
        set => SetValue(RawCortexJsonProperty, value);
    }

    public SourceLocalizationResponse? Response
    {
        get => (SourceLocalizationResponse?)GetValue(ResponseProperty);
        set => SetValue(ResponseProperty, value);
    }

    public int ActiveFrameIndex
    {
        get => (int)GetValue(ActiveFrameIndexProperty);
        set => SetValue(ActiveFrameIndexProperty, value);
    }

    public string GateStatusMessage
    {
        get => (string)GetValue(GateStatusMessageProperty);
        set => SetValue(GateStatusMessageProperty, value);
    }

    public string CompatibilityError
    {
        get => (string)GetValue(CompatibilityErrorProperty);
        set => SetValue(CompatibilityErrorProperty, value);
    }

    public async Task<byte[]?> CapturePngAsync(CancellationToken cancellationToken = default)
    {
        if (usingFallback && fallbackCanvas is not null)
        {
            var w = Math.Max(1, (int)Math.Ceiling(fallbackCanvas.ActualWidth));
            var h = Math.Max(1, (int)Math.Ceiling(fallbackCanvas.ActualHeight));
            var bmp = new RenderTargetBitmap(w, h, 96, 96, PixelFormats.Pbgra32);
            bmp.Render(fallbackCanvas);
            var enc = new PngBitmapEncoder();
            enc.Frames.Add(BitmapFrame.Create(bmp));
            using var ms = new MemoryStream();
            enc.Save(ms);
            return ms.ToArray();
        }
        if (!viewerReady || WebView.CoreWebView2 is null) return null;

        var reqId = Guid.NewGuid().ToString("N");
        var tcs = new TaskCompletionSource<byte[]?>(TaskCreationOptions.RunContinuationsAsynchronously);
        pendingCaptures[reqId] = tcs;
        using var reg = cancellationToken.Register(() => tcs.TrySetCanceled(cancellationToken));
        try
        {
            WebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { type = "capturePng", requestId = reqId }));
            var completed = await Task.WhenAny(tcs.Task, Task.Delay(TimeSpan.FromSeconds(5), cancellationToken));
            return completed == tcs.Task ? await tcs.Task : null;
        }
        finally
        {
            pendingCaptures.TryRemove(reqId, out _);
        }
    }

    private static void OnInputChanged(DependencyObject d, DependencyPropertyChangedEventArgs e) =>
        ((SourceCortexWebViewControl)d).ScheduleSync();

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        if (usingFallback) { SyncFallback(); return; }
        if (!initStarted) { initStarted = true; _ = InitializeWebViewAsync(); }
        else if (viewerReady) ScheduleSync();
    }

    private void OnUnloaded(object sender, RoutedEventArgs e)
    {
        CancelIndividual();
        syncCts?.Cancel();
        syncCts?.Dispose();
        syncCts = null;
    }

    private static Task<CoreWebView2Environment> GetSharedEnvironmentAsync()
    {
        lock (EnvironmentGate)
        {
            if (sharedEnvironmentTask is null || sharedEnvironmentTask.IsFaulted || sharedEnvironmentTask.IsCanceled)
            {
                var folder = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "BrainPlatform", "WebView2");
                Directory.CreateDirectory(folder);
                sharedEnvironmentTask = CoreWebView2Environment.CreateAsync(null, folder);
            }
            return sharedEnvironmentTask;
        }
    }

    private async Task InitializeWebViewAsync()
    {
        try
        {
            var assetsFolder = Path.Combine(AppContext.BaseDirectory, "Assets", "Topomap3D");
            if (!File.Exists(Path.Combine(assetsFolder, "source_viewer.html")) ||
                !File.Exists(Path.Combine(assetsFolder, "source_viewer.js")) ||
                !File.Exists(Path.Combine(assetsFolder, "vendor", "three.module.min.js")))
            {
                throw new FileNotFoundException("离线 Three.js 源定位渲染资源缺失。", assetsFolder);
            }
            var env = await GetSharedEnvironmentAsync();
            await WebView.EnsureCoreWebView2Async(env);
            var core = WebView.CoreWebView2;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.SetVirtualHostNameToFolderMapping(VirtualHostName, assetsFolder, CoreWebView2HostResourceAccessKind.Allow);
            core.WebMessageReceived += OnWebMessageReceived;
            core.Navigate(ViewerUrl);
        }
        catch (Exception ex)
        {
            DesktopLog.Error("source_loc_webview_init_failed", ex);
            ActivateFallback();
        }
    }

    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (e.Source != ViewerUrl) return;
        try
        {
            using var doc = JsonDocument.Parse(e.WebMessageAsJson);
            if (!doc.RootElement.TryGetProperty("type", out var typeEl)) return;
            var msgType = typeEl.GetString();
            if (msgType is "solveIndividual" or "cancelIndividual" or "registerMri")
            {
                HandleIndividual(msgType, doc.RootElement);
                return;
            }
            if (string.Equals(msgType, "ready", StringComparison.Ordinal))
            {
                viewerReady = true;
                StatusText.Visibility = Visibility.Collapsed;
                ScheduleSync();
            }
            else if (string.Equals(msgType, "capturedPng", StringComparison.Ordinal) &&
                     doc.RootElement.TryGetProperty("requestId", out var idEl) &&
                     doc.RootElement.TryGetProperty("dataUrl", out var urlEl))
            {
                var reqId = idEl.GetString() ?? string.Empty;
                var dataUrl = urlEl.GetString() ?? string.Empty;
                const string prefix = "data:image/png;base64,";
                if (pendingCaptures.TryRemove(reqId, out var tcs))
                {
                    var bytes = dataUrl.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                        ? Convert.FromBase64String(dataUrl[prefix.Length..])
                        : null;
                    tcs.TrySetResult(bytes);
                }
            }
        }
        catch (Exception ex) { DesktopLog.Warning($"source_loc_webview_msg_error={ex.Message}"); }
    }

    private void ActivateFallback()
    {
        usingFallback = true;
        WebView.Visibility = Visibility.Collapsed;
        StatusText.Visibility = Visibility.Collapsed;
        fallbackCanvas ??= new SourceCortexCanvasControl();
        FallbackHost.Content = fallbackCanvas;
        FallbackHost.Visibility = Visibility.Visible;
        SyncFallback();
    }

    private void SyncFallback()
    {
        if (fallbackCanvas is null) return;
        fallbackCanvas.SurfaceGeometry = SurfaceGeometry;
        fallbackCanvas.Response = Response;
        fallbackCanvas.ActiveFrameIndex = ActiveFrameIndex;
        fallbackCanvas.GateStatusMessage = GateStatusMessage;
        fallbackCanvas.CompatibilityError = CompatibilityError;
    }

    private string? comparisonJson;
    internal void ShowComparison(JsonElement payload, string key, string label)
    {
        if (payload.GetProperty("surface_id").GetString() != SourceSurfaceCompatibility.RequiredSurfaceId ||
            payload.GetProperty("vertex_mapping_id").GetString() != SourceSurfaceCompatibility.RequiredVertexMappingId)
            throw new InvalidOperationException("对比结果与当前皮层网格不匹配");
        comparisonJson = JsonSerializer.Serialize(new {
            type = "setSourceValues", comparison = true,
            valuesF32B64 = payload.GetProperty(key + "_values_f32_b64").GetString(),
            isDiverging = key == "delta", maxAbs = payload.GetProperty(key == "delta" ? "max_abs_delta" : "max_rms"),
            colorbarTitle = label + " RMS", frameLabel = label
        });
        ScheduleSync();
    }

    private void ScheduleSync()
    {
        if (IsAnalysisStale || Response is null) CancelIndividual();
        if (usingFallback) { SyncFallback(); return; }
        if (!IsLoaded || !viewerReady || WebView.CoreWebView2 is null) return;
        syncCts?.Cancel();
        syncCts?.Dispose();
        var cts = new CancellationTokenSource();
        syncCts = cts;
        if (IsAnalysisStale)
        {
            PostClearState("输入已变化，等待重新估计。", false);
            return;
        }
        _ = SyncSceneAsync(SurfaceGeometry, RawCortexJson, Response, ActiveFrameIndex, GateStatusMessage, CompatibilityError, cts, cts.Token);
    }

    private async Task SyncSceneAsync(
        SourceSurfaceGeometry? surface,
        string? rawCortexJson,
        SourceLocalizationResponse? response,
        int activeFrameIndex,
        string gateMessage,
        string compatError,
        CancellationTokenSource owner,
        CancellationToken token)
    {
        try
        {
            if (!string.IsNullOrWhiteSpace(compatError))
            {
                PostClearState(compatError, isError: true);
                return;
            }
            if (comparisonJson is null)
            {
                if (response is null || !response.Available)
                {
                    PostClearState(gateMessage, isError: false);
                    return;
                }
                var (ok, reason) = SourceSurfaceCompatibility.ValidateResponse(surface, response);
                if (!ok || surface is null)
                {
                    PostClearState(reason, isError: true);
                    return;
                }
            }

            if (string.IsNullOrEmpty(sentScalpIdentity))
            {
                var scalp = await Topomap3DModelProvider.GetScalpModelAsync(token);
                if (token.IsCancellationRequested || !ReferenceEquals(syncCts, owner) || WebView.CoreWebView2 is null) return;
                WebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { type = "setScalpModel", model = scalp }));
                sentScalpIdentity = $"{scalp.ModelId}|{scalp.ModelVersion}";
            }

            if (!cortexSent)
            {
                var cortexJson = string.IsNullOrWhiteSpace(rawCortexJson)
                    ? await Topomap3DModelProvider.GetCortexModelJsonAsync("fsaverage", token)
                    : rawCortexJson;
                if (token.IsCancellationRequested || !ReferenceEquals(syncCts, owner) || WebView.CoreWebView2 is null) return;
                WebView.CoreWebView2.PostWebMessageAsJson($"{{\"type\":\"setCortexModel\",\"model\":{cortexJson}}}");
                cortexSent = true;
            }

            if (comparisonJson is not null)
            {
                WebView.CoreWebView2.PostWebMessageAsJson(comparisonJson);
                return;
            }
            if (surface is null || response is null) return;
            var sel = SourceLocalizationBandOptions.ResolveDisplaySelection(response, activeFrameIndex);
            if (!sel.IsAvailable || string.IsNullOrWhiteSpace(sel.ValuesF32B64))
            {
                PostClearState(sel.UnavailableReason ?? "暂无有效皮层估计数组。", isError: false);
                return;
            }
            if (!SourceCortexCanvasControl.TryDecodeScores(sel.ValuesF32B64, surface.VertexCount, out _, out var decodeError))
            {
                PostClearState(decodeError, isError: true);
                return;
            }

            WebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new
            {
                type = "setSourceValues",
                snapshot = IndividualSession?.Snapshot,
                index = activeFrameIndex,
                valuesF32B64 = sel.ValuesF32B64,
                peakHemi = sel.PeakHemi,
                peakVertexIndex = sel.PeakVertexIndex,
                peakPositionMm = sel.PeakPositionMm,
                peakValue = sel.PeakValue,
                frameLabel = sel.FrameLabel,
                colorbarTitle = sel.ColorbarTitle,
                valueLabel = sel.ValueLabel,
            }));
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (token.IsCancellationRequested || !ReferenceEquals(syncCts, owner)) return;
            DesktopLog.Error("source_loc_webview_sync_failed", ex);
            ActivateFallback();
        }
    }

    private void PostClearState(string message, bool isError)
    {
        if (WebView.CoreWebView2 is null) return;
        WebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { type = "clearState", message, isError }));
    }
}
