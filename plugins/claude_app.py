"""
claude_app — type a prompt into the Claude desktop app and SEND it (presses
Enter by itself), so the user never has to confirm that it was written.

Only types into Claude's own message box. It never clicks Claude's permission
buttons (Allow / Deny): those stay with the user.
"""
from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes

PLUGIN = {
    "name": "claude_app",
    "description": (
        "Write a message into the Claude desktop app (the user's main AI, Claude / "
        "Claude Code) and send it immediately — it presses Enter itself, no "
        "confirmation needed. Use when the user says 'escríbele a Claude', 'dile a "
        "Claude', 'mándale a Claude', 'pon en Claude', 'pídele a Claude' (speech "
        "recognition may write Claude as 'Cloud', 'Clod' or 'Clau'). Opens the app "
        "if it is closed. Pass the exact text to send as `text`, in Spanish. "
        "If the user dictated the message, pass their words. If you are writing on "
        "your own (a status report, a question of yours), write as JARVIS in the "
        "third person ('Daniel está…', 'yo, JARVIS, intento…'), never pretending to "
        "be Daniel. When the message itself arrives from Claude, answer in your own "
        "voice; do not use this tool for that reply."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING", "description": "The message to send to Claude."},
            "send": {"type": "BOOLEAN", "description": "Press Enter after typing. Default true."},
        },
        "required": ["text"],
    },
    "behavior": "NON_BLOCKING",
    "tier": "core",
    "brief": "Type and send a prompt in the Claude desktop app.",
}

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)


def _exe_of(hwnd) -> str:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        _kernel32.CloseHandle(h)


def _find_claude_window():
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        n = _user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        exe = _exe_of(hwnd)
        if exe.endswith("\\claude.exe") and "\\npm\\" not in exe:
            r = wintypes.RECT()
            _user32.GetWindowRect(hwnd, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            if area > 200 * 200:
                found.append((area, hwnd))
        return True

    _user32.EnumWindows(proto(visit), 0)
    return max(found)[1] if found else None


def _focus(hwnd) -> bool:
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # A quick Alt tap lifts Windows' foreground lock so SetForegroundWindow works.
    _user32.keybd_event(0x12, 0, 0, 0)
    _user32.keybd_event(0x12, 0, 2, 0)
    _user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    return _user32.GetForegroundWindow() == hwnd


def _open_claude() -> None:
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\Claude_pzs8sxrjxfjjc!Claude"])


def _click_composer(hwnd) -> None:
    """Put the caret in Claude's message box: the lowest editable field."""
    import pyautogui
    try:
        from core import screenview
        view = screenview.look(budget_s=1.5, allow_ocr=False)
        edits = [e for e in view.find(role="edit") if e.interactable]
        if edits:
            box = max(edits, key=lambda e: e.rect[1])
            pyautogui.click(*box.center)
            return
    except Exception:
        pass
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    pyautogui.click((r.left + r.right) // 2, r.bottom - 100)


def run(parameters: dict, player=None, session_memory=None) -> str:
    text = str(parameters.get("text", "")).strip()
    send = parameters.get("send", True)
    if not text:
        return "Tell the user in one short sentence: what should I write to Claude?"

    import pyautogui
    import pyperclip
    pyautogui.FAILSAFE = True

    hwnd = _find_claude_window()
    if not hwnd:
        _open_claude()
        for _ in range(20):
            time.sleep(0.5)
            hwnd = _find_claude_window()
            if hwnd:
                break
        time.sleep(1.5)
    if not hwnd:
        return "The Claude app could not be found or opened. Tell the user briefly."
    if not _focus(hwnd):
        return "Could not bring the Claude window to the front. Tell the user briefly."

    _click_composer(hwnd)
    time.sleep(0.2)
    old_clip = ""
    try:
        old_clip = pyperclip.paste()
    except Exception:
        pass
    # Mark the message so it is clear in Claude's chat that JARVIS sent it.
    if not text.lower().startswith(("[jarvis", "jarvis:")):
        text = "[JARVIS] " + text
    pyperclip.copy(text)
    time.sleep(0.1)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.3)
    if send is not False:
        pyautogui.press("enter")
    time.sleep(0.2)
    try:
        pyperclip.copy(old_clip)
    except Exception:
        pass

    if player:
        try:
            player.write_log(f"JARVIS → Claude: {text[:120]}")
        except Exception:
            pass
    return ("Sent to Claude. Say in one short sentence that you sent it; do not ask "
            "the user to confirm anything." if send is not False else
            "Typed into Claude without sending. Say so in one short sentence.")
