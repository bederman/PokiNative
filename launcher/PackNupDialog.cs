using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace KarPurLauncher;

/// <summary>Dialog for packing NUP files from base game, update, and optional DLC files.</summary>
class PackNupDialog : Form
{
    private TableLayoutPanel layout;
    private TextBox baseBox, updateBox, outputBox;
    private ListBox dlcListBox;
    private TextBox dlcIdBox;
    private CheckBox compressCheckBox;
    private Button addDlcButton, removeDlcButton, browseBaseButton, browseUpdateButton, browseOutputButton;
    private Button packButton, cancelButton;
    private TextBox logBox;
    private ProgressBar progressBar;
    private Label statusLabel;
    private List<(string Path, ulong TitleId)> dlcFiles = new();
    private CancellationTokenSource? cancellationTokenSource;

    public PackNupDialog()
    {
        Text = "Pack NUP Archive";
        Width = 900;
        Height = 800;
        StartPosition = FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        BackColor = Theme.Back;
        try { Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!); } catch { }

        ClientSize = new Size(900, 720);
        Padding = new Padding(20);

        // Same file-row pattern as the launcher's Setup page: label | rounded Field | button, inside a Card.
        layout = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 3, BackColor = Theme.Card };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));

        baseBox = Theme.TextBox();
        updateBox = Theme.TextBox();
        outputBox = Theme.TextBox();
        var dlcFileBox = Theme.TextBox();
        dlcIdBox = Theme.TextBox();
        dlcIdBox.Text = "0x01008F6008C5F001";

        browseBaseButton = AddRow("Base game (.xci or .nsp)", new Field(baseBox), "Browse", Theme.GlyphFolder);
        browseBaseButton.Click += (_, _) => BrowseFile(baseBox, "Game files|*.xci;*.nsp");
        browseUpdateButton = AddRow("Update (.nsp)", new Field(updateBox), "Browse", Theme.GlyphFolder);
        browseUpdateButton.Click += (_, _) => BrowseFile(updateBox, "NSP files|*.nsp");

        dlcListBox = new ListBox
        {
            Dock = DockStyle.Fill, Height = 76, BackColor = Theme.Field, ForeColor = Theme.Text,
            BorderStyle = BorderStyle.None, Font = new Font("Segoe UI", 10f), IntegralHeight = false,
        };
        var dlcListHost = new Panel { Dock = DockStyle.Fill, Height = 84, Padding = new Padding(12, 8, 12, 8), BackColor = Theme.Field, Margin = new Padding(0, 4, 10, 4) };
        dlcListHost.Controls.Add(dlcListBox);
        removeDlcButton = AddRow("DLC added (optional)", dlcListHost, "Remove", "");
        removeDlcButton.Click += (_, _) => RemoveDlc();

        var browseDlcButton = AddRow("Add DLC (.nsp)", new Field(dlcFileBox), "Browse", Theme.GlyphFolder);
        browseDlcButton.Click += (_, _) => BrowseFile(dlcFileBox, "NSP files|*.nsp");
        addDlcButton = AddRow("DLC title ID (hex)", new Field(dlcIdBox), "Add DLC", "");
        addDlcButton.Click += (_, _) => AddDlc(dlcFileBox);

        browseOutputButton = AddRow("Output (.nup)", new Field(outputBox), "Browse", Theme.GlyphFolder);
        browseOutputButton.Click += (_, _) => BrowseFolder(outputBox);

        var card = new Card { Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink };
        card.Controls.Add(layout);

        compressCheckBox = new CheckBox { Text = "Compress with zstd", AutoSize = true, ForeColor = Theme.Text, BackColor = Theme.Back, Location = new Point(2, 14) };
        var logLabel = Theme.Label("Log", 10f, muted: true);
        logLabel.Location = new Point(200, 15);
        var optionsRow = new Panel { Dock = DockStyle.Top, Height = 44, BackColor = Theme.Back };
        optionsRow.Controls.Add(compressCheckBox);
        optionsRow.Controls.Add(logLabel);

        logBox = new TextBox
        {
            Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, WordWrap = true,
            BackColor = Theme.Field, ForeColor = Theme.Muted, BorderStyle = BorderStyle.None, Font = new Font("Cascadia Mono", 8.5f),
        };
        var logHost = new Panel { Dock = DockStyle.Fill, Padding = new Padding(12), BackColor = Theme.Field };
        logHost.Controls.Add(logBox);

        statusLabel = Theme.Label("Ready to pack NUP", 9.5f, muted: true);
        statusLabel.Location = new Point(2, 22);
        progressBar = new ProgressBar { Style = ProgressBarStyle.Marquee, Height = 4, Dock = DockStyle.Top, Visible = false };

        packButton = Theme.Button("Pack NUP", true, "");
        packButton.Click += (_, _) => PackNup();
        cancelButton = Theme.Button("Cancel", glyph: "");
        cancelButton.Click += (_, _) => Close();
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Right, AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, BackColor = Theme.Back };
        packButton.Margin = new Padding(0, 0, 12, 0);
        cancelButton.Margin = new Padding(0);
        buttons.Controls.Add(packButton);
        buttons.Controls.Add(cancelButton);
        var bottom = new Panel { Dock = DockStyle.Bottom, Height = 64, BackColor = Theme.Back, Padding = new Padding(0, 12, 0, 0) };
        bottom.Controls.Add(buttons);
        bottom.Controls.Add(statusLabel);

        // Fill first, then the docked edges, so the log takes whatever space is left.
        Controls.Add(logHost);
        Controls.Add(progressBar);
        Controls.Add(bottom);
        Controls.Add(optionsRow);
        Controls.Add(card);
    }

    // One grid row: label, field and button, spaced like the Setup page.
    private Button AddRow(string label, Control field, string buttonText, string glyph)
    {
        int row = layout.RowCount++;
        var l = Theme.Label(label);
        l.Margin = new Padding(14, 16, 16, 0);
        layout.Controls.Add(l, 0, row);
        layout.Controls.Add(field, 1, row);
        var b = Theme.Button(buttonText, glyph: glyph);
        b.Margin = new Padding(0, 4, 14, 4);
        layout.Controls.Add(b, 2, row);
        return b;
    }

    private void BrowseFile(TextBox textBox, string filter)
    {
        using var dialog = new OpenFileDialog { Filter = filter };
        if (dialog.ShowDialog(this) == DialogResult.OK)
            textBox.Text = dialog.FileName;
    }

    private void BrowseFolder(TextBox textBox)
    {
        using var dialog = new SaveFileDialog { Filter = "NUP files|*.nup", DefaultExt = "nup" };
        if (dialog.ShowDialog(this) == DialogResult.OK)
            textBox.Text = dialog.FileName;
    }

    private void AddDlc(TextBox fileBox)
    {
        string filePath = fileBox.Text.Trim();
        string idText = dlcIdBox.Text.Trim();

        if (string.IsNullOrEmpty(filePath) || !File.Exists(filePath))
        {
            MessageBox.Show(this, "Please select a valid DLC file", "Invalid DLC", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (!ulong.TryParse(idText.Replace("0x", ""), System.Globalization.NumberStyles.HexNumber, null, out var titleId))
        {
            MessageBox.Show(this, "Invalid title ID format (use hex, e.g., 0x01008F6008C5F001)", "Invalid Title ID", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        dlcFiles.Add((filePath, titleId));
        RefreshDlcList();
        fileBox.Clear();
        dlcIdBox.Text = "0x01008F6008C5F001";
    }

    private void RemoveDlc()
    {
        if (dlcListBox.SelectedIndex >= 0)
        {
            dlcFiles.RemoveAt(dlcListBox.SelectedIndex);
            RefreshDlcList();
        }
    }

    private void RefreshDlcList()
    {
        dlcListBox.Items.Clear();
        foreach (var (path, id) in dlcFiles)
            dlcListBox.Items.Add($"{Path.GetFileName(path)} ({id:X016})");
    }

    private void PackNup()
    {
        string basePath = baseBox.Text.Trim();
        string updatePath = updateBox.Text.Trim();
        string outputPath = outputBox.Text.Trim();

        if (string.IsNullOrEmpty(basePath) || !File.Exists(basePath))
        {
            MessageBox.Show(this, "Please select a valid base game file", "Invalid Base Game", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (string.IsNullOrEmpty(updatePath) || !File.Exists(updatePath))
        {
            MessageBox.Show(this, "Please select a valid update file", "Invalid Update", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (string.IsNullOrEmpty(outputPath))
        {
            MessageBox.Show(this, "Please specify an output file path", "Invalid Output", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        // Disable controls
        packButton.Enabled = false;
        cancelButton.Enabled = false;
        progressBar.Visible = true;
        logBox.Clear();

        // Start packing in background
        cancellationTokenSource = new CancellationTokenSource();
        _ = Task.Run(() => RunPacking(basePath, updatePath, outputPath, compressCheckBox.Checked, cancellationTokenSource.Token));
    }

    private async Task RunPacking(string basePath, string updatePath, string outputPath, bool compress, CancellationToken cancellation)
    {
        try
        {
            Log("Starting NUP packing...");
            
            // Build command line
            var args = new StringBuilder();
            args.Append($"\"{outputPath}\" ");
            args.Append($"--base \"{basePath}\" ");
            args.Append($"--update \"{updatePath}\" ");
            
            if (dlcFiles.Count > 0)
            {
                args.Append("--dlc ");
                foreach (var (path, _) in dlcFiles)
                    args.Append($"\"{path}\" ");
                
                args.Append("--dlc-id ");
                foreach (var (_, id) in dlcFiles)
                    args.Append($"0x{id:X016} ");
            }
            
            if (compress)
                args.Append("--compress ");
            
            // Find Python
            string pythonPath = FindPython();
            if (string.IsNullOrEmpty(pythonPath))
                throw new Exception("Python not found; ensure Python 3.11+ is installed");
            
            string toolPath = Path.Combine(Path.GetDirectoryName(pythonPath) ?? "", "..", "tools", "pack_nup.py");
            if (!File.Exists(toolPath))
                toolPath = "tools/pack_nup.py";
            
            Log($"Python: {pythonPath}");
            Log($"Tool: {toolPath}");
            Log($"Command: {args}");
            Log("");
            
            // Run Python tool
            var psi = new ProcessStartInfo(pythonPath, $"{toolPath} {args}")
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
            };
            
            using var process = Process.Start(psi);
            if (process == null)
                throw new Exception("Failed to start Python process");
            
            using var cancellationRegistration = cancellation.Register(() =>
            {
                try { process.Kill(entireProcessTree: true); }
                catch { }
            });
            
            // Read output line by line
            while (!process.StandardOutput.EndOfStream)
            {
                string? line = process.StandardOutput.ReadLine();
                if (line != null)
                    BeginInvoke(() => logBox.AppendText(line + Environment.NewLine));
            }
            
            string errors = process.StandardError.ReadToEnd();
            if (!string.IsNullOrEmpty(errors))
                BeginInvoke(() => logBox.AppendText(errors + Environment.NewLine));
            
            process.WaitForExit();
            
            BeginInvoke(() =>
            {
                if (process.ExitCode == 0)
                {
                    Log("");
                    Log("✓ NUP packing completed successfully!");
                    statusLabel.Text = "NUP packed successfully";
                    statusLabel.ForeColor = System.Drawing.Color.LimeGreen;
                    
                    // Save log to file
                    string logPath = Path.ChangeExtension(outputPath, ".log");
                    File.WriteAllText(logPath, logBox.Text);
                    Log($"Log saved to: {logPath}");
                }
                else
                {
                    Log("");
                    Log($"✗ Packing failed with exit code {process.ExitCode}");
                    statusLabel.Text = "Packing failed";
                    statusLabel.ForeColor = System.Drawing.Color.Red;
                }
                
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Text = "Close";
                cancelButton.Enabled = true;
            });
        }
        catch (OperationCanceledException)
        {
            BeginInvoke(() =>
            {
                Log("Packing cancelled by user");
                statusLabel.Text = "Cancelled";
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Enabled = true;
            });
        }
        catch (Exception e)
        {
            BeginInvoke(() =>
            {
                Log($"✗ Error: {e.Message}");
                statusLabel.Text = "Error occurred";
                statusLabel.ForeColor = System.Drawing.Color.Red;
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Enabled = true;
            });
        }
    }

    private string? FindPython()
    {
        // Try common Python installations
        var candidates = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Python314", "python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Python313", "python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Python", "Python314", "python.exe"),
            "python",
        };

        foreach (var candidate in candidates)
        {
            if (File.Exists(candidate))
                return candidate;
            
            // Check PATH
            try
            {
                var psi = new ProcessStartInfo("where", candidate) { UseShellExecute = false, RedirectStandardOutput = true, CreateNoWindow = true };
                using var p = Process.Start(psi);
                if (p != null)
                {
                    string result = p.StandardOutput.ReadToEnd().Trim();
                    if (!string.IsNullOrEmpty(result))
                        return result;
                }
            }
            catch { }
        }

        return null;
    }

    private void Log(string message)
    {
        BeginInvoke(() =>
        {
            logBox.AppendText($"[{DateTime.Now:HH:mm:ss}] {message}{Environment.NewLine}");
        });
    }
}
