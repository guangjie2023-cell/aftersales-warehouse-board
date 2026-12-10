# 在桌面创建"售后旧件仓库看板"图标；可选：开机自动在后台启动
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$lnk = $ws.CreateShortcut((Join-Path $desk '售后旧件仓库看板.lnk'))
$lnk.TargetPath = "$env:WINDIR\System32\wscript.exe"
$lnk.Arguments = '"' + (Join-Path $dir 'launch.vbs') + '"'
$lnk.WorkingDirectory = $dir
$lnk.IconLocation = (Join-Path $dir 'static\icon.ico')
$lnk.Description = '售后旧件仓库看板'
$lnk.Save()
Write-Host '桌面图标已创建：售后旧件仓库看板'
$ans = Read-Host '是否设置开机自动在后台启动（保证每天的超期邮件能按时发出）？输入 Y 后回车，其他键跳过'
if ($ans -eq 'Y' -or $ans -eq 'y') {
  $startup = [Environment]::GetFolderPath('Startup')
  $s = $ws.CreateShortcut((Join-Path $startup '售后旧件仓库看板(后台).lnk'))
  $s.TargetPath = "$env:WINDIR\System32\wscript.exe"
  $s.Arguments = '"' + (Join-Path $dir 'launch.vbs') + '" /silent'
  $s.WorkingDirectory = $dir
  $s.IconLocation = (Join-Path $dir 'static\icon.ico')
  $s.Save()
  Write-Host '已设置开机自动启动。'
}
