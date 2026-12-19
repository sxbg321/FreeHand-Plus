using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Threading;
using System.Windows.Forms;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal sealed partial class Host
{
    private bool capturing;

    private Map CaptureScreen()
    {
        if (capturing || closing || Smoke != null) return new Map { { "cancelled", true } };
        capturing = true;
        bool wasVisible = Visible && WindowState != FormWindowState.Minimized;
        try
        {
            if (wasVisible)
            {
                Hide();
                Application.DoEvents();
                Thread.Sleep(160);
            }
            Rectangle bounds = SystemInformation.VirtualScreen;
            if (bounds.Width <= 0 || bounds.Height <= 0) return new Map { { "cancelled", true } };
            using (var full = new Bitmap(bounds.Width, bounds.Height, PixelFormat.Format32bppArgb))
            {
                using (var g = Graphics.FromImage(full))
                {
                    g.CopyFromScreen(bounds.Left, bounds.Top, 0, 0, bounds.Size, CopyPixelOperation.SourceCopy);
                }
                using (var snip = new SnipForm(full, bounds, prefs.Text("language", "zh") == "zh"))
                {
                    if (snip.ShowDialog() != DialogResult.OK || snip.ResultBytes == null)
                        return new Map { { "cancelled", true } };
                    string stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss");
                    return new Map {
                        { "name", "snip-" + stamp + ".png" },
                        { "data", Convert.ToBase64String(snip.ResultBytes) },
                        { "width", snip.ResultWidth },
                        { "height", snip.ResultHeight },
                    };
                }
            }
        }
        finally
        {
            capturing = false;
            if (!closing && wasVisible) Reveal();
        }
    }

    private void TriggerGlobalCapture()
    {
        if (capturing || closing || Smoke != null) return;
        var result = CaptureScreen();
        if (result == null || result.Flag("cancelled")) return;
        Reveal();
        if (Core != null && service.Trusted(Core.Source))
            Core.PostWebMessageAsJson(Data.Json().Serialize(new { command = "capture", value = result }));
    }
}

internal sealed class SnipForm : Form
{
    private enum ToolKind { None, Rect, Arrow, Pen, Mosaic }

    private sealed class Annotation
    {
        public ToolKind Kind;
        public Point Start;
        public Point End;
        public List<Point> Points;
    }

    private readonly Bitmap screen;
    private readonly bool zh;
    private readonly List<Annotation> items = new List<Annotation>();
    private readonly Panel bar = new Panel();
    private readonly Dictionary<ToolKind, Button> toolButtons = new Dictionary<ToolKind, Button>();

    private Rectangle selection = Rectangle.Empty;
    private bool selecting;
    private bool drawing;
    private Point anchor;
    private ToolKind tool = ToolKind.Rect;
    private Annotation active;

    public byte[] ResultBytes { get; private set; }
    public int ResultWidth { get; private set; }
    public int ResultHeight { get; private set; }

    public SnipForm(Bitmap fullScreen, Rectangle bounds, bool chinese)
    {
        screen = fullScreen;
        zh = chinese;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        Bounds = bounds;
        TopMost = true;
        ShowInTaskbar = false;
        DoubleBuffered = true;
        KeyPreview = true;
        Cursor = Cursors.Cross;
        BuildToolbar();
    }

    private void BuildToolbar()
    {
        bar.AutoSize = true;
        bar.AutoSizeMode = AutoSizeMode.GrowAndShrink;
        bar.BackColor = Color.FromArgb(24, 24, 27);
        bar.Padding = new Padding(6, 5, 6, 5);
        bar.Visible = false;
        var flow = new FlowLayoutPanel {
            AutoSize = true, WrapContents = false, Margin = Padding.Empty, Padding = Padding.Empty,
            BackColor = Color.Transparent
        };
        flow.Controls.Add(MakeToolButton(ToolKind.Rect, zh ? "矩形" : "Rect"));
        flow.Controls.Add(MakeToolButton(ToolKind.Arrow, zh ? "箭头" : "Arrow"));
        flow.Controls.Add(MakeToolButton(ToolKind.Pen, zh ? "画笔" : "Pen"));
        flow.Controls.Add(MakeToolButton(ToolKind.Mosaic, zh ? "打码" : "Mosaic"));
        flow.Controls.Add(MakeActionButton(zh ? "撤销" : "Undo", false, UndoLast));
        flow.Controls.Add(MakeActionButton(zh ? "取消" : "Cancel", false, () => {
            DialogResult = DialogResult.Cancel;
            Close();
        }));
        flow.Controls.Add(MakeActionButton(zh ? "完成入稿" : "To Draft", true, ConfirmCapture));
        bar.Controls.Add(flow);
        Controls.Add(bar);
        UpdateToolStyles();
    }

    private Button MakeToolButton(ToolKind kind, string label)
    {
        var btn = new Button {
            Text = label, AutoSize = true, FlatStyle = FlatStyle.Flat, ForeColor = Color.White,
            BackColor = Color.FromArgb(39, 39, 42), Margin = new Padding(2, 0, 2, 0),
            Padding = new Padding(6, 2, 6, 2), Cursor = Cursors.Hand
        };
        btn.FlatAppearance.BorderSize = 1;
        btn.FlatAppearance.BorderColor = Color.FromArgb(63, 63, 70);
        btn.Click += (s, e) => { tool = kind; UpdateToolStyles(); };
        toolButtons[kind] = btn;
        return btn;
    }

    private static Button MakeActionButton(string label, bool primary, Action onClick)
    {
        var btn = new Button {
            Text = label, AutoSize = true, FlatStyle = FlatStyle.Flat, ForeColor = Color.White,
            BackColor = primary ? Color.FromArgb(37, 99, 235) : Color.FromArgb(39, 39, 42),
            Margin = new Padding(4, 0, 2, 0), Padding = new Padding(8, 2, 8, 2), Cursor = Cursors.Hand
        };
        btn.FlatAppearance.BorderSize = 1;
        btn.FlatAppearance.BorderColor = primary ? Color.FromArgb(59, 130, 246) : Color.FromArgb(63, 63, 70);
        btn.Click += (s, e) => onClick();
        return btn;
    }

    private void UpdateToolStyles()
    {
        foreach (var pair in toolButtons)
        {
            bool on = pair.Key == tool;
            pair.Value.BackColor = on ? Color.FromArgb(220, 38, 38) : Color.FromArgb(39, 39, 42);
            pair.Value.FlatAppearance.BorderColor = on ? Color.FromArgb(248, 113, 113) : Color.FromArgb(63, 63, 70);
        }
    }

    private void PositionToolbar()
    {
        if (selection.Width < 8 || selection.Height < 8) { bar.Visible = false; return; }
        bar.Visible = true;
        bar.PerformLayout();
        int x = Math.Max(8, Math.Min(selection.Right - bar.Width, ClientSize.Width - bar.Width - 8));
        int y = selection.Bottom + 8;
        if (y + bar.Height > ClientSize.Height - 8)
            y = Math.Max(8, selection.Top - bar.Height - 8);
        bar.Location = new Point(x, y);
        bar.BringToFront();
    }

    private void UndoLast()
    {
        if (items.Count > 0) { items.RemoveAt(items.Count - 1); Invalidate(); }
    }

    private static Rectangle Normalize(Point a, Point b)
    {
        return Rectangle.FromLTRB(Math.Min(a.X, b.X), Math.Min(a.Y, b.Y), Math.Max(a.X, b.X), Math.Max(a.Y, b.Y));
    }

    private Point ClampToSelection(Point p)
    {
        return new Point(Math.Max(selection.Left, Math.Min(p.X, selection.Right - 1)),
                         Math.Max(selection.Top, Math.Min(p.Y, selection.Bottom - 1)));
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        if (e.KeyCode == Keys.Escape)
        {
            DialogResult = DialogResult.Cancel;
            Close();
            return;
        }
        if (e.KeyCode == Keys.Enter && selection.Width >= 8 && selection.Height >= 8)
        {
            ConfirmCapture();
            return;
        }
        if (e.Control && e.KeyCode == Keys.Z) { UndoLast(); return; }
        base.OnKeyDown(e);
    }

    protected override void OnMouseDown(MouseEventArgs e)
    {
        if (e.Button == MouseButtons.Right)
        {
            if (selection.Width > 0)
            {
                selection = Rectangle.Empty;
                items.Clear();
                bar.Visible = false;
                Invalidate();
            }
            else
            {
                DialogResult = DialogResult.Cancel;
                Close();
            }
            return;
        }
        if (e.Button != MouseButtons.Left) return;
        if (selection.Width >= 8 && selection.Height >= 8 && selection.Contains(e.Location))
        {
            drawing = true;
            Point pt = ClampToSelection(e.Location);
            active = new Annotation { Kind = tool, Start = pt, End = pt, Points = new List<Point> { pt } };
            items.Add(active);
            Invalidate();
            return;
        }
        selecting = true;
        items.Clear();
        bar.Visible = false;
        anchor = e.Location;
        selection = new Rectangle(anchor, Size.Empty);
        Invalidate();
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (selecting)
        {
            selection = Normalize(anchor, e.Location);
            Invalidate();
            return;
        }
        if (drawing && active != null)
        {
            Point pt = ClampToSelection(e.Location);
            active.End = pt;
            if (active.Kind == ToolKind.Pen || active.Kind == ToolKind.Mosaic) active.Points.Add(pt);
            Invalidate();
        }
    }

    protected override void OnMouseUp(MouseEventArgs e)
    {
        if (e.Button != MouseButtons.Left) return;
        if (selecting)
        {
            selecting = false;
            selection = Normalize(anchor, e.Location);
            if (selection.Width < 8 || selection.Height < 8) selection = Rectangle.Empty;
            PositionToolbar();
            Invalidate();
            return;
        }
        if (drawing)
        {
            drawing = false;
            active = null;
            Invalidate();
        }
    }

    protected override void OnMouseDoubleClick(MouseEventArgs e)
    {
        if (e.Button == MouseButtons.Left && selection.Width >= 8 && selection.Height >= 8
            && selection.Contains(e.Location))
            ConfirmCapture();
    }

    private static void DrawMosaicRegion(Graphics g, Bitmap source, Rectangle region, int offsetX, int offsetY)
    {
        const int block = 10;
        Rectangle clamped = Rectangle.Intersect(region, new Rectangle(0, 0, source.Width, source.Height));
        if (clamped.Width <= 0 || clamped.Height <= 0) return;
        for (int y = clamped.Top; y < clamped.Bottom; y += block)
        {
            for (int x = clamped.Left; x < clamped.Right; x += block)
            {
                int w = Math.Min(block, clamped.Right - x);
                int h = Math.Min(block, clamped.Bottom - y);
                Color sample = source.GetPixel(x + w / 2, y + h / 2);
                using (var brush = new SolidBrush(sample))
                    g.FillRectangle(brush, x - offsetX, y - offsetY, w, h);
            }
        }
    }

    private void RenderAnnotations(Graphics g, int offsetX, int offsetY)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias;
        foreach (var item in items)
        {
            if (item.Kind == ToolKind.Mosaic)
            {
                Rectangle box = Normalize(item.Start, item.End);
                if (box.Width < 4 && box.Height < 4 && item.Points.Count > 1)
                {
                    foreach (var p in item.Points)
                        DrawMosaicRegion(g, screen, new Rectangle(p.X - 10, p.Y - 10, 20, 20), offsetX, offsetY);
                }
                else
                {
                    DrawMosaicRegion(g, screen, box, offsetX, offsetY);
                }
            }
            else if (item.Kind == ToolKind.Rect)
            {
                Rectangle r = Normalize(item.Start, item.End);
                r.Offset(-offsetX, -offsetY);
                using (var pen = new Pen(Color.FromArgb(239, 68, 68), 3f))
                    g.DrawRectangle(pen, r);
            }
            else if (item.Kind == ToolKind.Arrow)
            {
                Point a = new Point(item.Start.X - offsetX, item.Start.Y - offsetY);
                Point b = new Point(item.End.X - offsetX, item.End.Y - offsetY);
                using (var pen = new Pen(Color.FromArgb(239, 68, 68), 3.2f))
                {
                    pen.CustomEndCap = new AdjustableArrowCap(5f, 6f, true);
                    g.DrawLine(pen, a, b);
                }
            }
            else if (item.Kind == ToolKind.Pen && item.Points.Count > 1)
            {
                var pts = new Point[item.Points.Count];
                for (int i = 0; i < item.Points.Count; i++)
                    pts[i] = new Point(item.Points[i].X - offsetX, item.Points[i].Y - offsetY);
                using (var pen = new Pen(Color.FromArgb(239, 68, 68), 3f))
                {
                    pen.StartCap = LineCap.Round;
                    pen.EndCap = LineCap.Round;
                    pen.LineJoin = LineJoin.Round;
                    g.DrawLines(pen, pts);
                }
            }
        }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.DrawImageUnscaled(screen, 0, 0);
        using (var dim = new SolidBrush(Color.FromArgb(115, 0, 0, 0)))
        {
            if (selection.Width > 0 && selection.Height > 0)
            {
                g.FillRectangle(dim, 0, 0, ClientSize.Width, selection.Top);
                g.FillRectangle(dim, 0, selection.Bottom, ClientSize.Width, ClientSize.Height - selection.Bottom);
                g.FillRectangle(dim, 0, selection.Top, selection.Left, selection.Height);
                g.FillRectangle(dim, selection.Right, selection.Top,
                                ClientSize.Width - selection.Right, selection.Height);
                RenderAnnotations(g, 0, 0);
                using (var border = new Pen(Color.FromArgb(59, 130, 246), 2f))
                    g.DrawRectangle(border, selection);
                string badge = selection.Width + " × " + selection.Height;
                using (var font = new Font("Segoe UI", 9f, FontStyle.Bold))
                {
                    SizeF sz = g.MeasureString(badge, font);
                    int bx = selection.Left;
                    int by = Math.Max(4, selection.Top - (int)sz.Height - 8);
                    using (var bg = new SolidBrush(Color.FromArgb(215, 24, 24, 27)))
                        g.FillRectangle(bg, bx, by, sz.Width + 10, sz.Height + 4);
                    g.DrawString(badge, font, Brushes.White, bx + 5, by + 2);
                }
            }
            else
            {
                g.FillRectangle(dim, ClientRectangle);
                string tip = zh ? "拖动选择截屏区域 · Esc 取消" : "Drag to select screen region · Esc to cancel";
                using (var font = new Font("Segoe UI", 12f, FontStyle.Bold))
                {
                    SizeF sz = g.MeasureString(tip, font);
                    float tx = (ClientSize.Width - sz.Width) / 2f;
                    float ty = 32f;
                    using (var bg = new SolidBrush(Color.FromArgb(200, 24, 24, 27)))
                        g.FillRectangle(bg, tx - 14, ty - 8, sz.Width + 28, sz.Height + 16);
                    g.DrawString(tip, font, Brushes.White, tx, ty);
                }
            }
        }
    }

    private void ConfirmCapture()
    {
        if (selection.Width < 8 || selection.Height < 8) return;
        Rectangle clip = Rectangle.Intersect(selection, new Rectangle(0, 0, screen.Width, screen.Height));
        if (clip.Width < 8 || clip.Height < 8) return;
        using (var cropped = new Bitmap(clip.Width, clip.Height, PixelFormat.Format32bppArgb))
        {
            using (var g = Graphics.FromImage(cropped))
            {
                g.DrawImage(screen, new Rectangle(0, 0, clip.Width, clip.Height), clip, GraphicsUnit.Pixel);
                RenderAnnotations(g, clip.Left, clip.Top);
            }
            byte[] png = EncodeUnderLimit(cropped, 3800000);
            ResultBytes = png;
            ResultWidth = cropped.Width;
            ResultHeight = cropped.Height;
        }
        DialogResult = DialogResult.OK;
        Close();
    }

    private static byte[] EncodeUnderLimit(Bitmap bitmap, int maxBytes)
    {
        byte[] data = SavePng(bitmap);
        if (data.Length <= maxBytes) return data;
        double scale = Math.Sqrt((double)maxBytes / data.Length) * 0.9;
        int nw = Math.Max(64, (int)(bitmap.Width * scale));
        int nh = Math.Max(64, (int)(bitmap.Height * scale));
        using (var resized = new Bitmap(nw, nh, PixelFormat.Format32bppArgb))
        {
            using (var g = Graphics.FromImage(resized))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.DrawImage(bitmap, 0, 0, nw, nh);
            }
            return SavePng(resized);
        }
    }

    private static byte[] SavePng(Bitmap bitmap)
    {
        using (var ms = new MemoryStream())
        {
            bitmap.Save(ms, ImageFormat.Png);
            return ms.ToArray();
        }
    }
}
