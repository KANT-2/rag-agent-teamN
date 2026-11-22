# 교실 Wi-Fi(KANT_16F)에서 제출용 서버를 띄운다.
#   cd submission
#   powershell -ExecutionPolicy Bypass -File scripts\start_classroom.ps1            # 확인 후 서버 실행
#   powershell -ExecutionPolicy Bypass -File scripts\start_classroom.ps1 -CheckOnly # 확인만
# 이 스크립트는 방화벽·네트워크 설정을 바꾸지 않는다 (읽기만 한다).
param([int]$Port = 8001, [switch]$CheckOnly)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "== 1) 연결된 Wi-Fi =="
$ssid = (netsh wlan show interfaces | Select-String '^\s*SSID\s*:' | Select-Object -First 1)
if ($ssid) { Write-Host ("  " + ($ssid.ToString().Split(':', 2)[1].Trim())) } else { Write-Host "  Wi-Fi 연결 정보 없음" }

Write-Host "== 2) 제출할 주소 =="
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown' }
foreach ($ip in $ips) { Write-Host ("  http://{0}:{1}   ({2})" -f $ip.IPAddress, $Port, $ip.InterfaceAlias) }
Write-Host "  → Wi-Fi 쪽 주소를 Portal [Agent 설정]에 저장 (10.2.x.x 형태일 것)"

Write-Host "== 3) 방화벽 =="
$rule = Get-NetFirewallPortFilter -Protocol TCP -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -eq "$Port" } | Get-NetFirewallRule -ErrorAction SilentlyContinue |
    Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' }
if ($rule) {
    Write-Host "  $Port 포트 인바운드 허용 규칙 있음: $($rule[0].DisplayName)"
} else {
    Write-Host "  $Port 포트 허용 규칙이 없습니다. 아래 둘 중 하나를 직접 하세요."
    Write-Host "  (가) 서버를 처음 켤 때 Windows 방화벽 창이 뜨면 [액세스 허용] 클릭 (공용·개인 네트워크 둘 다 체크)"
    Write-Host "  (나) '관리자 권한' PowerShell 에서:"
    Write-Host "      New-NetFirewallRule -DisplayName 'RAG Agent $Port' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any"
}

Write-Host "== 4) 확인 방법 =="
Write-Host "  휴대폰을 같은 KANT_16F 에 연결하고 브라우저로  http://<위 주소>:$Port/health  → {""status"":""ok""} 가 보이면 성공"
Write-Host "  또는 다른 터미널:  .\.venv\Scripts\python.exe scripts\check_agent.py --base-url http://<위 주소>:$Port --submit"

if ($CheckOnly) { return }

Write-Host "== 5) 서버 시작 (끄려면 Ctrl+C, 평가 결과가 나올 때까지 끄지 말 것) =="
& .\.venv\Scripts\python.exe -m uvicorn rag_agent.main:app --host 0.0.0.0 --port $Port
