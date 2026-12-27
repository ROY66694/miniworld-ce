; mwce.iss — MWCE（miniworld-ce 迷你世界 AI 模组工具链）Inno Setup 6 安装 / 卸载向导
; 编译：installer\build.ps1（会先做 stage + UTF-8 BOM 处理，再调用 ISCC）
; 说明：
;   - 默认装到 {localappdata}\Programs\MWCE（per-user 可写目录：modgen 运行时会在里面写 config.local.json / modgen\logs\）
;   - 需要管理员（PrivilegesRequired=admin）：写 SYSTEM 计划任务、改 LimitBlankPasswordUse、安装 Python 到 Program Files 都要
;   - 真正的环境配置逻辑在 install_config.ps1（安装后执行），卸载清理在 uninstall_cleanup.ps1（卸载前弹窗勾选）

#ifndef MyAppVersion
  #define MyAppVersion "1.0.2"
#endif
#define MyAppName "MWCE"
#define MyAppPublisher "ROY66694"
#define MyAppURL "https://github.com/ROY66694/miniworld-ce"

[Setup]
AppId={{6C1F7D2A-9B54-4E0F-A3E1-2D7C8B9A6F10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} — 迷你世界 AI 模组工具链
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\MWCE
DefaultGroupName=MWCE
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=MWCE-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
CloseApplications=no
; 不用上次记住的任务勾选状态（Inno 默认 UsePreviousTasks=yes 会把旧的 Deselected Tasks 带过来 → 升级时 vdesk/showlog/桌面图标全被取消）
UsePreviousTasks=no
UninstallDisplayName={#MyAppName} — 迷你世界 AI 模组工具链
UninstallDisplayIcon={uninstallexe}
VersionInfoVersion={#MyAppVersion}
VersionInfoDescription=MWCE（miniworld-ce）安装程序
VersionInfoProductName={#MyAppName}

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "vdesk"; Description: "把迷你世界放进「虚拟桌面」子会话里开发（后台注入，不抢鼠标键盘焦点，推荐）"; GroupDescription: "环境选项："
Name: "showlog"; Description: "使用 modgen 时自动弹出「AI 操作日志」置顶悬浮窗"; GroupDescription: "环境选项："
Name: "blankpwd"; Description: "【仅无密码电脑】允许空密码账户用于虚拟桌面自动登录（改系统策略 LimitBlankPasswordUse=0，实验性，需要管理员；有密码的电脑不要勾）"; GroupDescription: "环境选项："; Flags: unchecked
Name: "desktopicon"; Description: "在桌面建一个「MWCE」快捷方式（打开主界面）"; GroupDescription: "快捷方式："
Name: "startupicon"; Description: "开机自启「AI 操作日志」悬浮窗（登录 Windows 后自动打开日志窗）"; GroupDescription: "快捷方式："; Flags: unchecked

[Files]
Source: "build\stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "install_config.ps1"; DestDir: "{tmp}"; Flags: dontcopy
Source: "uninstall_cleanup.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "detect_gamedir.ps1"; DestDir: "{tmp}"; Flags: dontcopy

[Dirs]
Name: "{app}\modgen\logs"

[InstallDelete]
; 1.0.0 的桌面快捷方式是「MWCE 操作日志」（直接开悬浮窗）；1.0.1 起桌面只留「MWCE」（开主界面）
Type: files; Name: "{autodesktop}\MWCE 操作日志.lnk"
Type: files; Name: "{userdesktop}\MWCE 操作日志.lnk"

[Icons]
Name: "{group}\打开 MWCE 主界面"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File ""{app}\tools\mwce_home.ps1"""; WorkingDir: "{app}"; Comment: "MWCE 主界面：选 AI → 复制接入提示词，外加常用入口"
Name: "{group}\打开「AI 操作日志」悬浮窗"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tools\actlog_viewer.ps1"""; WorkingDir: "{app}"; Comment: "MWCE 置顶操作日志悬浮窗"
Name: "{group}\使用说明（README）"; Filename: "{app}\README.md"
Name: "{group}\MWCE 项目主页（GitHub）"; Filename: "{#MyAppURL}"
Name: "{group}\卸载 MWCE"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MWCE"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File ""{app}\tools\mwce_home.ps1"""; WorkingDir: "{app}"; Comment: "MWCE 主界面"; Tasks: desktopicon
Name: "{userstartup}\MWCE 操作日志（开机自启）"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tools\actlog_viewer.ps1"""; WorkingDir: "{app}"; Tasks: startupicon

[Run]
Filename: "{app}\README.md"; Description: "打开使用说明（README）"; Flags: shellexec nowait postinstall skipifsilent

[Code]
var
  GameDirPage: TInputQueryWizardPage;
  OwidPage: TInputQueryWizardPage;
  PythonPage: TInputOptionWizardPage;
  PwdPage: TInputQueryWizardPage;
  UninstPartial: Boolean;

function IsDigits(const S: String): Boolean;
var
  i: Integer;
begin
  Result := S <> '';
  if not Result then Exit;
  for i := 1 to Length(S) do
    if (S[i] < '0') or (S[i] > '9') then
    begin
      Result := False;
      Exit;
    end;
end;

function B2S(b: Boolean): String;
begin
  if b then Result := '1' else Result := '0';
end;

function DetectWorldsText(): String;
var
  FR, FR2: TFindRec;
  Base, DataDir, Res, Nm: String;
begin
  Res := '';
  Base := ExpandConstant('{userappdata}');
  if FindFirst(Base + '\miniworddata*', FR) then
  begin
    try
      repeat
        if ((FR.Attributes and $10) <> 0) and (Length(FR.Name) >= 11) and
           (LowerCase(Copy(FR.Name, 1, 11)) = 'miniworddata') then
        begin
          DataDir := Base + '\' + FR.Name + '\data';
          if FindFirst(DataDir + '\w*', FR2) then
          begin
            try
              repeat
                if ((FR2.Attributes and $10) <> 0) and (Length(FR2.Name) > 1) and
                   (LowerCase(Copy(FR2.Name, 1, 1)) = 'w') then
                begin
                  Nm := Copy(FR2.Name, 2, Length(FR2.Name) - 1);
                  if IsDigits(Nm) then
                  begin
                    if Pos('|' + Nm + '|', Res) = 0 then
                    begin
                      if Res <> '' then Res := Res + '  ';
                      Res := Res + Nm;
                      if Length(Res) > 160 then Break;
                    end;
                  end;
                end;
              until not FindNext(FR2);
            finally
              FindClose(FR2);
            end;
          end;
        end;
      until not FindNext(FR);
    finally
      FindClose(FR);
    end;
  end;
  Result := Res;
end;

function DetectGameDirPS(): String;
var
  PS, OutFile, Params: String;
  ResultCode: Integer;
  Lines: TArrayOfString;
begin
  Result := '';
  PS := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(PS) then Exit;
  OutFile := ExpandConstant('{tmp}\mwce_detect_gamedir.txt');
  DeleteFile(OutFile);
  try
    ExtractTemporaryFile('detect_gamedir.ps1');
  except
    Exit;
  end;
  Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{tmp}\detect_gamedir.ps1') + '" -OutFile "' + OutFile + '"';
  Exec(PS, Params, ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // detect_gamedir.ps1 写的是 UTF-8 with BOM；LoadStringsFromFile 能正确按 Unicode 读（LoadStringFromFile→AnsiString 会把中文路径读乱码）
  if LoadStringsFromFile(OutFile, Lines) then
  begin
    if GetArrayLength(Lines) > 0 then
      Result := Trim(Lines[0]);
  end;
  DeleteFile(OutFile);
end;

procedure InitializeWizard();
var
  WTxt, GD, SubTxt: String;
begin
  GD := DetectGameDirPS();

  GameDirPage := CreateInputQueryPage(wpSelectDir,
    '迷你世界安装目录',
    'MWCE 需要知道迷你世界 PC 版（开发 3.0）装在哪里（那一层要有 MicroMiniNew.exe 或 minigameapp.exe），用来找游戏进程、启动游戏和注入。',
    '若下面已自动填好且正确就直接「下一步」；找不到或不正确也可以留空（之后在 config.local.json 的 "game_dir" 里改）。');
  GameDirPage.Add('迷你世界（启动器）目录（可留空，可直接粘贴路径）：', False);
  GameDirPage.Values[0] := GD;

  WTxt := DetectWorldsText();
  if WTxt <> '' then
    SubTxt := '检测到本机存档目录（w<数字>）：' + WTxt + #13#10 +
      '把要用来开发的那个世界的数字填到下面；不确定或没有就留空，之后在 config.local.json 的 "owid" 填。'
  else
    SubTxt := '填目标世界 ID（纯数字，就是存档目录 w<数字> 里的那串数字）；没有就留空，之后在 config.local.json 的 "owid" 填。';
  OwidPage := CreateInputQueryPage(GameDirPage.ID,
    '迷你世界世界 ID（owid）',
    'AI 自动试玩 / 自检 / 闭环修改需要一个「开发 3.0」世界的数字 ID。',
    SubTxt);
  OwidPage.Add('世界 ID（owid，纯数字，可留空）：', False);

  PythonPage := CreateInputOptionPage(OwidPage.ID,
    'Python 环境',
    'MWCE 的 modgen 需要 Python 3.11 ~ 3.13，以及一份独立虚拟环境（venv：mwrc / miniworld-mcp / pillow）。',
    '选好后安装程序自动建 venv 并安装依赖（需要联网 pip）。', True, False);
  PythonPage.Add('用本机已有的 Python 3.11~3.13（没找到就自动安装 Python 3.13）');
  PythonPage.Add('安装程序自动安装 Python 3.13（官方安装包，静默安装，需要联网）');
  PythonPage.Add('跳过（我自己配；稍后按 README 手动建 venv）');
  PythonPage.Values[0] := True;

  SubTxt :=
    '● 电脑本来就没有密码 → 两个框都留空，并在「任务」页勾选「仅无密码电脑：允许空密码账户用于虚拟桌面自动登录」（会改系统策略 LimitBlankPasswordUse=0，需要管理员，属实验性）。' + #13#10 +
    '● 电脑有密码 → 填在下面，两次要一致（只用于虚拟桌面子会话自动登录，主桌面照常用 PIN / 指纹登录）。' + #13#10 +
    '● 不想现在填 → 留空即可；以后随时运行  tools\vdesk\vdesk.py set-password  补上（同样 DPAPI 本地加密保存）。';
  PwdPage := CreateInputQueryPage(PythonPage.ID,
    'Windows 账户密码（可选，只用于「虚拟桌面」自动登录）',
    '密码只在本机校验一次，然后用 Windows DPAPI（当前 Windows 用户）加密后保存在本机 config.local.json 的 vdesk_password_dpapi 字段里 —— 不联网、不上传云端，别的 Windows 用户或别的电脑解不开。',
    SubTxt);
  PwdPage.Add('Windows 密码（留空 = 不填）：', True);
  PwdPage.Add('再输一次（两次须一致）：', True);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  GM, OW: String;
begin
  Result := True;
  if WizardSilent() then Exit;
  if CurPageID = GameDirPage.ID then
  begin
    GM := Trim(GameDirPage.Values[0]);
    // 允许直接粘贴带引号的路径（"E:\...\miniworldLauncher"）
    if (Length(GM) >= 2) and (GM[1] = '"') and (GM[Length(GM)] = '"') then
      GM := Trim(Copy(GM, 2, Length(GM) - 2));
    GameDirPage.Values[0] := GM;
    if GM <> '' then
    begin
      if not DirExists(GM) then
      begin
        SuppressibleMsgBox('目录不存在：' + GM + #13#10 + '请检查，或留空跳过（之后在 config.local.json 的 "game_dir" 修改）。', mbError, MB_OK, IDOK);
        Result := False;
        Exit;
      end;
      if (not FileExists(GM + '\MicroMiniNew.exe')) and (not FileExists(GM + '\minigameapp.exe')) and
         (not FileExists(GM + '\miniworldLauncher.exe')) then
      begin
        if SuppressibleMsgBox('该目录下没找到 MicroMiniNew.exe / minigameapp.exe / miniworldLauncher.exe，看起来不像迷你世界目录。' + #13#10 + '仍要继续吗？', mbConfirmation, MB_YESNO, IDYES) = IDNO then
        begin
          Result := False;
          Exit;
        end;
      end;
    end;
  end
  else if CurPageID = OwidPage.ID then
  begin
    OW := Trim(OwidPage.Values[0]);
    if (OW <> '') and (not IsDigits(OW)) then
    begin
      SuppressibleMsgBox('世界 ID（owid）只能是纯数字，或留空。', mbError, MB_OK, IDOK);
      Result := False;
      Exit;
    end;
  end
  else if CurPageID = PwdPage.ID then
  begin
    if PwdPage.Values[0] <> PwdPage.Values[1] then
    begin
      SuppressibleMsgBox('两次输入的 Windows 密码不一致，请重新输入（或两个都留空）。', mbError, MB_OK, IDOK);
      Result := False;
      Exit;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Params, PS, PwdFile, TmpPs1, PyMode, PwMode, Summary: String;
  ResultCode, i, n: Integer;
  Lines: TArrayOfString;
begin
  if CurStep <> ssPostInstall then Exit;

  PS := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(PS) then PS := 'powershell.exe';

  ExtractTemporaryFile('install_config.ps1');
  TmpPs1 := ExpandConstant('{tmp}\install_config.ps1');

  PwdFile := ExpandConstant('{tmp}\mwce_setup_pwd.txt');
  if PwdPage.Values[0] <> '' then
    SaveStringToFile(PwdFile, PwdPage.Values[0], False)
  else
    DeleteFile(PwdFile);

  if PythonPage.Values[0] then PyMode := 'auto'
  else if PythonPage.Values[1] then PyMode := 'install'
  else PyMode := 'skip';

  if PwdPage.Values[0] <> '' then PwMode := 'user'
  else if WizardIsTaskSelected('vdesk') then PwMode := 'blank'
  else PwMode := 'skip';

  Params := '-NoProfile -ExecutionPolicy Bypass -File "' + TmpPs1 + '"' +
    ' -AppDir "' + ExpandConstant('{app}') + '"' +
    ' -GameDir "' + Trim(GameDirPage.Values[0]) + '"' +
    ' -Owid "' + Trim(OwidPage.Values[0]) + '"' +
    ' -Vdesk ' + B2S(WizardIsTaskSelected('vdesk')) +
    ' -ShowLog ' + B2S(WizardIsTaskSelected('showlog')) +
    ' -PythonMode ' + PyMode +
    ' -PasswordMode ' + PwMode +
    ' -AllowBlank ' + B2S(WizardIsTaskSelected('blankpwd')) +
    ' -PasswordFile "' + PwdFile + '"' +
    ' -ResultFile "' + ExpandConstant('{app}\install_result.txt') + '"';

  try
    WizardForm.StatusLabel.Caption := '正在配置环境：写配置、DPAPI 加密保存密码、建 Python 虚拟环境并安装依赖（可能要几分钟，请勿关闭）…';
  except
  end;

  Exec(PS, Params, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode);
  DeleteFile(PwdFile);

  Summary := '';
  if LoadStringsFromFile(ExpandConstant('{app}\install_result.txt'), Lines) then
  begin
    n := GetArrayLength(Lines);
    if n > 30 then n := 30;
    for i := 0 to n - 1 do
      Summary := Summary + #13#10 + Lines[i];
  end;

  if ResultCode = 0 then
    SuppressibleMsgBox('环境配置完成。' + Summary + #13#10 + #13#10 +
      '详细结果已保存到：' + ExpandConstant('{app}\install_result.txt') + #13#10 +
      '使用前请先读 README.md / SKILL.md。', mbInformation, MB_OK, IDOK)
  else
    SuppressibleMsgBox('环境配置脚本返回错误（代码 ' + IntToStr(ResultCode) + '），部分配置没完成。' + Summary + #13#10 + #13#10 +
      '可以稍后重跑安装程序（覆盖安装）或按 README 手动配置；也可以把 install_result.txt 发给 AI 帮忙看。', mbError, MB_OK, IDOK);
end;

function InitializeUninstall(): Boolean;
var
  PS, TmpPs1, Params: String;
  ResultCode: Integer;
begin
  Result := True;
  UninstPartial := False;
  PS := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(PS) then PS := 'powershell.exe';
  // 注意：Inno 不允许在卸载阶段用 ExtractTemporaryFile（会抛异常），所以脚本是安装时随 [Files] 装到 {app}\installer\ 的
  TmpPs1 := ExpandConstant('{app}\installer\uninstall_cleanup.ps1');
  if not FileExists(TmpPs1) then
  begin
    SuppressibleMsgBox('没找到卸载清理脚本（{app}\installer\uninstall_cleanup.ps1），将只卸载程序本体并尝试删除安装目录。', mbError, MB_OK, IDOK);
    Result := True;
    Exit;
  end;
  Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + TmpPs1 + '" -AppDir "' + ExpandConstant('{app}') + '"';
  if UninstallSilent() then Params := Params + ' -Silent';
  if not Exec(PS, Params, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    SuppressibleMsgBox('无法启动卸载清理脚本，已取消卸载。', mbError, MB_OK, IDOK);
    Result := False;
    Exit;
  end;
  DeleteFile(TmpPs1);
    if ResultCode = 2 then
  begin
    Result := False;
    Exit;
  end;
  if ResultCode = 3 then UninstPartial := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if not UninstPartial then
      DelTree(ExpandConstant('{app}'), True, True, True);
  end;
end;