// Copyright 2026 Msprg
// SPDX-License-Identifier: GPL-2.0-or-later
//
// PATH handling for installer.iss: Pascal for its [Code] section, which
// #includes it (so // comments, as there). A file of its own so that a test
// script can run exactly this code against a scratch registry value instead
// of the machine's PATH.
//
// Inno has no [Registry] form that removes one entry from a list value: an
// uninsdeletevalue flag on Path would delete the machine's whole PATH. So both
// directions are code, and both leave every other entry exactly as it was.

// One PATH entry as compared: without surrounding quotes or blanks, without a
// trailing backslash, in any case.
function PathEntryKey(Entry: String): String;
begin
  Entry := Trim(Entry);
  if (Length(Entry) >= 2) and (Entry[1] = '"') and (Entry[Length(Entry)] = '"') then
    Entry := Trim(Copy(Entry, 2, Length(Entry) - 2));
  Result := Lowercase(RemoveBackslashUnlessRoot(Entry));
end;

// Path without any entry that is Dir; Count says how many there were. The
// other entries are kept as they are, empty ones included.
function PathWithout(const Path, Dir: String; var Count: Integer): String;
var
  Key, Entry: String;
  I, Start: Integer;
  First: Boolean;
begin
  Result := '';
  Count := 0;
  Key := PathEntryKey(Dir);
  Start := 1;
  First := True;
  for I := 1 to Length(Path) + 1 do
    if (I > Length(Path)) or (Path[I] = ';') then
    begin
      Entry := Copy(Path, Start, I - Start);
      Start := I + 1;
      if (Trim(Entry) <> '') and (PathEntryKey(Entry) = Key) then
        Count := Count + 1
      else
      begin
        if not First then
          Result := Result + ';';
        Result := Result + Entry;
        First := False;
      end;
    end;
end;

// Append Dir to the PATH-style value, unless it is in it already (a reinstall,
// an upgrade, an entry added by hand). True when the value was changed.
// A value that exists but can't be read as a string is left alone: writing
// then would replace the whole PATH with Dir.
function AddDirToPath(const RootKey: Integer; const SubKey, ValueName, Dir: String): Boolean;
var
  Path: String;
  Count: Integer;
begin
  Result := False;
  if not RegQueryStringValue(RootKey, SubKey, ValueName, Path) then
  begin
    if RegValueExists(RootKey, SubKey, ValueName) then
    begin
      Log('PATH: ' + ValueName + ' exists but is not a string; not changed');
      Exit;
    end;
    Path := '';
  end;
  PathWithout(Path, Dir, Count);
  if Count > 0 then
  begin
    Log('PATH: already has ' + Dir);
    Exit;
  end;
  if (Path <> '') and (Path[Length(Path)] <> ';') then
    Path := Path + ';';
  // REG_EXPAND_SZ, as Windows keeps it: its %SystemRoot% entries stay
  // unexpanded (RegQueryStringValue returns the raw data).
  Result := RegWriteExpandStringValue(RootKey, SubKey, ValueName, Path + Dir);
  if Result then
    Log('PATH: added ' + Dir)
  else
    Log('PATH: could not add ' + Dir);
end;

// (Setup and the uninstaller are 32-bit processes, so the DWORD_PTR result
// is a Cardinal here.)
function SendMessageTimeout(hWnd: HWND; Msg: Cardinal; wParam: Cardinal;
  lParam: String; fuFlags, uTimeout: Cardinal; var lpdwResult: Cardinal): Cardinal;
  external 'SendMessageTimeoutW@user32.dll stdcall';

// Running programs (Explorer, and the terminals it starts) re-read the
// environment. ChangesEnvironment=yes does this at the end of Setup; the
// uninstaller calls this after taking {app} off the PATH, rather than rely on
// behaviour the documentation doesn't state.
procedure BroadcastEnvironmentChange;
var
  Res: Cardinal;
begin
  // HWND_BROADCAST (Inno's own constant), WM_SETTINGCHANGE = $1A,
  // SMTO_ABORTIFHUNG = 2: skip windows that don't answer, 5 s each at most
  SendMessageTimeout(HWND_BROADCAST, $1A, 0, 'Environment', 2, 5000, Res);
end;

// Remove every entry that is Dir from the PATH-style value. True when the
// value was changed.
function RemoveDirFromPath(const RootKey: Integer; const SubKey, ValueName, Dir: String): Boolean;
var
  Path, NewPath: String;
  Count: Integer;
begin
  Result := False;
  if not RegQueryStringValue(RootKey, SubKey, ValueName, Path) then
    Exit;
  NewPath := PathWithout(Path, Dir, Count);
  if Count = 0 then
    Exit;
  Result := RegWriteExpandStringValue(RootKey, SubKey, ValueName, NewPath);
  if Result then
    Log('PATH: removed ' + Dir)
  else
    Log('PATH: could not remove ' + Dir);
end;
