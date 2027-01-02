// Instalador nativo em portugues simples para Chulapito PC Bridge (asInvoker, zero UAC, zero deps).
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ChulapitoSetup
{
    static class Program
    {
        public const string APP_NAME = "Chulapito PC Bridge";
        public const string PAYLOAD_RESOURCE = "payload.zip";
        public const string HASH_RESOURCE = "payload.sha256";

        [STAThread]
        static int Main(string[] args)
        {
            bool silent = false;
            bool uninstall = false;
            bool noStart = false;
            string customDir = null;

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i] ?? "";
                if (a.Equals("/S", StringComparison.OrdinalIgnoreCase) || a.Equals("--silent", StringComparison.OrdinalIgnoreCase))
                    silent = true;
                else if (a.Equals("--uninstall", StringComparison.OrdinalIgnoreCase))
                    uninstall = true;
                else if (a.Equals("--no-start", StringComparison.OrdinalIgnoreCase))
                    noStart = true;
                else if (a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase))
                    customDir = a.Substring(3).Trim('"');
                else if (a.Equals("--install-dir", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                    customDir = args[++i].Trim('"');
            }

            string targetDir = string.IsNullOrWhiteSpace(customDir)
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ChulapitoPCBridge")
                : Path.GetFullPath(customDir);

            if (uninstall)
            {
                string py = FindInstalledPython(targetDir);
                string instPy = Path.Combine(targetDir, "bridge", "installer.py");
                if (py != null && File.Exists(instPy))
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = py,
                        Arguments = "\"" + instPy + "\" --uninstall --install-dir \"" + targetDir + "\"",
                        WorkingDirectory = targetDir,
                        UseShellExecute = false,
                        CreateNoWindow = true,
                    };
                    using (var p = Process.Start(psi))
                    {
                        if (p != null) p.WaitForExit(30000);
                        return p != null ? p.ExitCode : 1;
                    }
                }
                return 1;
            }

            if (silent)
            {
                try
                {
                    InstallerEngine.RunInstall(targetDir, !noStart, false, true, delegate { });
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("ERRO: " + ex.Message);
                    return 1;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm(targetDir));
            return 0;
        }

        public static string FindInstalledPython(string installDir)
        {
            string embW = Path.Combine(installDir, "python", "pythonw.exe");
            if (File.Exists(embW)) return embW;
            string emb = Path.Combine(installDir, "python", "python.exe");
            if (File.Exists(emb)) return emb;
            return FindSystemPython();
        }

        public static string FindSystemPython()
        {
            string[] names = { "python.exe", "py.exe" };
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(';'))
            {
                if (string.IsNullOrWhiteSpace(dir)) continue;
                foreach (string name in names)
                {
                    try
                    {
                        string cand = Path.Combine(dir.Trim(), name);
                        if (File.Exists(cand) && cand.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) < 0)
                            return cand;
                    }
                    catch { }
                }
            }
            return null;
        }
    }

    static class InstallerEngine
    {
        public static string CheckPc(string targetDir)
        {
            if (!Environment.Is64BitOperatingSystem)
                return "Aviso: este pacote foi feito para Windows 64 bits.";

            string root = Path.GetPathRoot(targetDir);
            if (!string.IsNullOrEmpty(root))
            {
                try
                {
                    var di = new DriveInfo(root);
                    if (di.AvailableFreeSpace < 120L * 1024L * 1024L)
                        throw new InvalidOperationException("Pouco espaço livre no disco. Libere pelo menos 120 MB e tente novamente.");
                }
                catch (InvalidOperationException) { throw; }
                catch { }
            }

            bool portBusy = IsPortInUse(8765);
            if (portBusy)
            {
                bool alreadyInstalled = File.Exists(Path.Combine(targetDir, "bridge", "server.py"));
                return alreadyInstalled
                    ? "Notebook pronto. Uma versão anterior foi detectada e será atualizada mantendo suas configurações."
                    : "Notebook pronto. A porta 8765 já está em uso por outro programa; se já tinha o Chulapito instalado, feche-o antes.";
            }
            return "Notebook pronto! Windows 64 bits e espaço suficiente.";
        }

        static bool IsPortInUse(int port)
        {
            try
            {
                using (var c = new TcpClient())
                {
                    var ar = c.BeginConnect("127.0.0.1", port, null, null);
                    bool ok = ar.AsyncWaitHandle.WaitOne(TimeSpan.FromMilliseconds(250));
                    if (ok && c.Connected)
                    {
                        c.EndConnect(ar);
                        return true;
                    }
                }
            }
            catch { }
            return false;
        }

        public static void RunInstall(string targetDir, bool startService, bool openSetup, bool silent, Action<int, string> onProgress)
        {
            string staging = Path.Combine(Path.GetTempPath(), "chulapito-setup-" + Guid.NewGuid().ToString("N"));
            string zipPath = Path.Combine(staging, "payload.zip");
            string extractDir = Path.Combine(staging, "src");
            bool hadExisting = File.Exists(Path.Combine(targetDir, "bridge", "server.py"));

            try
            {
                onProgress(10, "Conferindo requisitos do notebook...");
                CheckPc(targetDir);

                Directory.CreateDirectory(staging);
                Directory.CreateDirectory(extractDir);

                onProgress(28, "Verificando integridade do pacote...");
                var asm = Assembly.GetExecutingAssembly();
                string expectedHash;
                using (var hs = asm.GetManifestResourceStream(Program.HASH_RESOURCE))
                {
                    if (hs == null) throw new InvalidOperationException("Assinatura interna do pacote ausente.");
                    using (var sr = new StreamReader(hs, Encoding.UTF8))
                        expectedHash = (sr.ReadToEnd() ?? "").Trim().ToLowerInvariant();
                }

                using (var ps = asm.GetManifestResourceStream(Program.PAYLOAD_RESOURCE))
                {
                    if (ps == null) throw new InvalidOperationException("Pacote interno ausente.");
                    using (var fs = File.Create(zipPath))
                        ps.CopyTo(fs);
                }

                string actualHash = ComputeSha256(zipPath);
                if (!string.Equals(actualHash, expectedHash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("A verificação de integridade do instalador falhou. Baixe o arquivo novamente.");

                onProgress(52, "Extraindo arquivos do Chulapito...");
                SafeExtract(zipPath, extractDir);

                string pyExe = Path.Combine(extractDir, "python", "python.exe");
                if (!File.Exists(pyExe))
                    pyExe = Program.FindSystemPython();
                if (pyExe == null)
                    throw new InvalidOperationException("Python não encontrado neste pacote nem no Windows.");

                onProgress(74, "Instalando ponte, criando chave protegida e inicialização...");
                string instPy = Path.Combine(extractDir, "bridge", "installer.py");
                string dataDir = Path.Combine(targetDir, "data");
                var args = new StringBuilder();
                args.Append("\"").Append(instPy).Append("\" --install");
                args.Append(" --source-dir \"").Append(extractDir).Append("\"");
                args.Append(" --install-dir \"").Append(targetDir).Append("\"");
                args.Append(" --data-dir \"").Append(dataDir).Append("\"");
                if (silent)
                {
                    args.Append(" --no-autostart --no-shortcuts");
                }
                else
                {
                    if (startService) args.Append(" --start");
                    if (openSetup) args.Append(" --open-setup");
                }

                var psi = new ProcessStartInfo
                {
                    FileName = pyExe,
                    Arguments = args.ToString(),
                    WorkingDirectory = extractDir,
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                };
                psi.EnvironmentVariables["CHULAPITO_DISABLE_WAKE_HOOKS"] = silent ? "1" : "0";
                psi.EnvironmentVariables["CHULAPITO_DISABLE_AMBIENT"] = silent ? "1" : "0";

                using (var proc = Process.Start(psi))
                {
                    if (proc == null) throw new InvalidOperationException("Não foi possível iniciar o assistente interno.");
                    proc.WaitForExit(45000);
                    if (proc.ExitCode != 0)
                    {
                        throw new InvalidOperationException(
                            "A instalação não conseguiu concluir todas as etapas. Tudo foi revertido com segurança."
                        );
                    }
                }

                onProgress(100, startService && openSetup
                    ? "Tudo pronto! O painel está abrindo no seu navegador."
                    : "Tudo pronto! Chulapito PC Bridge instalado.");
            }
            catch
            {
                if (!hadExisting)
                {
                    try
                    {
                        string[] appDirs = { "bridge", "web", "scripts", "python" };
                        foreach (string d in appDirs)
                        {
                            string p = Path.Combine(targetDir, d);
                            if (Directory.Exists(p)) Directory.Delete(p, true);
                        }
                    }
                    catch { }
                }
                throw;
            }
            finally
            {
                try { if (Directory.Exists(staging)) Directory.Delete(staging, true); } catch { }
            }
        }

        static string ComputeSha256(string path)
        {
            using (var sha = SHA256.Create())
            using (var fs = File.OpenRead(path))
            {
                byte[] hash = sha.ComputeHash(fs);
                var sb = new StringBuilder(hash.Length * 2);
                foreach (byte b in hash) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        static void SafeExtract(string zipPath, string destDir)
        {
            string fullDest = Path.GetFullPath(destDir) + Path.DirectorySeparatorChar;
            using (var zf = ZipFile.OpenRead(zipPath))
            {
                foreach (var entry in zf.Entries)
                {
                    if (string.IsNullOrEmpty(entry.Name) && entry.FullName.EndsWith("/"))
                        continue;
                    string destPath = Path.GetFullPath(Path.Combine(destDir, entry.FullName));
                    if (!destPath.StartsWith(fullDest, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("Caminho inválido detectado dentro do pacote.");
                    Directory.CreateDirectory(Path.GetDirectoryName(destPath));
                    entry.ExtractToFile(destPath, true);
                }
            }
        }
    }

    sealed class SetupForm : Form
    {
        readonly string _targetDir;
        readonly Label _title;
        readonly Label _desc;
        readonly Label _status;
        readonly ProgressBar _bar;
        readonly CheckBox _chkOpen;
        readonly Button _btnAction;
        readonly Button _btnClose;
        bool _done;

        public SetupForm(string targetDir)
        {
            _targetDir = targetDir;
            Text = "Instalador — Chulapito PC Bridge";
            Size = new Size(520, 355);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(18, 19, 21);
            ForeColor = Color.FromArgb(242, 243, 245);
            Font = new Font("Segoe UI", 9.5f);

            var accentBar = new Panel { Dock = DockStyle.Top, Height = 4, BackColor = Color.FromArgb(229, 178, 72) };
            Controls.Add(accentBar);

            _title = new Label
            {
                Text = "Chulapito PC Bridge",
                Font = new Font("Segoe UI Semibold", 16f),
                ForeColor = Color.FromArgb(242, 243, 245),
                Location = new Point(26, 22),
                Size = new Size(455, 34),
            };
            Controls.Add(_title);

            _desc = new Label
            {
                Text = "Controle seu notebook pelo celular em poucos minutos.\n" +
                       "Este instalador já traz tudo o que precisa — você não precisa instalar Python, editar arquivos nem entender de rede.",
                ForeColor = Color.FromArgb(175, 180, 190),
                Location = new Point(26, 62),
                Size = new Size(455, 58),
            };
            Controls.Add(_desc);

            string checkText;
            try { checkText = InstallerEngine.CheckPc(_targetDir); }
            catch (Exception ex) { checkText = ex.Message; }

            var infoBox = new Panel
            {
                BackColor = Color.FromArgb(28, 30, 34),
                Location = new Point(26, 128),
                Size = new Size(452, 72),
            };
            _status = new Label
            {
                Text = checkText,
                ForeColor = Color.FromArgb(215, 220, 228),
                Location = new Point(12, 10),
                Size = new Size(428, 52),
            };
            infoBox.Controls.Add(_status);
            Controls.Add(infoBox);

            _bar = new ProgressBar
            {
                Location = new Point(26, 214),
                Size = new Size(452, 18),
                Style = ProgressBarStyle.Continuous,
                Minimum = 0,
                Maximum = 100,
                Value = 0,
            };
            Controls.Add(_bar);

            _chkOpen = new CheckBox
            {
                Text = "Abrir o painel guiado no navegador ao terminar",
                Checked = true,
                ForeColor = Color.FromArgb(215, 220, 228),
                Location = new Point(26, 240),
                Size = new Size(452, 24),
            };
            Controls.Add(_chkOpen);

            _btnClose = new Button
            {
                Text = "Fechar",
                Location = new Point(256, 276),
                Size = new Size(100, 36),
                BackColor = Color.FromArgb(38, 41, 47),
                ForeColor = Color.FromArgb(242, 243, 245),
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand,
            };
            _btnClose.FlatAppearance.BorderColor = Color.FromArgb(62, 66, 74);
            _btnClose.Click += delegate { Close(); };
            Controls.Add(_btnClose);

            _btnAction = new Button
            {
                Text = "Instalar agora",
                Location = new Point(366, 276),
                Size = new Size(112, 36),
                BackColor = Color.FromArgb(229, 178, 72),
                ForeColor = Color.FromArgb(18, 19, 21),
                Font = new Font("Segoe UI Semibold", 9.5f),
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand,
            };
            _btnAction.FlatAppearance.BorderSize = 0;
            _btnAction.Click += OnActionClick;
            Controls.Add(_btnAction);
        }

        async void OnActionClick(object sender, EventArgs e)
        {
            if (_done)
            {
                Close();
                return;
            }
            _btnAction.Enabled = false;
            _btnClose.Enabled = false;
            _chkOpen.Enabled = false;
            bool openBrowser = _chkOpen.Checked;

            try
            {
                await Task.Run(() => InstallerEngine.RunInstall(
                    _targetDir,
                    true,
                    openBrowser,
                    false,
                    (pct, msg) =>
                    {
                        if (!IsDisposed)
                        {
                            BeginInvoke((Action)(() =>
                            {
                                _bar.Value = Math.Max(0, Math.Min(100, pct));
                                _status.Text = msg;
                            }));
                        }
                    }
                ));
                _done = true;
                _status.ForeColor = Color.FromArgb(120, 224, 155);
                _btnAction.Text = "Concluir";
                _btnAction.Enabled = true;
                _btnClose.Visible = false;
            }
            catch (Exception ex)
            {
                _bar.Value = 0;
                _status.ForeColor = Color.FromArgb(245, 130, 130);
                _status.Text = ex.Message;
                _btnAction.Text = "Tentar de novo";
                _btnAction.Enabled = true;
                _btnClose.Enabled = true;
                _chkOpen.Enabled = true;
            }
        }
    }
}
