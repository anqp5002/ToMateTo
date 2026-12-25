param(
  [ValidateSet("up", "down", "status", "seed", "logs", "config")]
  [string]$Action = "up",
  [string]$EnvFile = ".env"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RepoRoot

$ComposeFiles = @(
  "-f", "infra/compose/base.yml",
  "-f", "infra/compose/identity.yml",
  "-f", "infra/compose/content.yml",
  "-f", "infra/compose/social.yml",
  "-f", "infra/compose/notification.yml",
  "-f", "infra/compose/discovery.yml",
  "-f", "infra/compose/edge.yml"
)

$EnvArgs = @()
if (Test-Path $EnvFile) {
  $EnvArgs = @("--env-file", $EnvFile)
} elseif ($Action -eq "up") {
  Write-Host "[Lưu ý] Chưa có $EnvFile -> dùng giá trị mặc định dev (AI_PROVIDER_URL trống)." -ForegroundColor Yellow
  Write-Host "        Sao chép .env.example thành .env để điền AI_PROVIDER_URL, AI_PROVIDER_KEY, SMTP..." -ForegroundColor Yellow
}

function Invoke-Compose([string[]]$ExtraArgs) {
  & docker compose @EnvArgs @ComposeFiles @ExtraArgs
  if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
  }
}

switch ($Action) {
  "config" {
    Invoke-Compose @("config", "--quiet")
    Write-Host "OK: Cấu hình 7 file docker compose hợp lệ." -ForegroundColor Green
  }
  "up" {
    Invoke-Compose @("up", "-d", "--build")
    $edgePort = 8080
    if (Test-Path $EnvFile) {
      $line = Get-Content $EnvFile | Where-Object { $_ -match "^EDGE_PORT=(\d+)" } | Select-Object -First 1
      if ($line -match "^EDGE_PORT=(\d+)") { $edgePort = $Matches[1] }
    }
    Write-Host ""
    Write-Host "Cụm ToMateTo đã khởi động!" -ForegroundColor Green
    Write-Host "  Edge GraphQL : http://127.0.0.1:$edgePort/graphql"
    Write-Host "  Edge Media   : http://127.0.0.1:$edgePort/media/"
    Write-Host "  Nạp seed mẫu : powershell -ExecutionPolicy Bypass -File infra/scripts/cluster.ps1 -Action seed"
    Write-Host "  Chạy Flutter Web:"
    Write-Host "    cd app; flutter run -d chrome --dart-define=GRAPHQL_URL=http://127.0.0.1:$edgePort/graphql"
    Write-Host "  Chạy Android Emulator:"
    Write-Host "    cd app; flutter run --dart-define=GRAPHQL_URL=http://10.0.2.2:$edgePort/graphql"
  }
  "down" {
    Invoke-Compose @("down")
  }
  "status" {
    Invoke-Compose @("ps")
  }
  "logs" {
    Invoke-Compose @("logs", "-f", "--tail", "60")
  }
  "seed" {
    Write-Host "Đang nạp dữ liệu demo 5 schema bằng db/seeds/seed_demo_cluster.py..." -ForegroundColor Cyan
    Invoke-Compose @("exec", "content", "python", "-m", "db.seeds.seed_demo_cluster", "--media-root", "/srv/uploads/media")
  }
}
