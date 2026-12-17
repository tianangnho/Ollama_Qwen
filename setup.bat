@echo off
rem ===========================================================================
rem  setup.bat - Cai dat Qwen Offline tren may moi (khong can quyen Administrator)
rem  Cai dung phien ban da kiem thu: Python 3.12.1, Ollama 0.40.19, model Qwen,
rem  thu vien cho Agent (Word/Excel/PDF, vao thu muc thu_vien\),
rem  roi tao shortcut ngoai Desktop va trong Start Menu.
rem
rem  Cach dung:
rem    Bam dup setup.bat        Cai dat, hoi chon model
rem    setup.bat /auto          Cai dat khong hoi gi (model chon theo RAM, cai luon thu vien Agent)
rem    setup.bat /tai-truoc     Chi tai bo cai Python + Ollama (+ wheel thu vien Agent) vao cai_dat\
rem                             (de chep sang may khac, do phai tai lai)
rem
rem  Phan cai dat viet bang PowerShell, nam ngay ben duoi lenh exit /b.
rem  File nay phai luu dang UTF-8 KHONG BOM, xuong dong kieu Windows (CRLF).
rem ===========================================================================
setlocal
cd /d "%~dp0"
set "QO_SETUP_FILE=%~f0"
set "QO_SETUP_DIR=%~dp0"
set "QO_SETUP_ARGS=%*"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=[IO.File]::ReadAllText($env:QO_SETUP_FILE,[Text.Encoding]::UTF8); $m='#'+'#POWERSHELL#'+'#'; Invoke-Expression $s.Substring($s.IndexOf($m))"
set "KQ=%errorlevel%"
echo.
echo %QO_SETUP_ARGS% | find /i "/auto" >nul || pause
exit /b %KQ%

##POWERSHELL##
# ---------------------------------------------------------------------------
# Phần PowerShell của setup.bat (setup.bat đọc phần này rồi chạy bằng Invoke-Expression)
# ---------------------------------------------------------------------------
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'   # thanh tiến trình của Invoke-WebRequest làm tải rất chậm
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

# ---- Phiên bản đã kiểm thử trên máy gốc (muốn đổi phiên bản thì sửa ở đây) ----
$PYTHON_VER = '3.12.1'
$OLLAMA_VER = '0.40.19'
$MODELS = @(  # Ten: tên model · Ma: ID trên máy gốc · GB: dung lượng tải
  @{ Ten = 'qwen3:4b';     Ma = '359d7dd4bcda'; GB = 2.5; MoTa = 'Thông minh nhất, có chế độ Suy nghĩ sâu' },
  @{ Ten = 'qwen2.5:3b';   Ma = '357c53fb659c'; GB = 1.9; MoTa = 'Cân bằng, nhanh hơn qwen3:4b' },
  @{ Ten = 'qwen2.5:1.5b'; Ma = '65ec06548149'; GB = 1.0; MoTa = 'Nhanh, cho câu hỏi đơn giản / máy yếu' },
  @{ Ten = 'qwen2.5:0.5b'; Ma = 'a8b0c5157701'; GB = 0.4; MoTa = 'Rất nhanh nhưng hay sai, chỉ để thử' }
)

$THU_MUC     = $env:QO_SETUP_DIR.TrimEnd('\')
$THU_MUC_CAI = Join-Path $THU_MUC 'cai_dat'
$THAM_SO     = "$env:QO_SETUP_ARGS"
$TU_DONG     = $THAM_SO -match '(?i)[/-]auto'
$TAI_TRUOC   = $THAM_SO -match '(?i)[/-]tai-truoc'
$KIEN_TRUC   = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or $env:PROCESSOR_ARCHITEW6432 -eq 'ARM64') { 'arm64' } else { 'amd64' }
$URL_PYTHON  = "https://www.python.org/ftp/python/$PYTHON_VER/python-$PYTHON_VER-$KIEN_TRUC.exe"
$URL_OLLAMA  = "https://github.com/ollama/ollama/releases/download/v$OLLAMA_VER/OllamaSetup.exe"
$TEP_PYTHON  = Join-Path $THU_MUC_CAI "python-$PYTHON_VER-$KIEN_TRUC.exe"
$TEP_OLLAMA  = Join-Path $THU_MUC_CAI "OllamaSetup-$OLLAMA_VER.exe"
$OLLAMA_API  = 'http://127.0.0.1:11434'

# ---------------------------------------------------------------- in ra màn hình
function Write-Buoc([string]$chu) { Write-Host ''; Write-Host $chu -ForegroundColor Cyan }
function Write-Muc([string]$chu) { Write-Host "   $chu" }
function Write-Ok([string]$chu) { Write-Host "   [OK] $chu" -ForegroundColor Green }
function Write-CanhBao([string]$chu) { Write-Host "   [!] $chu" -ForegroundColor Yellow }
function Write-Loi([string]$chu) { Write-Host "   [LỖI] $chu" -ForegroundColor Red }

function Read-CoKhong([string]$cauHoi, [bool]$macDinh = $true) {
  if ($TU_DONG) { return $macDinh }
  $goiY = if ($macDinh) { 'C/k' } else { 'c/K' }
  $tl = Read-Host "   $cauHoi ($goiY)"
  if ([string]::IsNullOrWhiteSpace($tl)) { return $macDinh }
  $tl = $tl.Trim().ToLower()
  return ($tl.StartsWith('c') -or $tl.StartsWith('y'))
}

function Update-DuongDan {
  # Nạp lại PATH sau khi cài (cửa sổ đang chạy chưa thấy PATH mới)
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

# ---------------------------------------------------------------- tải file & kiểm tra chữ ký số
function Get-TepTaiVe([string]$url, [string]$dich, [string]$moTa) {
  New-Item -ItemType Directory -Force -Path (Split-Path $dich) | Out-Null
  $tam = "$dich.dangtai"
  $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
  if (Test-Path $curl) {
    # Lần 2 dùng --ssl-no-revoke: mạng công ty kiểm tra SSL thường làm hỏng bước kiểm tra thu hồi chứng chỉ.
    # Vẫn kiểm tra chứng chỉ theo kho của Windows, và bộ cài còn được kiểm tra chữ ký số sau khi tải.
    foreach ($them in @(@(), @('--ssl-no-revoke'))) {
      & $curl -L --fail --retry 2 --progress-bar -C - @them -o $tam $url
      if ($LASTEXITCODE -eq 0 -and (Test-Path $tam)) { Move-Item -Force $tam $dich; return $true }
    }
    Write-CanhBao 'curl không tải được, thử lại bằng PowerShell...'
  }
  try {
    Write-Muc 'Đang tải bằng PowerShell (không hiện tiến trình, vui lòng chờ)...'
    Invoke-WebRequest -Uri $url -OutFile $tam -UseBasicParsing -ErrorAction Stop
    Move-Item -Force $tam $dich
    return $true
  } catch {
    Write-Loi "Không tải được ${moTa}: $($_.Exception.Message)"
    Remove-Item $tam -Force -ErrorAction SilentlyContinue
    return $false
  }
}

function Test-ChuKy([string]$tep, [string]$nguoiKy) {
  $s = Get-AuthenticodeSignature -FilePath $tep
  if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -like "CN=$nguoiKy,*") { return $true }
  Write-Loi "Chữ ký số của $(Split-Path $tep -Leaf) không hợp lệ (trạng thái: $($s.Status); người ký: $($s.SignerCertificate.Subject))."
  return $false
}

function Get-BoCai([string]$ten, [string]$url, [string]$tep, [string]$nguoiKy, [string]$dungLuong) {
  if (Test-Path $tep) {
    if (Test-ChuKy $tep $nguoiKy) { Write-Ok "Dùng bộ cài có sẵn: cai_dat\$(Split-Path $tep -Leaf)"; return $true }
    Remove-Item $tep -Force
  }
  Write-Muc "Đang tải $ten ($dungLuong)"
  Write-Muc "   từ $url"
  if (-not (Get-TepTaiVe $url $tep $ten)) { return $false }
  if (-not (Test-ChuKy $tep $nguoiKy)) { Remove-Item $tep -Force; return $false }
  Write-Ok "Đã tải, chữ ký số hợp lệ ($nguoiKy)"
  return $true
}

# ---------------------------------------------------------------- Python
function Get-PhienBanPython([string]$exe) {
  try {
    $v = & $exe -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null
    if ($LASTEXITCODE -eq 0 -and "$v".Trim() -match '^3\.(\d+)\.\d+$' -and [int]$Matches[1] -ge 8) { return "$v".Trim() }
  } catch {}
  return $null
}

function Find-Python {
  $ungVien = New-Object System.Collections.Generic.List[string]
  # Ưu tiên python trên PATH (Mo_Qwen.bat dùng cái này), bỏ qua lối tắt "python" của Microsoft Store
  Get-Command python.exe -All -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -notlike '*\WindowsApps\*' } | ForEach-Object { $ungVien.Add($_.Source) }
  foreach ($g in "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe") {
    Get-ChildItem $g -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object { $ungVien.Add($_.FullName) }
  }
  foreach ($exe in $ungVien) {
    $v = Get-PhienBanPython $exe
    if ($v -and (Test-Path (Join-Path (Split-Path $exe) 'pythonw.exe'))) {
      return [pscustomobject]@{ Exe = $exe; PhienBan = $v }
    }
  }
  return $null
}

function Install-Python {
  if (-not (Get-BoCai "Python $PYTHON_VER" $URL_PYTHON $TEP_PYTHON 'Python Software Foundation' 'khoảng 25 MB')) { return $false }
  Write-Muc "Đang cài Python $PYTHON_VER cho tài khoản hiện tại (1-2 phút)..."
  $p = Start-Process -FilePath $TEP_PYTHON -Wait -PassThru -ArgumentList @(
    '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=0', 'Include_test=0', 'Include_doc=0')
  if ($p.ExitCode -notin 0, 3010) {
    Write-Loi "Bộ cài Python báo lỗi (mã $($p.ExitCode)). Nhật ký cài đặt nằm trong thư mục %TEMP% (tên bắt đầu bằng 'Python $PYTHON_VER')."
    return $false
  }
  Update-DuongDan
  return $true
}

# ---------------------------------------------------------------- Ollama
function Find-Ollama {
  $c = Get-Command ollama.exe -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe") {
    if (Test-Path $p) { return $p }
  }
  return $null
}

function Get-PhienBanOllama {
  try { return (Invoke-RestMethod -Uri "$OLLAMA_API/api/version" -TimeoutSec 3 -ErrorAction Stop).version } catch { return $null }
}

function Start-Ollama([string]$exe) {
  if (Get-PhienBanOllama) { return $true }
  Write-Muc 'Đang bật Ollama...'
  Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    if (Get-PhienBanOllama) { return $true }
  }
  return $false
}

function Install-Ollama {
  if (-not (Get-BoCai "Ollama $OLLAMA_VER" $URL_OLLAMA $TEP_OLLAMA 'Ollama Inc.' 'khoảng 1.9 GB, có thể mất vài phút')) { return $false }
  # Tắt Ollama đang chạy (nếu đang nâng cấp) để bộ cài ghi đè được file
  Get-Process -Name 'ollama', 'ollama app' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
  Write-Muc "Đang cài Ollama $OLLAMA_VER cho tài khoản hiện tại (1-3 phút)..."
  $p = Start-Process -FilePath $TEP_OLLAMA -Wait -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', '/CLOSEAPPLICATIONS')
  if ($p.ExitCode -ne 0) { Write-Loi "Bộ cài Ollama báo lỗi (mã $($p.ExitCode))."; return $false }
  Update-DuongDan
  return $true
}

# ---------------------------------------------------------------- Model
function Get-ModelDaCo {
  try { return @((Invoke-RestMethod -Uri "$OLLAMA_API/api/tags" -TimeoutSec 15 -ErrorAction Stop).models) } catch { return @() }
}

function Select-Model($tenDaCo) {
  $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
  $goiY = if ($ram -ge 12) { 1 } elseif ($ram -ge 6) { 2 } else { 3 }
  Write-Muc "Máy có $ram GB RAM. Các model đã kiểm thử với app:"
  for ($i = 0; $i -lt $MODELS.Count; $i++) {
    $m = $MODELS[$i]
    $nhan = ''
    if ($i + 1 -eq $goiY) { $nhan += '  <- khuyên dùng' }
    if ($tenDaCo -contains $m.Ten) { $nhan += '  [đã có]' }
    Write-Host ('     [{0}] {1,-13} ≈{2,3} GB  {3}{4}' -f ($i + 1), $m.Ten, $m.GB, $m.MoTa, $nhan)
  }
  Write-Host '     [0] Không tải model nào (tải sau trong ⚙ Cài đặt của app)'
  if ($TU_DONG) {
    $daCoModelThu = @($MODELS | Where-Object { $tenDaCo -contains $_.Ten })
    if ($daCoModelThu.Count) { Write-Muc '(Chế độ /auto: máy đã có model, không tải thêm)'; return @() }
    return @($MODELS[$goiY - 1])
  }
  $tl = Read-Host "   Nhập số model cần tải, chọn nhiều thì cách nhau dấu phẩy (ví dụ 1,3). Bấm Enter = $goiY"
  if ([string]::IsNullOrWhiteSpace($tl)) { $tl = "$goiY" }
  $chon = @()
  foreach ($so in ($tl -split '[,;\s]+')) {
    if ($so -match '^\d+$' -and [int]$so -ge 1 -and [int]$so -le $MODELS.Count) { $chon += $MODELS[[int]$so - 1] }
  }
  return @($chon | Select-Object -Unique)
}

function Install-Model([string]$ollamaExe) {
  $daCo = Get-ModelDaCo
  $tenDaCo = @($daCo | ForEach-Object { $_.name })
  $chon = @(Select-Model $tenDaCo)
  $canTai = @($chon | Where-Object { $tenDaCo -notcontains $_.Ten })
  foreach ($m in $chon) { if ($tenDaCo -contains $m.Ten) { Write-Ok "$($m.Ten) đã có sẵn, bỏ qua" } }

  if ($canTai.Count) {
    $thuMucModel = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { Join-Path $env:USERPROFILE '.ollama\models' }
    $o = (Split-Path -Qualifier $thuMucModel).TrimEnd(':')
    $trongGB = [math]::Round((Get-PSDrive $o).Free / 1GB, 1)
    $canGB = [math]::Round((($canTai | Measure-Object -Property GB -Sum).Sum) * 1.1, 1)
    Write-Muc "Cần khoảng $canGB GB, ổ ${o}: còn trống $trongGB GB."
    if ($canGB -gt $trongGB -and -not (Read-CoKhong 'Ổ đĩa có thể không đủ chỗ. Vẫn tải?' $false)) { return }
  }
  foreach ($m in $canTai) {
    Write-Muc "Đang tải model $($m.Ten) (≈$($m.GB) GB)..."
    & $ollamaExe pull $m.Ten
    if ($LASTEXITCODE -ne 0) { Write-Loi "Không tải được $($m.Ten). Có thể tải lại sau trong ⚙ Cài đặt của app." }
  }

  # So sánh với bản đã kiểm thử trên máy gốc (kho Ollama có thể đã cập nhật model cùng tên)
  $sauKhiTai = Get-ModelDaCo
  foreach ($m in $chon) {
    $x = $sauKhiTai | Where-Object { $_.name -eq $m.Ten } | Select-Object -First 1
    if (-not $x) { continue }
    $ma = $x.digest.Substring(0, 12)
    if ($ma -eq $m.Ma) { Write-Ok "$($m.Ten) đúng bản đã kiểm thử (ID $ma)" }
    else { Write-CanhBao "$($m.Ten) có ID $ma, khác bản đã kiểm thử ($($m.Ma)) - kho Ollama đã cập nhật model này, vẫn dùng được." }
  }
}

# ---------------------------------------------------------------- Thư viện cho Agent (Word/Excel/PDF)
# Gọi agent\deps.py. Chỉ dùng nháy đơn trong mã Python: PowerShell 5.1 làm hỏng dấu " trong đối số của exe.
$MA_DEPS = "import sys; sys.path.insert(0, sys.argv[1]); from agent import deps; sys.exit(deps.main(sys.argv[2:]))"
$THU_MUC_WHEEL = Join-Path $THU_MUC_CAI 'wheels'

function Invoke-Deps([string]$pyExe, [string[]]$lenh) {
  # python -I: bỏ qua PYTHONPATH và thư mục hiện hành. Log pip hiện thẳng ra màn hình.
  $cu = $env:PYTHONIOENCODING
  $env:PYTHONIOENCODING = 'utf-8'
  try { & $pyExe -I -u -c $MA_DEPS $THU_MUC @lenh | Out-Host; return ($LASTEXITCODE -eq 0) }
  catch { Write-Loi "Không chạy được agent\deps.py: $($_.Exception.Message)"; return $false }
  finally { $env:PYTHONIOENCODING = $cu }
}

function Get-ThuVienAgent([string]$pyExe) {
  # -> danh sách @{ Ok; Goi; PhienBan; DungCho }, hoặc $null nếu không chạy được agent\deps.py
  $cu = $env:PYTHONIOENCODING
  $env:PYTHONIOENCODING = 'utf-8'
  try { $ra = & $pyExe -I -c $MA_DEPS $THU_MUC 'trang-thai' 2>$null; $ma = $LASTEXITCODE }
  catch { $ma = -1 }
  finally { $env:PYTHONIOENCODING = $cu }
  if ($ma -ne 0) { return $null }
  return @($ra | Where-Object { "$_" -match "^(OK|THIEU)`t" } | ForEach-Object {
    $c = "$_" -split "`t"
    [pscustomobject]@{ Ok = ($c[0] -eq 'OK'); Goi = $c[1]; PhienBan = $c[2]; DungCho = $c[3] }
  })
}

function Install-ThuVienAgent([string]$pyExe) {
  # Không bắt buộc: thiếu mạng / lỗi pip chỉ cảnh báo, không làm hỏng cài đặt
  if (-not (Test-Path (Join-Path $THU_MUC 'agent\deps.py'))) { Write-CanhBao 'Không thấy agent\deps.py - bỏ qua (bản app này chưa có Agent).'; return }
  $ds = Get-ThuVienAgent $pyExe
  if ($null -eq $ds) { Write-CanhBao 'Không kiểm tra được thư viện cho Agent (agent\deps.py lỗi). Phần chat vẫn dùng bình thường.'; return }
  foreach ($d in $ds) { if ($d.Ok) { Write-Ok "$($d.Goi) $($d.PhienBan) ($($d.DungCho))" } }
  $thieu = @($ds | Where-Object { -not $_.Ok })
  if (-not $thieu.Count) { Write-Ok 'Đủ thư viện cho Agent'; return }
  $chuThieu = ($thieu | ForEach-Object { '{0} ({1})' -f $_.Goi, $_.DungCho }) -join ', '
  Write-Muc "Agent cần thêm thư viện để tạo/đọc file Word, Excel, PDF: $chuThieu"
  Write-Muc 'Cài vào thư mục thu_vien\ cạnh app.py (khoảng 20 MB, không cần quyền Administrator; xóa thư mục đó là gỡ sạch).'
  if (Test-Path (Join-Path $THU_MUC_WHEEL '*.whl')) { Write-Muc 'Có bộ wheel tải sẵn trong cai_dat\wheels - thử cài từ đó trước (không cần Internet).' }
  if (-not (Read-CoKhong 'Cài thư viện cho Agent ngay bây giờ?' $true)) {
    Write-Muc 'Bỏ qua. Có thể cài sau bằng nút "Cài thư viện" trong panel Agent của app, hoặc chạy lại setup.bat.'
    return
  }
  if (Invoke-Deps $pyExe @('cai')) { Write-Ok 'Đã cài thư viện cho Agent' }
  else {
    Write-CanhBao 'Chưa cài được thư viện cho Agent (thường do không có Internet hoặc bị proxy chặn).'
    Write-CanhBao 'App vẫn chạy bình thường. Cài sau bằng nút "Cài thư viện" trong panel Agent, hoặc chạy lại setup.bat.'
  }
}

function Get-WheelAgent {
  # Dùng cho /tai-truoc: tải wheel thư viện Agent cho Python $PYTHON_VER của máy mới (cần Python trên máy này)
  $py = Find-Python
  if (-not $py) { Write-CanhBao 'Máy này chưa có Python nên không tải được thư viện cho Agent. Máy mới sẽ tải qua Internet (hoặc bỏ qua).'; return $true }
  if (-not (Test-Path (Join-Path $THU_MUC 'agent\deps.py'))) { Write-CanhBao 'Không thấy agent\deps.py - bỏ qua thư viện Agent.'; return $true }
  $pv = ($PYTHON_VER -split '\.')[0..1] -join '.'
  Write-Muc "Đang tải wheel thư viện Agent cho Python $pv ($KIEN_TRUC) vào cai_dat\wheels (khoảng 20 MB)..."
  if (Invoke-Deps $py.Exe @('tai-wheel', $THU_MUC_WHEEL, $pv, "win_$KIEN_TRUC")) { Write-Ok 'Đã tải wheel thư viện Agent'; return $true }
  Write-CanhBao 'Không tải được wheel thư viện Agent. Máy mới vẫn cài được qua Internet (hoặc bỏ qua, phần chat không cần).'
  return $true
}

# ---------------------------------------------------------------- chương trình chính
function Invoke-CaiDat {
  try { $host.UI.RawUI.WindowTitle = 'Cài đặt Qwen Offline' } catch {}
  Write-Host ''
  Write-Host ' ==================================================================' -ForegroundColor Magenta
  Write-Host '   CÀI ĐẶT QWEN OFFLINE - trợ lý AI chạy offline trên máy tính' -ForegroundColor Magenta
  Write-Host ' ==================================================================' -ForegroundColor Magenta
  Write-Muc "Thư mục app : $THU_MUC"
  Write-Muc "Phiên bản   : Python $PYTHON_VER, Ollama $OLLAMA_VER (đã kiểm thử)"
  Write-Muc 'Cần Internet khi tải bộ cài / model. Không cần quyền Administrator.'

  if ($TAI_TRUOC) {
    Write-Buoc "Tải trước bộ cài vào $THU_MUC_CAI"
    $ok1 = Get-BoCai "Python $PYTHON_VER" $URL_PYTHON $TEP_PYTHON 'Python Software Foundation' 'khoảng 25 MB'
    $ok2 = Get-BoCai "Ollama $OLLAMA_VER" $URL_OLLAMA $TEP_OLLAMA 'Ollama Inc.' 'khoảng 1.9 GB'
    Get-WheelAgent | Out-Null   # không bắt buộc: lỗi chỉ cảnh báo
    if ($ok1 -and $ok2) { Write-Ok 'Xong. Chép cả thư mục app (kèm cai_dat\) sang máy mới rồi chạy setup.bat ở đó.'; return 0 }
    return 1
  }

  foreach ($f in 'app.py', 'index.html', 'markdown.js', 'agent.js', 'agent\core.py', 'agent\kieu.py') {
    if (-not (Test-Path (Join-Path $THU_MUC $f))) { Write-Loi "Thiếu file $f - hãy chép đủ thư mục app rồi chạy lại."; return 1 }
  }
  New-Item -ItemType Directory -Force -Path (Join-Path $THU_MUC 'data') | Out-Null
  try { Start-Transcript -Path (Join-Path $THU_MUC 'data\setup.log') -Append | Out-Null } catch {}

  # 1. Python
  Write-Buoc '[1/6] Python'
  $py = Find-Python
  if ($py) {
    Write-Ok "Đã có Python $($py.PhienBan): $($py.Exe)"
  } else {
    Write-Muc 'Chưa có Python 3.8 trở lên.'
    if (-not (Install-Python)) { return 1 }
    $py = Find-Python
    if (-not $py) { Write-Loi 'Đã cài nhưng không tìm thấy Python. Hãy khởi động lại máy rồi chạy setup.bat lần nữa.'; return 1 }
    Write-Ok "Đã cài Python $($py.PhienBan): $($py.Exe)"
  }

  # 2. Ollama
  Write-Buoc '[2/6] Ollama'
  $ollama = Find-Ollama
  if ($ollama) {
    if (-not (Start-Ollama $ollama)) { Write-CanhBao 'Có Ollama nhưng bật không được.' }
    $verHienTai = Get-PhienBanOllama
    Write-Ok "Đã có Ollama $verHienTai`: $ollama"
    $cu = $false
    try { $cu = $verHienTai -and ([version]$verHienTai -lt [version]$OLLAMA_VER) } catch {}
    if ($cu -and (Read-CoKhong "Ollama $verHienTai cũ hơn bản đã kiểm thử $OLLAMA_VER. Nâng cấp?" $true)) {
      if (-not (Install-Ollama)) { return 1 }
      $ollama = Find-Ollama
    }
  } else {
    Write-Muc 'Chưa có Ollama.'
    if (-not (Install-Ollama)) { return 1 }
    $ollama = Find-Ollama
    if (-not $ollama) { Write-Loi 'Đã cài nhưng không tìm thấy ollama.exe. Hãy khởi động lại máy rồi chạy setup.bat lần nữa.'; return 1 }
  }
  if (-not (Start-Ollama $ollama)) { Write-Loi 'Không bật được Ollama.'; return 1 }
  Write-Ok "Ollama $(Get-PhienBanOllama) đang chạy"

  # 3. Model
  Write-Buoc '[3/6] Model Qwen'
  Install-Model $ollama | Out-Host

  # 4. Kiểm tra app (phần chat chỉ dùng thư viện chuẩn của Python, không cần pip install)
  #    Kiểm tra cú pháp app.py và agent\*.py (chỉ parse, không import)
  Write-Buoc '[4/6] Kiểm tra app'
  $kt = & $py.Exe -I -c "import http.server, json, urllib.request, zlib, socket, threading, ctypes, ast, sys, os, glob; [ast.parse(open(f, encoding='utf-8-sig').read(), f) for f in [sys.argv[1]] + sorted(glob.glob(os.path.join(os.path.dirname(sys.argv[1]), 'agent', '*.py')))]; print('ok')" (Join-Path $THU_MUC 'app.py') 2>&1
  if ("$kt" -match 'ok$') { Write-Ok 'Đủ thư viện chuẩn, app.py và agent\*.py hợp lệ (phần chat không cần cài thêm thư viện nào)' }
  else { Write-Loi "Kiểm tra app thất bại: $kt"; return 1 }

  # 5. Thư viện cho Agent (không bắt buộc: lỗi chỉ cảnh báo)
  Write-Buoc '[5/6] Thư viện cho Agent'
  Install-ThuVienAgent $py.Exe | Out-Host

  # 6. Shortcut
  Write-Buoc '[6/6] Tạo shortcut'
  & $py.Exe (Join-Path $THU_MUC 'app.py') --shortcut | Out-Host
  if ($LASTEXITCODE -eq 0) { Write-Ok 'Đã tạo shortcut "Qwen Offline" ngoài Desktop và trong Start Menu' }
  else { Write-CanhBao 'Không tạo được shortcut - vẫn mở app được bằng Mo_Qwen.bat' }

  # Tổng kết
  Write-Host ''
  Write-Host ' ==================================================================' -ForegroundColor Green
  Write-Host '   CÀI ĐẶT XONG' -ForegroundColor Green
  Write-Host ' ==================================================================' -ForegroundColor Green
  Write-Muc "Python : $($py.PhienBan)  ($($py.Exe))"
  Write-Muc "Ollama : $(Get-PhienBanOllama)  ($ollama)"
  $ds = Get-ModelDaCo | ForEach-Object { "$($_.name) [$($_.digest.Substring(0, 12))]" }
  Write-Muc "Model  : $(if ($ds) { $ds -join ', ' } else { '(chưa có - tải trong ⚙ Cài đặt của app)' })"
  Write-Muc 'Mở app : shortcut "Qwen Offline" ngoài Desktop, hoặc Mo_Qwen.bat'
  try { Stop-Transcript | Out-Null } catch {}

  if (-not $TU_DONG -and (Read-CoKhong 'Mở Qwen Offline ngay bây giờ?' $true)) {
    $pyw = Join-Path (Split-Path $py.Exe) 'pythonw.exe'
    Start-Process -FilePath $pyw -ArgumentList ('"' + (Join-Path $THU_MUC 'app.py') + '"') -WorkingDirectory $THU_MUC
  }
  return 0
}

# Đặt QO_SETUP_CHI_NAP=1 để chỉ nạp các hàm (dùng khi kiểm thử), không chạy cài đặt
if (-not $env:QO_SETUP_CHI_NAP) { $kq = Invoke-CaiDat; exit ([int]($kq | Select-Object -Last 1)) }
