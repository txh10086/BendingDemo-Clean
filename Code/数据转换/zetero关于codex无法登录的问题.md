 ，v26.13.0 也满足版本要求。** Zotero 提示“未找到”，通常是因为它找不到 Node.js 的路径，或者安装后还没重新启动。

我检查到 Windows 的 PATH 中没有 Node.js 安装目录。可以这样处理：

1. 在截图中只有 `>` 的 Node.js 窗口里输入，按回车：

   ```javascript
   process.execPath
   ```

   它会显示 `node.exe` 的实际位置。

2. 复制它所在的**文件夹路径**。例如显示：

   ```text
   D:\Software\nodejs\node.exe
   ```

   就复制 `D:\Software\nodejs`，不要包含 `node.exe` 和引号。

3. 在 Windows 开始菜单搜索 **“编辑账户的环境变量”**，打开后，选中上方用户变量中的 **Path → 编辑 → 新建**，粘贴该文件夹路径，然后一路点“确定”。

4. **完全退出 Zotero，再重新打开。** 如果仍然提示未找到，重启电脑后再试。

不确定路径怎么填的话，把 `process.execPath` 的输出发来即可。

> 已经设置环境变量了，还是找不到
>
> User context
>
> Images:
> - `C:/Users/lps/AppData/Local/Temp/codex-clipboard-6ebe3a8d-e4c2-4a09-b10f-6f8aaa43733e.png`

<details><summary>6 previous messages</summary>

> 我先核    对保存的 Node.js 路径和 Zotero 的检测方式，看看是路径没有生效，还是插件检测出了问题。
>
> <details><summary>Ran 3 commands</summary>
>
> - Ran `'User PATH:'
> [Environment]::GetEnvironmentVariable('Path','User')
> 'Machine PATH:'
> [Environment]::GetEnvironmentVariable('Path','Machine')
> 'Running processes:'
> Get-Process zotero,node -ErrorAction SilentlyContinue | Select-Object ProcessName, Id, StartTime, Path
> 'Zotero profiles:'
> Get-Content -LiteralPath 'C:\Users\lps\AppData\Roaming\Zotero\Zotero\profiles.ini' -ErrorAction SilentlyContinue
> 'Known Node installations:'
> Get-Item -LiteralPath 'C:\Program Files\nodejs\node.exe','D:\Software\nodejs\node.exe','C:\Users\lps\.local\bin\node.exe' -ErrorAction SilentlyContinue | Select-Object FullName`
> - Ran `'Actual D drive:'
> Get-ChildItem -LiteralPath 'D:\Software' -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'node|zotero' } | Select-Object Name, FullName
> 'Node installer registration:'
> Get-ItemProperty 'HKLM:\SOFTWARE\Node.js','HKCU:\SOFTWARE\Node.js' -ErrorAction SilentlyContinue | Select-Object InstallPath, Version`
> - Ran `Get-ChildItem -LiteralPath 'D:\Software\nodejs' -Force -ErrorAction Continue | Select-Object Name, Mode, Length
> 'Node via saved PATH:'
> $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
> where.exe node
> node --version
> 'Zotero extensions:'
> Get-ChildItem -LiteralPath 'C:\Users\lps\AppData\Roaming\Zotero\Zotero\Profiles\ownckgqs.default\extensions' -ErrorAction SilentlyContinue | Select-Object Name, Length, FullName`
>
> </details>
>
> 请在之前显示“Welcome to Node.js”的窗口中输入 process.execPath 并按回车，把输出的完整路径复制给我。当前 PATH 里的 D:\Software\nodejs 在这边检查不到，需要确认 node.exe 的实际位置。
>
> <details><summary>Ran 2 commands</summary>
>
> - Ran `'Node process executable paths:'
> Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction SilentlyContinue | Select-Object ProcessId, ExecutablePath
> 'Node shortcuts:'
> $shortcutRoots = @('C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Node.js','C:\Users\lps\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Node.js')
> $nodeShell = New-Object -ComObject WScript.Shell
> foreach ($shortcutRoot in $shortcutRoots) {
>   Get-ChildItem -LiteralPath $shortcutRoot -Filter '*.lnk' -ErrorAction SilentlyContinue | ForEach-Object {
>     $nodeShortcut = $nodeShell.CreateShortcut($_.FullName)
>     [PSCustomObject]@{Name=$_.Name;Target=$nodeShortcut.TargetPath; WorkingDirectory=$nodeShortcut.WorkingDirectory}
>   }
> }
> 'Plugin node detection snippets:'
> Add-Type -AssemblyName System.IO.Compression.FileSystem
> $pluginArchive = [IO.Compression.ZipFile]::OpenRead('C:\Users\lps\AppData\Roaming\Zotero\Zotero\Profiles\ownckgqs.default\extensions\chat@zotero-mcp.xpi')
> try {
>  foreach ($pluginEntry in $pluginArchive.Entries) {
>   if ($pluginEntry.FullName -match '\.(js|json)$') {
>    $pluginReader = [IO.StreamReader]::new($pluginEntry.Open())
>    try { $pluginText=$pluginReader.ReadToEnd() } finally { $pluginReader.Dispose() }
>    $nodeMatches = [regex]::Matches($pluginText, '.{0,200}(?:where\.exe|node\.exe|未找到 Node|nodePath|findNode|NODE_PATH).{0,350}')
>    foreach ($nodeMatch in $nodeMatches | Select-Object -First 12) { $pluginEntry.FullName + ': ' + $nodeMatch.Value }
>   }
>  }
> } finally { $pluginArchive.Dispose() }`
> - Ran `Add-Type -AssemblyName System.IO.Compression.FileSystem
> $pluginArchive = [IO.Compression.ZipFile]::OpenRead('C:\Users\lps\AppData\Roaming\Zotero\Zotero\Profiles\ownckgqs.default\extensions\chat@zotero-mcp.xpi')
> try {
>  $pluginReader = [IO.StreamReader]::new($pluginArchive.GetEntry('panel.js').Open())
>  try { $pluginText=$pluginReader.ReadToEnd() } finally { $pluginReader.Dispose() }
>  foreach ($pattern in @('.{0,300}baseEnv.{0,700}', '.{0,400}nodeMissing.{0,500}', '.{0,200}nodePath.{0,600}', '.{0,200}function Vn.{0,1000}')) {
>   [regex]::Matches($pluginText,$pattern) | Select-Object -First 6 | ForEach-Object { $_.Value }
>  }
> } finally { $pluginArchive.Dispose() }`
>
> </details>
>
> **请在之前显示“Welcome to Node.js”的窗口中输入 process.execPath 并按回车，把输出的完整路径复制给我。当前 PATH 里的 D:\Software\nodejs 在这边检查不到，需要确认 node.exe 的实际位置。**
>
> 'C:\\Users\\lps\\Downloads\\node-v26.13.0-win-x64\\node-v26.13.0-win-x64\\node.exe'
>
> <details><summary>Ran a command</summary>
>
> - Ran `$actualNode = 'C:\Users\lps\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64\node.exe'
> Test-Path -LiteralPath $actualNode
> if (Test-Path -LiteralPath $actualNode) { & $actualNode --version }
> Get-Item -LiteralPath 'C:\Users\lps\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64\npm.cmd' -ErrorAction SilentlyContinue | Select-Object FullName`
>
> </details>
> </details>

**找到原因了：PATH 中填的是之前举例的 `D:\Software\nodejs`，实际安装位置在 Downloads 文件夹。** 我已验证实际位置的 Node.js 能正常运行。

请在环境变量 **Path** 中，把 `D:\Software\nodejs` 改为下面这一整行：

```text
C:\Users\lps\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64
```

不要加引号，也不要在末尾加 `node.exe`，路径中重复的两层文件夹需要保留。

保存后：

1. 新开一个 PowerShell 窗口，执行 `node -v`，应显示 `v26.13.0`。
2. 完全退出 Zotero，再打开并点击“重新检查”。

如果终端能显示版本而 Zotero 仍找不到，重启电脑后再检查。

> User context
>
> Images:
> - `C:/Users/lps/AppData/Local/Temp/codex-clipboard-c6bb6595-ce11-4050-99e7-42a360180431.png`
> - `C:/Users/lps/AppData/Local/Temp/codex-clipboard-08b71809-2965-4624-8b76-b96e15f28451.png`

<details><summary>3 previous messages</summary>

> 现在提示变成了 Codex 未安装或未登录，说明已经通过了 Node.js 检测。我会使用 OpenAI Docs 技能核对安装和登录步骤。
>
> <details><summary>Ran 4 commands</summary>
>
> <details><summary>Explored a file</summary>
>
> - Read `./.codex/skills/.system/openai-docs/SKILL.md`
>
> </details>
>
> - Ran `$codexDocPage = Invoke-WebRequest -Uri 'https://developers.openai.com/codex/cli/' -UseBasicParsing
> $codexDocText = [System.Net.WebUtility]::HtmlDecode(($codexDocPage.Content -replace '<script\b[^>]*>[\s\S]*?</script>','' -replace '<style\b[^>]*>[\s\S]*?</style>','' -replace '<[^>]+>',' ' -replace '\s+',' '))
> [regex]::Matches($codexDocText,'.{0,150}(?:npm i -g|npm install -g|sign in|ChatGPT account).{0,220}') | Select-Object -First 10 | ForEach-Object { $_.Value }`
>
> - Ran `$codexDocPage = Invoke-WebRequest -Uri 'https://developers.openai.com/codex/cli/' -UseBasicParsing
> $codexDocText = [System.Net.WebUtility]::HtmlDecode(($codexDocPage.Content -replace '<script\b[^>]*>[\s\S]*?</script>','' -replace '<style\b[^>]*>[\s\S]*?</style>','' -replace '<[^>]+>',' ' -replace '\s+',' '))
> [regex]::Matches($codexDocText,'.{0,150}(?:npm i -g|npm install -g|sign in|ChatGPT account).{0,220}') | Select-Object -First 10 | ForEach-Object { $_.Value }`
>
> - Ran `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
> 'Commands visible from saved PATH:'
> Get-Command node, npm.cmd, codex.cmd, codex.exe -ErrorAction SilentlyContinue | Select-Object Name, Source
> 'Global npm Codex launchers:'
> Get-Item -LiteralPath 'C:\Users\lps\AppData\Roaming\npm\codex.cmd','C:\Users\lps\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64\codex.cmd' -ErrorAction SilentlyContinue | Select-Object FullName`
>
> - Ran `$codexAuthPage = Invoke-WebRequest -Uri 'https://developers.openai.com/codex/auth/' -UseBasicParsing
> $codexAuthText = [System.Net.WebUtility]::HtmlDecode(($codexAuthPage.Content -replace '<script\b[^>]*>[\s\S]*?</script>','' -replace '<style\b[^>]*>[\s\S]*?</style>','' -replace '<[^>]+>',' ' -replace '\s+',' '))
> [regex]::Matches($codexAuthText,'.{0,100}(?:codex login|login status|Sign in with ChatGPT).{0,250}') | Select-Object -First 8 | ForEach-Object { $_.Value }`
>
> </details>
>
> 插件现在需要的是能在命令行中运行并登录的 Codex。我在确认它是否已经安装；接下来只需补齐安装或登录这一步。
> </details>

**Node.js 已经识别成功了。现在缺的是 Codex 命令行工具及登录。** 我检查到当前尚找不到 `codex` 命令。

请在 **PowerShell** 中逐行执行：

① 安装 Codex，等待完成：

```powershell
npm.cmd install -g @openai/codex
```

② 登录，按提示在浏览器中使用 ChatGPT 账号完成授权：

```powershell
codex.cmd login
```

③ 检查登录状态：

```powershell
codex.cmd login status
```

成功后，**完全退出并重新打开 Zotero，再点击“重新检查”**。

如果第二步提示找不到 `codex.cmd`，先关闭 PowerShell 并重新打开，再执行第二步。其他报错直接发来。

登录方式参考：[OpenAI 官方说明](https://developers.openai.com/codex/auth/)。

> 用api登录，怎么解决
>
> User context
>
> Images:
> - `C:/Users/lps/AppData/Local/Temp/codex-clipboard-58854fc7-ac73-4cf9-8fd1-ebc10147760d.png`

<details><summary>2 previous messages</summary>

> 可以用 API 密钥。我先确认这个插件的 API 设置入口，看看怎样让 Zotero 使用密钥。不要把密钥发到聊天里。
>
> <details><summary>Ran 2 commands</summary>
>
> - Ran `Add-Type -AssemblyName System.IO.Compression.FileSystem
> $apiPluginArchive = [IO.Compression.ZipFile]::OpenRead('C:\Users\lps\AppData\Roaming\Zotero\Zotero\Profiles\ownckgqs.default\extensions\chat@zotero-mcp.xpi')
> try {
>  $apiPluginReader = [IO.StreamReader]::new($apiPluginArchive.GetEntry('panel.js').Open())
>  try { $apiPluginText=$apiPluginReader.ReadToEnd() } finally { $apiPluginReader.Dispose() }
>  foreach ($apiPattern in @('.{0,120}"[^"\r\n]*(?:apiKey|baseUrl|auth|provider|apiMode)[^"\r\n]*":"[^"\r\n]*".{0,180}', '.{0,200}auth===?"api[^"\r\n]*".{0,400}', '.{0,200}OPENAI_BASE_URL.{0,400}')) {
>  [regex]::Matches($apiPluginText,$apiPattern) | Select-Object -First 28 | ForEach-Object { $_.Value }
>  }
> } finally { $apiPluginArchive.Dispose() }`
> - Ran `Add-Type -AssemblyName System.IO.Compression.FileSystem
> $apiZip = [IO.Compression.ZipFile]::OpenRead('C:\Users\lps\AppData\Roaming\Zotero\Zotero\Profiles\ownckgqs.default\extensions\chat@zotero-mcp.xpi')
> try {
>  $apiReader = [IO.StreamReader]::new($apiZip.GetEntry('panel.js').Open())
>  try { $apiText=$apiReader.ReadToEnd() } finally { $apiReader.Dispose() }
>  $apiChineseIndex = $apiText.IndexOf('"settings.signInWith":"登录方式"')
>  if ($apiChineseIndex -ge 0) { $apiText.Substring([Math]::Max(0,$apiChineseIndex-2400),5600) }
>  foreach ($apiPattern in @('.{0,220}settings\.apiKey\).{0,1400}', '.{0,350}settings\.apiKey.{0,800}', '.{0,250}apiKeyVars.{0,500}', '.{0,250}auth:"api[^"\r\n]*".{0,800}')) {
>  [regex]::Matches($apiText,$apiPattern) | Where-Object { $_.Value -notmatch '"settings.apiKey":' } | Select-Object -First 5 | ForEach-Object { $_.Value }
>  }
> } finally { $apiZip.Dispose() }`
>
> </details>
> </details>

**可以用 API 密钥，无需通过浏览器登录 ChatGPT。** 我确认这个插件提供了 API 密钥入口；当前提示说明它还在使用“订阅”登录方式。

按下面操作：

1. 点击截图中的 **“打开设置”**。
2. 在 **“智能体”** 中选择 **Codex**。
3. 将 **“登录方式”从“订阅”改为“API 密钥”**。
4. 粘贴你的 **OpenAI API 密钥**，点击 **“保存”**。
5. 返回并点击 **“重新检查”**，然后新建对话。

如果仍提示“请安装 Codex”，先在 PowerShell 中执行：

```powershell
npm.cmd install -g @openai/codex
```

安装完成后重启 Zotero。使用插件内的密钥设置时，不必再执行 `codex login`。

**如果你用的是第三方中转 API**，还需要配置对应的服务地址，单填密钥可能不够。请告诉我是 OpenAI 官方还是第三方；第三方可以发服务商名称和 API 地址，**不要发送密钥**。

API 使用按量计费，独立于 ChatGPT 订阅。

> User  **Codex 已安装成功，现在缺的是 API 登录。** 我确认了插件的检测逻辑：它仍会检查 Codex 命令行的登录状态。之前说只在插件里填密钥就够了，需要更正。
>

如果使用的是 **OpenAI 官方 API 密钥**，按下面操作，每次执行一行：

① 你截图中是 CMD，先切换到 PowerShell：

```cmd
powershell
```

② 输入下面一行，按回车后粘贴密钥，再按回车。密钥会隐藏显示：

```powershell
$apiKey = Read-Host "请粘贴 OpenAI API 密钥" -AsSecureString
```

③ 使用密钥登录：

```powershell
[System.Net.NetworkCredential]::new("", $apiKey).Password | codex.cmd login --with-api-key
```

④ 检查是否成功：

```powershell
codex.cmd login status
```

成功后，重启 Zotero，保持插件登录方式为 **“API 密钥”**，再点击“重新检查”。

**如果是第三方中转密钥**，先告诉我服务商名称和 API 地址，需要另配服务地址。不要发送密钥。

参考：[OpenAI 官方登录说明](https://developers.openai.com/codex/auth/)。

> User context
>
> Images:
> - `C:/Users/lps/AppData/Local/Temp/codex-clipboard-6ad6f6aa-96cb-4ba2-b28b-b988d615301d.png`

报错是 **当前 PowerShell 找不到 `codex.cmd`**，还没执行到 API 登录。直接使用完整路径即可。

另外，**截图中的密钥已明文暴露，请先在服务商后台撤销它并生成新密钥**，不要继续使用旧密钥。

在当前 PowerShell 中逐行执行：

① 输入这一行后按回车，再粘贴**新密钥**并按回车。不要把命令中的提示文字替换成密钥：

```powershell
$apiKey = Read-Host "请在此提示后粘贴新密钥" -AsSecureString
```

② 使用完整路径登录：

```powershell
[System.Net.NetworkCredential]::new("", $apiKey).Password | & "$env:USERPROFILE\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64\codex.cmd" login --with-api-key
```

③ 检查登录状态：

```powershell
& "$env:USERPROFILE\Downloads\node-v26.13.0-win-x64\node-v26.13.0-win-x64\codex.cmd" login status
```

成功后重启 Zotero，再点“重新检查”。如果使用第三方 API，还需要配置服务地址；可以发服务商名称和地址，**不要再发密钥**。