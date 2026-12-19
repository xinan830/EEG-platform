using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

namespace BrainPlatform.Desktop.Modules.Review.Views;

internal static class ComparisonPlots
{
    public static FrameworkElement Create(ComparisonMetricResultDto metric)
    {
        if (metric.Metric == "source_localization" && metric.Payload is { } data)
        {
            var grid = new System.Windows.Controls.Primitives.UniformGrid { Rows = 1, Height = 240 };
            foreach (var (key,label) in new[] { ("a","A"), ("b","B"), ("delta","B − A") })
            {
                var view = new SourceCortexWebViewControl();
                view.ShowComparison(data, key, label);
                grid.Children.Add(view);
            }
            return grid;
        }
        var canvas = new Canvas { Width = 960, Height = 185, Background = Brushes.White };
        if (metric.Metric == "psd" && metric.Payload is { } p) DrawSpectrum(canvas,p);
        else DrawMatrix(canvas,metric);
        return new Viewbox { Child = canvas, MaxHeight = 190, Stretch = Stretch.Uniform };
    }

    private static void Add(Canvas c, FrameworkElement child, double x, double y)
    {
        Canvas.SetLeft(child,x);
        Canvas.SetTop(child,y);
        c.Children.Add(child);
    }

    private static void Label(Canvas c,string title,double x,double y,Brush? ink = null) =>
        Add(c,new TextBlock { Text = title, FontSize = 12, Foreground = ink ?? Brushes.SlateGray },x,y);

    private static void DrawSpectrum(Canvas c, JsonElement p)
    {
        var hz = p.GetProperty("freqs_hz").Deserialize<double[]>()!;
        var curves = new[] {"mean_psd_a_uv2_hz","mean_psd_b_uv2_hz","mean_delta_uv2_hz"}
            .Select(k => p.GetProperty(k).Deserialize<double?[]>()!).ToArray();
        var inks = new[] { Brushes.RoyalBlue, Brushes.DarkOrange, Brushes.DarkViolet };
        var values = curves.SelectMany(x=>x).OfType<double>().ToArray();
        var min = Math.Min(0, values.Min());
        var max = Math.Max(0, values.Max());
        double Y(double value) => 157 - 126 * ((value-min) / Math.Max(max-min, double.Epsilon));
        Label(c,"A",100,4,inks[0]);
        Label(c,"B",135,4,inks[1]);
        Label(c,"B − A",170,4,inks[2]);
        Label(c,"配对通道平均 PSD   μV²/Hz",245,4);
        Label(c,$"{max:G4}",4,22);
        Label(c,$"{min:G4}",4,148);
        Label(c,$"{hz[0]:G4} Hz",74,163);
        Label(c,$"{hz[^1]:G4} Hz",891,163);
        Add(c,new Line { X2=850,Stroke=Brushes.LightGray },75,Y(0));
        for(int j=0;j<3;j++)
        {
            var path = new StreamGeometry();
            using(var g=path.Open())
            {
                bool gap = true;
                for(int i=0;i<hz.Length;i++)
                {
                    if(curves[j][i] is not double value) { gap=true; continue; }
                    var point = new Point(75+850*(hz[i]-hz[0])/(hz[^1]-hz[0]),Y(value));
                    if(gap) g.BeginFigure(point,false,false);
                    else g.LineTo(point,true,false);
                    gap=false;
                }
            }
            Add(c,new System.Windows.Shapes.Path { Data=path, Stroke=inks[j], StrokeThickness=1.6 },0,0);
        }
    }

    private static void DrawMatrix(Canvas c, ComparisonMetricResultDto m)
    {
        var network = m.Metric == "connectivity";
        var cells = m.Rows.Select(r => (
            X:r.GetProperty("channel").GetString()!,
            Y:r.GetProperty("band").GetString()!,
            Values:new[]{"a","b","delta"}.Select(k=>r.GetProperty(k).Deserialize<double?>()).ToArray()))
            .Where(r=>m.Metric!="specparam" || r.Y=="aperiodic_exponent").ToArray();
        if(cells.Length==0) return;
        var xs = network ? m.Payload!.Value.GetProperty("channels").Deserialize<string[]>()!
                         : cells.Select(r=>r.X).Distinct().ToArray();
        var ys = network ? xs : cells.Select(r=>r.Y).Distinct().ToArray();
        double w=238d/xs.Length, h=133d/ys.Length;
        var scale = cells.SelectMany(r=>r.Values.Take(2)).OfType<double>().Select(Math.Abs).DefaultIfEmpty().Max();
        var diff = cells.Select(r=>r.Values[2]).OfType<double>().Select(Math.Abs).DefaultIfEmpty().Max();
        bool signed = cells.Any(r=>r.Values.Take(2).Any(x=>x<0));
        for(int j=0;j<3;j++)
        {
            var bound = j==2 ? diff : scale;
            var x0=320*j+69;
            var title = new[]{"A","B","B − A"}[j];
            Label(c,$"{title}   {(j==2 || signed ? "±" : "0 … ")}{bound:G4}  {m.Unit}",x0,2);
            for(int i=0;i<xs.Length;i+=Math.Max(1,(int)Math.Ceiling(28/w))) Label(c,xs[i],x0+i*w,163);
            for(int i=0;i<ys.Length;i+=Math.Max(1,(int)Math.Ceiling(15/h)))
                Label(c,ys[i]=="aperiodic_exponent"?"指数":ys[i],x0-65,24+i*h);
            foreach(var cell in cells)
            {
                var pair=network?cell.X.Split('-'):[cell.X,cell.Y];
                int x=Array.IndexOf(xs,pair[0]), y=Array.IndexOf(ys,pair[1]);
                if(x<0 || y<0) continue;
                var value=cell.Values[j];
                var t=(byte)(245-200*Math.Clamp(Math.Abs(value??0)/Math.Max(double.Epsilon,bound),0,1));
                var color=value is null?Colors.LightGray:value<0?Color.FromRgb(t,t,245):Color.FromRgb(245,t,t);
                void Paint(int col,int row) => Add(c,new Rectangle { Width=w, Height=h,
                    Fill=new SolidColorBrush(color), ToolTip=$"{title}  {cell.X}  {cell.Y}  {value?.ToString("G6")??"不可用"}" },
                    x0+col*w,24+row*h);
                Paint(x,y);
                if(network) Paint(y,x);
            }
        }
    }
}
