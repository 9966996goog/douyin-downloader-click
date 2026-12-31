# -*- coding: utf-8 -*-
"""程序文件放哪：第一次启动由用户自己选择文件夹。

Volume（设置含 Cookie、下载记录、缓存、默认下载）放在用户
选的「抖音下载器点击版」文件夹里，可以是原先已有的那个，
也可以选它的上一级。程序不再自己在桌面生成文件夹；选择记录
只写 APPDATA，不在 exe 旁边生成「抖音下载器点击版-文件夹
位置.txt」（exe 放桌面桌面也干净），下次启动直接认，exe 换
位置也认，文件夹被移动后重新选。读取兼容 exe 旁边/上一级
的旧位置文件（只读不写）。
跟主聊天版的「抖音下载器」完全分开，不能选主聊天版文件夹。

只要点击版自己的 Cookie 还没填好（空的、或者有内容但没有
sessionid_ss 登录标记），每次启动都去主聊天版文件夹和点击版
旧位置找现成 Cookie 补一份过来，免得用户重填；只补 Cookie，
不抄下载记录、不抄下载目录设置。点击版已有带 sessionid_ss
的 Cookie 时绝不覆盖。找的过程写一份诊断日志到点击版文件夹
（只记路径和 Cookie 空/有/带不带登录标记，绝不记 Cookie
值本身），再出问题用户能把诊断文件发回来定位。点击版之前
在 exe 旁边生成过的旧 Volume 会搬/合并进来。源码直接跑
（没打包）时用仓库根目录。
"""

import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

APP_FOLDER_NAME = "抖音下载器点击版"
DIAGNOSTIC_NAME = "Cookie诊断日志.txt"
POINTER_NAME = "抖音下载器点击版-文件夹位置.txt"

# 主聊天版的文件夹：点击版 Cookie 没填好时，从里面只读
# 抄一份 Cookie 过来；平时绝不写它、也不拿它来运行。
_MAIN_FOLDER_NAME = "抖音下载器"

# 旧位置的文件夹，搬进用户选的文件夹，旧配置不丢。
_LEGACY_FOLDERS = ("Volume", "static", "locale")

# 散在外面的文件夹先认一认是不是本程序的，别把用户别的东西搬走。
_LEGACY_MARKERS = {
    "Volume": ("settings.json", "DouK-Downloader.db"),
    "static": ("images/DouK-Downloader.ico", "js/X-Bogus.js"),
    "locale": ("zh_CN/LC_MESSAGES",),
}

# 原版判 Cookie 登录状态看的标记（src/module/cookie.py 的
# STATE_KEY）：没有它就算有内容也是残缺的，下载会提示未登录。
_SESSION_KEY = "sessionid_ss"
_SESSION_RE = re.compile(r"(?:^|[;\s])sessionid_ss\s*=\s*([^;\s]+)")

_cached_home: Path | None = None
_last_exe_dir: Path | None = None
_last_desktop_candidates: list[Path] = []
_last_cookie_result: dict | None = None


class AppHomeSelectionCancelled(RuntimeError):
    """第一次启动时用户取消选择文件夹：不自动生成任何文件夹。"""


def _pointer_paths(
    exe_dir: Path, environ: dict | None, injected: bool
) -> list[Path]:
    """读选择记录的位置：APPDATA 优先，兼容 exe 旁边/上一级旧文件。

    旧位置文件只读不写——新版绝不在 exe 旁边生成位置 txt。
    exe 换位置后靠 APPDATA 记录仍认所选文件夹。
    """
    paths: list[Path] = []
    env = environ if environ is not None else (os.environ if not injected else {})
    appdata = env.get("APPDATA") if env else None
    if appdata:
        paths.append(Path(appdata) / APP_FOLDER_NAME / POINTER_NAME)
    paths.append(exe_dir / POINTER_NAME)
    paths.append(exe_dir.parent / POINTER_NAME)
    return paths


def _pointer_write_paths(
    exe_dir: Path, environ: dict | None, injected: bool
) -> list[Path]:
    """写选择的位置：只写 APPDATA，exe 旁边不生成任何 txt。"""
    env = environ if environ is not None else (os.environ if not injected else {})
    appdata = env.get("APPDATA") if env else None
    if appdata:
        return [Path(appdata) / APP_FOLDER_NAME / POINTER_NAME]
    userprofile = env.get("USERPROFILE") if env else None
    if userprofile:
        return [
            Path(userprofile)
            / "AppData"
            / "Roaming"
            / APP_FOLDER_NAME
            / POINTER_NAME
        ]
    return []


def _read_saved_home(
    exe_dir: Path, environ: dict | None, injected: bool
) -> Path | None:
    """读上次选择的文件夹；不存在/已被移动就返回 None 重新选。"""
    for pointer in _pointer_paths(exe_dir, environ, injected):
        try:
            raw = pointer.read_text(encoding="utf-8-sig").strip().strip('"')
        except OSError:
            continue
        if not raw:
            continue
        home = Path(raw).expanduser()
        if not home.is_absolute():
            home = exe_dir / home
        try:
            home = home.resolve()
        except OSError:
            continue
        if home.is_dir() and home.name != _MAIN_FOLDER_NAME:
            return home
    return None


def _save_home_pointer(
    exe_dir: Path, home: Path, environ: dict | None, injected: bool
) -> Path | None:
    """把选择只写到 APPDATA 记录，下次直接认，exe 旁边不生成 txt。"""
    written = None
    for pointer in _pointer_write_paths(exe_dir, environ, injected):
        try:
            pointer.parent.mkdir(parents=True, exist_ok=True)
            pointer.write_text(str(home) + "\n", encoding="utf-8-sig")
            written = written or pointer
        except OSError:
            continue
    return written


def normalize_selected_home(selected: Path | str) -> Path:
    """把用户在选择框里选的文件夹，认成点击版的家目录。

    - 选原先那个「抖音下载器点击版」文件夹：直接用它；
    - 选它的上一级（里面已有这个文件夹）：用里面的那个；
    - 选里面已有 Volume 的文件夹：直接用它，不另建；
    - 选到 Volume 本身：用它的上一级；
    - 选其他位置：在所选位置里面用/建「抖音下载器点击版」。
    主聊天版「抖音下载器」文件夹不能选，免得两套文件串在一起。
    """
    path = Path(selected).expanduser()
    try:
        path = path.resolve()
    except OSError:
        pass
    if path.name == _MAIN_FOLDER_NAME:
        raise ValueError(
            "这是主聊天版的「抖音下载器」文件夹，不能选它。"
            "请选择原先的「抖音下载器点击版」文件夹，或它的上一级。"
        )
    if path.name == "Volume":
        path = path.parent
        if path.name == _MAIN_FOLDER_NAME:
            raise ValueError(
                "这是主聊天版的「抖音下载器」文件夹，不能选它。"
                "请选择原先的「抖音下载器点击版」文件夹，或它的上一级。"
            )
        return path
    if path.name == APP_FOLDER_NAME:
        return path
    nested = path / APP_FOLDER_NAME
    if nested.is_dir():
        return nested
    if (path / "Volume").is_dir():
        return path
    return nested


def _prepare_home(home: Path) -> Path:
    """建好所选文件夹并确认能写；不能写就报错让用户重选。"""
    home.mkdir(parents=True, exist_ok=True)
    probe = home / ".抖音下载器-写入测试.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    return home


def _default_chooser(initial_dir: Path) -> Path | None:
    """第一次启动的选择框：先说清选什么，再让用户选文件夹。"""
    import tkinter as tk
    from tkinter import filedialog, messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        messagebox.showinfo(
            "第一次启动：选择文件夹",
            "请选择原先那个「抖音下载器点击版」文件夹，"
            "选它的上一级也可以。\n\n"
            "程序不会再自己在桌面生成文件夹；"
            "选好后会记住，下次直接用这个文件夹。",
            parent=root,
        )
        chosen = filedialog.askdirectory(
            parent=root,
            title="选择「抖音下载器点击版」文件夹，或它的上一级",
            initialdir=str(initial_dir),
            mustexist=True,
        )
    finally:
        root.destroy()
    return Path(chosen) if chosen else None


def _show_selection_warning(message: str) -> None:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        messagebox.showwarning("这个文件夹不能用", message, parent=root)
    finally:
        root.destroy()


def app_home(
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
    chooser=None,
    selected_home: Path | str | None = None,
) -> Path:
    """程序生成文件的家目录：用户第一次启动时自己选的文件夹。

    选择只记在 APPDATA 里，exe 旁边不生成位置 txt；下次启动
    直接用，exe 换位置也认；记的文件夹被移动/删除了，就重新
    让用户选。读取兼容 exe 旁边/上一级的旧位置文件。
    取消选择时抛 AppHomeSelectionCancelled，绝不在桌面自动生成。
    exe_dir / desktop / user_home / environ / chooser /
    selected_home 可注入（测试用）。源码直接跑时返回仓库根目录。
    桌面位置只用来找旧 Cookie，不再决定家目录放哪。
    """
    global _cached_home, _last_exe_dir, _last_desktop_candidates
    global _last_cookie_result
    injected = (
        exe_dir is not None
        or desktop is not None
        or user_home is not None
        or environ is not None
        or chooser is not None
        or selected_home is not None
    )
    if not injected:
        if not getattr(sys, "frozen", False):
            return Path(__file__).resolve().parent.parent
        if _cached_home is not None:
            return _cached_home
    if exe_dir is None:
        exe_dir = Path(sys.executable).resolve().parent
    exe_dir = Path(exe_dir)
    desktop_candidates = _desktop_candidates(
        desktop, user_home, environ, injected
    )

    home: Path | None = None
    remember = False
    if selected_home is not None:
        home = Path(selected_home).expanduser()
        if home.name == _MAIN_FOLDER_NAME:
            raise ValueError("不能把主聊天版「抖音下载器」文件夹选作点击版文件夹。")
        if home.name == "Volume":
            home = home.parent
        home = _prepare_home(home)
        remember = True
    else:
        home = _read_saved_home(exe_dir, environ, injected)
        if home is not None:
            try:
                home = _prepare_home(home)
                # 刷新 APPDATA 记录（旧位置文件只读不写）
                remember = True
            except OSError:
                home = None
        if home is None:
            interactive = chooser is None and not injected
            while True:
                if chooser is not None:
                    chosen = chooser(exe_dir)
                elif interactive:
                    chosen = _default_chooser(exe_dir)
                else:
                    chosen = None
                if not chosen:
                    raise AppHomeSelectionCancelled(
                        "没有选择文件夹，程序没有在桌面自动生成文件夹。"
                    )
                try:
                    home = _prepare_home(normalize_selected_home(chosen))
                    break
                except (ValueError, OSError) as error:
                    if not interactive:
                        raise
                    _show_selection_warning(
                        f"{error}\n\n请重新选择一个能写入的文件夹。"
                    )
            remember = True

    if remember:
        _save_home_pointer(exe_dir, home, environ, injected)
    # 迁移/补 Cookie 失败也不能让程序打不开，里面每一步都自己兜底。
    result = _migrate_old_settings(exe_dir, desktop_candidates, home)
    _last_exe_dir = exe_dir
    _last_desktop_candidates = desktop_candidates
    _last_cookie_result = result
    if not injected:
        _cached_home = home
    return home


def last_cookie_result() -> dict | None:
    """最近一次启动自动补 Cookie 的结果（界面日志用）。"""
    return _last_cookie_result


def recover_cookie(
    home: Path | None = None,
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
) -> dict:
    """手动「自动找回 Cookie」：立刻重新搜索并补，返回结果。

    结果含 found（这次补上了）/ already_valid（本来就好）/
    message（大白话）/ diagnostic_path（诊断日志在哪）。
    只补 Cookie，来源只读；已有带 sessionid_ss 的绝不覆盖。
    """
    global _last_cookie_result
    injected = (
        home is not None
        or exe_dir is not None
        or desktop is not None
        or user_home is not None
        or environ is not None
    )
    if home is None:
        home = _cached_home or app_home()
    if exe_dir is None:
        exe_dir = _last_exe_dir or Path(sys.executable).resolve().parent
    if desktop is not None or user_home is not None or environ is not None:
        desktop_candidates = _desktop_candidates(
            desktop, user_home, environ, injected
        )
    elif _last_desktop_candidates:
        desktop_candidates = _last_desktop_candidates
    else:
        desktop_candidates = _desktop_candidates(None, None, None, False)
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        old_homes = _old_homes(exe_dir, desktop_candidates, home)
    except Exception:
        old_homes = []
    result = _fill_missing_cookies(exe_dir, desktop_candidates, old_homes, home)
    _last_cookie_result = result
    return result


def _desktop_candidates(
    primary: Path | None,
    user_home: Path | None,
    environ: dict | None,
    injected: bool,
) -> list[Path]:
    """所有可能的桌面位置，按可信顺序排，去重。

    顺序：注入/Windows 已知文件夹桌面 → 用户目录 Desktop/桌面
    → OneDrive 环境变量下的 Desktop/桌面 → 用户目录
    OneDrive*/Desktop。测试注入了 desktop 时不去碰真实用户
    目录，除非同时注入了 user_home/environ。
    """
    candidates: list[Path] = []

    def add(path) -> None:
        if path is None:
            return
        try:
            candidate = Path(path)
        except (TypeError, ValueError):
            return
        if candidate not in candidates:
            candidates.append(candidate)

    if primary is not None:
        add(primary)
    elif not injected:
        add(_known_folder_desktop())

    if user_home is not None or environ is not None or not injected:
        home = None
        if user_home is not None:
            home = Path(user_home)
        elif not injected:
            try:
                home = Path.home()
            except (OSError, RuntimeError):
                home = None
        env = environ if environ is not None else (os.environ if not injected else {})
        if home is not None:
            add(home / "Desktop")
            add(home / "桌面")
        for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            value = env.get(key) if env else None
            if value:
                add(Path(value) / "Desktop")
                add(Path(value) / "桌面")
        if home is not None:
            add(home / "OneDrive" / "Desktop")
            add(home / "OneDrive" / "桌面")
            try:
                for onedrive in sorted(home.glob("OneDrive*")):
                    if onedrive.is_dir():
                        add(onedrive / "Desktop")
                        add(onedrive / "桌面")
            except OSError:
                pass
    return candidates


def _known_folder_desktop() -> Path | None:
    """用 Windows 已知文件夹 API 拿桌面，桌面被 OneDrive 重定向也准。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from uuid import UUID

        # FOLDERID_Desktop，微软文档里的固定编号。
        folder_id = ctypes.create_string_buffer(
            UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}").bytes_le, 16
        )
        path_ptr = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            folder_id, 0, None, ctypes.byref(path_ptr)
        )
        if result != 0 or not path_ptr.value:
            return None
        try:
            return Path(path_ptr.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
    except Exception:
        return None


def _old_homes(
    exe_dir: Path, desktop_candidates: list[Path], home: Path
) -> list[Path]:
    """点击版自己的旧设置可能待的地方：exe 旁边的
    「抖音下载器点击版」文件夹、exe 旁边散落的 Volume
    （点击版旧版就是这样）、exe 上一级、各个桌面上散落的。
    每一项是“装着 Volume 的那一层”，和目标相同的跳过。

    主聊天版的「抖音下载器」文件夹永远不在这里：哪怕 exe
    就放在它里面，也不能把它的 Volume 搬走或合并进来，
    它只作补 Cookie 的只读来源（见 _fill_missing_cookies）。
    """
    homes: list[Path] = []
    named = exe_dir if exe_dir.name == APP_FOLDER_NAME else exe_dir / APP_FOLDER_NAME
    home_resolved = home.resolve()
    raw = [named, exe_dir, exe_dir.parent, *desktop_candidates]
    for candidate in raw:
        if candidate is None:
            continue
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.name == _MAIN_FOLDER_NAME:
            continue
        if resolved != home_resolved and resolved not in homes:
            homes.append(resolved)
    return homes


def _migrate_old_settings(
    exe_dir: Path, desktop_candidates: list[Path], home: Path
) -> dict:
    """把点击版旧位置的设置搬/合并进自己的文件夹，不覆盖已有。

    settings.json 的真实位置是 <家目录>/Volume/settings.json。
    搬完之后，只要点击版自己的 Cookie 还没填好（空的或没有
    sessionid_ss），就去主聊天版文件夹和点击版旧位置找现成
    Cookie 补上（每次启动都找）。已有带 sessionid_ss 的
    绝不覆盖。返回补 Cookie 的结果（界面和诊断用）。
    """
    try:
        old_homes = _old_homes(exe_dir, desktop_candidates, home)
    except Exception:
        old_homes = []
    for old_home in old_homes:
        # exe 旁边的「抖音下载器点击版」是本程序自己建的，整套可搬；
        # 散落的文件夹要先认标记才搬。
        trusted = old_home.name == APP_FOLDER_NAME
        for name in _LEGACY_FOLDERS:
            old = old_home / name
            if not old.is_dir():
                continue
            if not trusted and not any(
                (old / marker).exists() for marker in _LEGACY_MARKERS[name]
            ):
                continue
            _merge_move(old, home / name)
    return _fill_missing_cookies(exe_dir, desktop_candidates, old_homes, home)


def _cookie_empty(value) -> bool:
    """Cookie 算不算空：原版存法有字符串和字典两种。

    空字符串、空字典、字典里值全是空的，都算没填。
    """
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, dict):
        return not any(
            str(item).strip() for item in value.values() if item is not None
        )
    return not value


def _cookie_has_session(value) -> bool:
    """Cookie 里有没有 sessionid_ss 登录标记且值非空。

    原版判登录状态就看这个标记；有内容但没有它，下载仍会
    提示未登录，算没填好，要继续去找现成的补。
    """
    if isinstance(value, dict):
        item = value.get(_SESSION_KEY)
        return bool(item is not None and str(item).strip())
    if isinstance(value, str):
        match = _SESSION_RE.search(value)
        return bool(match and match.group(1).strip())
    return False


def _cookie_state_label(value) -> str:
    """诊断日志用的状态说法：只说空/有/带不带标记，不记值。"""
    if _cookie_empty(value):
        return "空"
    if _cookie_has_session(value):
        return "有，带 sessionid_ss"
    return "有内容，但没有 sessionid_ss"


def _cookie_sources(
    exe_dir: Path,
    desktop_candidates: list[Path],
    old_homes: list[Path],
    home: Path,
) -> list[Path]:
    """找现成 Cookie 的地方，按优先顺序排，只读不写。

    先点击版自己的旧位置，再各个桌面候选下的主聊天版
    「抖音下载器」文件夹（含 settings.json 直接放在文件夹
    根、桌面散落 Volume/设置）、exe 所在目录和上一级里的
    主聊天版文件夹。目标自己的 settings.json 不算来源。
    """
    candidates: list[Path] = []
    for old_home in old_homes:
        candidates.append(old_home / "Volume" / "settings.json")
        candidates.append(old_home / "settings.json")
    for desktop in desktop_candidates:
        candidates.append(desktop / APP_FOLDER_NAME / "Volume" / "settings.json")
        candidates.append(desktop / _MAIN_FOLDER_NAME / "Volume" / "settings.json")
        candidates.append(desktop / _MAIN_FOLDER_NAME / "settings.json")
        candidates.append(desktop / "Volume" / "settings.json")
        candidates.append(desktop / "settings.json")
    for base in (exe_dir, exe_dir.parent):
        candidates.append(base / _MAIN_FOLDER_NAME / "Volume" / "settings.json")
        candidates.append(base / _MAIN_FOLDER_NAME / "settings.json")
        candidates.append(base / "Volume" / "settings.json")
        candidates.append(base / "settings.json")

    target = (home / "Volume" / "settings.json").resolve()
    sources: list[Path] = []
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved != target and resolved not in sources:
            sources.append(resolved)
    return sources


def _fill_missing_cookies(
    exe_dir: Path,
    desktop_candidates: list[Path],
    old_homes: list[Path],
    home: Path,
) -> dict:
    """点击版 Cookie 没填好时，找现成 Cookie 补进自己的设置。

    判“没填好”看 sessionid_ss：空的、或有内容但没有登录
    标记的，都继续找；已有带标记的绝不覆盖。来源也只认带
    标记的，残缺的抄过来没用。cookie_tiktok 同理。只写这两
    项，其余设置原样保留；下载记录一条不抄。来源只读不写；
    找不到不报错。过程写诊断日志（不记 Cookie 值）。
    """
    target = home / "Volume" / "settings.json"
    diagnostic_path = home / DIAGNOSTIC_NAME
    lines = [
        "抖音下载器点击版 Cookie 诊断",
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"点击版文件夹：{home}",
        f"点击版设置文件：{target}",
        f"exe 所在目录：{exe_dir}",
        "桌面候选位置："
        + ("；".join(str(d) for d in desktop_candidates) or "（没找到）"),
    ]

    target_unreadable = False
    if target.is_file():
        current, read_status = _read_settings_with_status(target)
        if current is None:
            target_unreadable = True
            current = {}
            lines.append(f"点击版设置文件：读不懂（{read_status}）")
        else:
            lines.append(
                "点击版当前 Cookie："
                + _cookie_state_label(current.get("cookie"))
                + "；cookie_tiktok："
                + _cookie_state_label(current.get("cookie_tiktok"))
            )
    else:
        current = {}
        lines.append("点击版设置文件：还不存在")

    already_valid = _cookie_has_session(current.get("cookie"))
    missing = []
    if not already_valid:
        missing.append("cookie")
        if not _cookie_has_session(current.get("cookie_tiktok")):
            missing.append("cookie_tiktok")
    missing_count = len(missing)
    found_keys: list[str] = []

    lines.append("检查过的来源（只读，只记状态不记 Cookie 值）：")
    for source_path in _cookie_sources(
        exe_dir, desktop_candidates, old_homes, home
    ):
        if not source_path.is_file():
            lines.append(f"- {source_path}｜文件不在")
            continue
        source, read_status = _read_settings_with_status(source_path)
        if source is None:
            lines.append(f"- {source_path}｜文件在，但读不懂（{read_status}）")
            continue
        lines.append(
            f"- {source_path}｜文件在，Cookie："
            + _cookie_state_label(source.get("cookie"))
            + "；cookie_tiktok："
            + _cookie_state_label(source.get("cookie_tiktok"))
        )
        for key in list(missing):
            if _cookie_has_session(source.get(key)):
                current[key] = source[key]
                missing.remove(key)
                found_keys.append(key)

    found = "cookie" in found_keys
    backup_path = None
    if found_keys:
        if target_unreadable:
            # 目标设置读不懂：先把原文件完整备份留着（其他设置
            # 不丢，能找回来），再写一份只有补上 Cookie 的新
            # 设置，其余由原版引擎按默认值补齐。
            backup_path = _backup_unreadable_settings(target)
            if backup_path is not None:
                lines.append(f"原设置读不懂，已备份到：{backup_path}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            encoding = "utf-8-sig" if sys.platform == "win32" else "utf-8"
            with target.open("w", encoding=encoding) as f:
                json.dump(current, f, indent=4, ensure_ascii=False)
        except OSError as error:
            found = False
            found_keys = []
            lines.append(f"补上的 Cookie 写不进去：{error}")

    if already_valid:
        message = "Cookie 已经保存好了，不用重新填。"
        lines.append("结果：点击版 Cookie 本来就有 sessionid_ss，没有覆盖。")
    elif found:
        message = "找到现成 Cookie 并补上了，不用重新填。"
        lines.append("结果：已补上 Cookie（" + "、".join(found_keys) + "）。")
    elif missing_count:
        message = "没找到现成 Cookie。旧版文件夹还在的话，把诊断日志发回来定位。"
        lines.append("结果：没找到带 sessionid_ss 的现成 Cookie，没有改动设置。")
    else:
        message = "Cookie 已经保存好了，不用重新填。"
        lines.append("结果：无需补 Cookie。")
    lines.append(f"诊断日志：{diagnostic_path}")
    _write_diagnostic(diagnostic_path, lines)

    return {
        "found": found,
        "already_valid": already_valid,
        "message": message,
        "diagnostic_path": str(diagnostic_path),
        "home": str(home),
        "target": str(target),
        "backup_path": str(backup_path) if backup_path else "",
    }


def _backup_unreadable_settings(target: Path) -> Path | None:
    """把读不懂的设置文件原样备份一份，绝不直接丢掉。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = target.with_name(f"settings.json.读不懂备份-{stamp}")
    counter = 1
    while backup.exists():
        counter += 1
        backup = target.with_name(f"settings.json.读不懂备份-{stamp}-{counter}")
    try:
        shutil.copy2(target, backup)
        return backup
    except OSError:
        return None


def _write_diagnostic(path: Path, lines: list[str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # utf-8-sig：Windows 记事本打开中文不乱码
        path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    except OSError:
        pass


def _read_settings_with_status(path: Path) -> tuple[dict | None, str]:
    """读 settings.json，编码兜底：utf-8-sig → gb18030 → utf-16。

    用户手改过、或旧工具写出的设置可能是 GBK 编码，只试
    utf-8 会读不懂、误判没 Cookie。返回 (数据, 状态说法)。
    """
    try:
        raw = path.read_bytes()
    except OSError as error:
        return None, f"读不了文件：{error}"
    text = None
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            text = raw.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        return None, "编码认不出来"
    try:
        data = json.loads(text)
    except ValueError:
        return None, "不是完整的 JSON"
    if not isinstance(data, dict):
        return None, "内容不是设置表"
    return data, "能读懂"


def _read_settings(path: Path) -> dict | None:
    return _read_settings_with_status(path)[0]


def _merge_move(old: Path, new: Path) -> None:
    """把 old 里的东西搬进 new，已有的不覆盖，搬空删掉 old。"""
    try:
        if old.resolve() == new.resolve():
            return
        new.mkdir(parents=True, exist_ok=True)
        for child in list(old.iterdir()):
            dest = new / child.name
            try:
                if child.is_dir() and dest.is_dir():
                    _merge_move(child, dest)
                elif not dest.exists():
                    shutil.move(str(child), str(dest))
            except OSError:
                continue
        old.rmdir()  # 没搬空（有重名留下的）就留着，不报错
    except OSError:
        pass
