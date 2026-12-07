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
    private TextBox baseBox, updateBox, dlcBox, outputBox;
    private CheckBox compressCheckBox;
    private Button browseBaseButton, browseUpdateButton, browseDlcButton, browseOutputButton;
    private Button packButton, cancelButton;
    private TextBox logBox;
    private ProgressBar progressBar;
    private Label statusLabel;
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

        ClientSize = new Size(860, 720);
        Padding = new Padding(20);

        // Rows match the mockup: label | rounded field | Browse..., flat on the dark window background.
        layout = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 3, BackColor = Theme.Back };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));

        baseBox = Theme.TextBox();
        updateBox = Theme.TextBox();
        dlcBox = Theme.TextBox();
        outputBox = Theme.TextBox();

        browseBaseButton = AddRow("Base Game (XCI or NSP):", baseBox);
        browseBaseButton.Click += (_, _) => BrowseFile(baseBox, "Game files|*.xci;*.nsp");
        browseUpdateButton = AddRow("Update (NSP):", updateBox);
        browseUpdateButton.Click += (_, _) => BrowseFile(updateBox, "NSP files|*.nsp");
        browseDlcButton = AddRow("DLC Files (Optional):\nAdded DLC:", dlcBox);
        browseDlcButton.Click += (_, _) => BrowseFile(dlcBox, "NSP files|*.nsp");
        browseOutputButton = AddRow("Output NUP:", outputBox, 30, new Padding(25, 34, 33, 18));
        browseOutputButton.Click += (_, _) => BrowseFolder(outputBox);

        compressCheckBox = new CheckBox { Text = "Compress with zstd", AutoSize = true, ForeColor = Theme.Text, BackColor = Theme.Back, Location = new Point(0, 62) };
        var logLabel = Theme.Label("Log:", 9.5f, muted: false);
        logLabel.Location = new Point(145, 63);
        var optionsRow = new Panel { Dock = DockStyle.Top, Height = 130, BackColor = Theme.Back };
        optionsRow.Controls.Add(compressCheckBox);
        optionsRow.Controls.Add(logLabel);

        logBox = new TextBox
        {
            Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false,
            BackColor = Theme.Field, ForeColor = Theme.Muted, BorderStyle = BorderStyle.FixedSingle, Font = new Font("Cascadia Mono", 8.5f),
        };
        var logHost = new Panel { Dock = DockStyle.Fill, Padding = new Padding(7, 0, 8, 8), BackColor = Theme.Back };
        logHost.Controls.Add(logBox);

        statusLabel = Theme.Label("Ready to pack NUP", 9.5f, muted: true);
        statusLabel.Location = new Point(2, 22);
        progressBar = new ProgressBar { Style = ProgressBarStyle.Marquee, Height = 4, Dock = DockStyle.Bottom, Visible = false };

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
        Controls.Add(layout);
    }

    // One grid row: label, rounded field, "Browse..." button.
    private Button AddRow(string label, TextBox box, int extraTop = 0, Padding? fieldMargin = null)
    {
        int row = layout.RowCount++;
        var l = Theme.Label(label);
        l.Margin = new Padding(0, 14 + extraTop, 12, 0);
        layout.Controls.Add(l, 0, row);
        var field = new Field(box);
        if (fieldMargin != null) field.Margin = fieldMargin.Value;
        layout.Controls.Add(field, 1, row);
        var b = Theme.Button("Browse...");
        b.Margin = new Padding(0, 4 + extraTop, 0, 4);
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

        string dlcPath = dlcBox.Text.Trim();
        if (dlcPath.Length > 0 && !File.Exists(dlcPath))
        {
            MessageBox.Show(this, "The DLC file was not found; clear the field or pick a valid NSP", "Invalid DLC", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        // Disable controls
        packButton.Enabled = false;
        cancelButton.Enabled = false;
        progressBar.Visible = true;
        logBox.Clear();

        // Start packing in background
        cancellationTokenSource = new CancellationTokenSource();
        _ = Task.Run(() => RunPacking(basePath, updatePath, dlcPath, outputPath, compressCheckBox.Checked, cancellationTokenSource.Token));
    }

    private async Task RunPacking(string basePath, string updatePath, string dlcPath, string outputPath, bool compress, CancellationToken cancellation)
    {
        try
        {
            Log("Starting NUP packing...");
            
            // Build command line
            var args = new StringBuilder();
            args.Append($"\"{outputPath}\" ");
            args.Append($"--base \"{basePath}\" ");
            args.Append($"--update \"{updatePath}\" ");
            
            if (dlcPath.Length > 0)
                args.Append($"--dlc \"{dlcPath}\" ");
            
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
