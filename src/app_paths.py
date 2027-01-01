# -*- coding: utf-8 -*-
"""程序文件放哪：纯便携版，跟原作者 DouK-Downloader 一样。

家目录就是 exe 所在目录，Volume 文件夹就在 exe 旁边：
设置（含 Cookie）、下载记录、缓存、默认下载全在 Volume 里。
整个文件夹（exe + Volume）搬到哪都能用。第一次打开不选
文件夹，不写 APPDATA，不生成文件夹位置 txt，也不在桌面
（exe 不在桌面时）写任何东西。

exe 旁边已有 Volume 就直接用，数据不丢。没有 Volume 时在
exe 旁边新建；若 APPDATA 里有旧版留下的选择记录指向旧家
目录，只读地把旧 Volume 的 settings.json 和下载记录 db
一次性拷过来（不覆盖已有、不删旧的），免得重填 Cookie。
拷不到也不报错。源码直接跑（没打包）时用仓库根目录。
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
DB_NAME = "DouK-Downloader.db"

# 旧版主文件夹：手动「自动找回 Cookie」时只读抄 Cookie，
# 平时绝不写它、也不拿它来运行。
_MAIN_FOLDER_NAME = "抖音下载器"

# 原版判 Cookie 登录状态看的标记（src/module/cookie.py 的
# STATE_KEY）：没有它就算有内容也是残缺的，下载会提示未登录。
_SESSION_KEY = "sessionid_ss"
_SESSION_RE = re.compile(r"(?:^|[;\s])sessionid_ss\s*=\s*([^;\s]+)")

_cached_home: Path | None = None
_last_exe_dir: Path | None = None
_last_desktop_candidates: list[Path] = []
_last_cookie_result: dict | None = None


def _pointer_paths(
    exe_dir: Path, environ: dict | None, injected: bool
) -> list[Path]:
    """旧版选择记录的位置，只读：APPDATA 优先，兼容 exe
    旁边/上一级的旧位置文件。便携版绝不写这些位置。"""
    paths: list[Path] = []
    env = environ if environ is not None else (os.environ if not injected else {})
    appdata = env.get("APPDATA") if env else None
    if appdata:
        paths.append(Path(appdata) / APP_FOLDER_NAME / POINTER_NAME)
    elif not injected:
        userprofile = env.get("USERPROFILE") if env else None
        if userprofile:
            paths.append(
                Path(userprofile)
                / "AppData"
                / "Roaming"
                / APP_FOLDER_NAME
                / POINTER_NAME
            )
    paths.append(exe_dir / POINTER_NAME)
    paths.append(exe_dir.parent / POINTER_NAME)
    return paths


def _read_old_home(
    exe_dir: Path, environ: dict | None, injected: bool
) -> Path | None:
    """读旧版选择记录指向的旧家目录；不存在就返回 None。"""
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
        if home.is_dir():
            return home
    return None


def _prepare_home(home: Path) -> Path:
    """建好 exe 旁边的 Volume 并确认能写。"""
    volume = home / "Volume"
    volume.mkdir(parents=True, exist_ok=True)
    probe = volume / ".抖音下载器-写入测试.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    return home


def _migrate_old_volume(
    exe_dir: Path, environ: dict | None, injected: bool, home: Path
) -> dict:
    """exe 旁边没有 Volume 时，把旧家目录的设置和记录拷过来。

    只拷 settings.json 和下载记录 db，只读旧的、不删旧的、
    不覆盖已有的；拷不到也不报错。返回结果供界面日志用。
    """
    result = {
        "found": False,
        "already_valid": False,
        "message": "",
        "diagnostic_path": "",
        "home": str(home),
        "target": str(home / "Volume" / "settings.json"),
        "backup_path": "",
    }
    try:
        old_home = _read_old_home(exe_dir, environ, injected)
    except Exception:
        old_home = None
    if old_home is None:
        return result
    try:
        if old_home.resolve() == home.resolve():
            return result
    except OSError:
        return result
    old_volume = old_home / "Volume"
    volume = home / "Volume"
    for name in ("settings.json", DB_NAME):
        source = old_volume / name
        dest = volume / name
        if dest.exists() or not source.is_file():
            continue
        try:
            shutil.copy2(source, dest)
        except OSError:
            continue
    settings = _read_settings(volume / "settings.json")
    if settings and _cookie_has_session(settings.get("cookie")):
        result["found"] = True
        result["message"] = "已把旧文件夹的设置和下载记录拷过来，不用重新填 Cookie。"
    return result


def app_home(
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
) -> Path:
    """程序生成文件的家目录：exe 所在目录（纯便携）。

    Volume 就在 exe 旁边；没有就新建，并按旧版 APPDATA 选择
    记录一次性拷旧设置/记录过来。不弹选文件夹框，不写
    APPDATA，不生成位置 txt。exe_dir / desktop / user_home /
    environ 可注入（测试用；桌面位置只供手动找回 Cookie）。
    源码直接跑时返回仓库根目录。
    """
    global _cached_home, _last_exe_dir, _last_desktop_candidates
    global _last_cookie_result
    injected = (
        exe_dir is not None
        or desktop is not None
        or user_home is not None
        or environ is not None
    )
    if not injected:
        if not getattr(sys, "frozen", False):
            return Path(__file__).resolve().parent.parent
        if _cached_home is not None:
            return _cached_home
    if exe_dir is None:
        exe_dir = Path(sys.executable).resolve().parent
    home = Path(exe_dir)
    had_volume = (home / "Volume").is_dir()
    home = _prepare_home(home)
    if had_volume:
        result = {
            "found": False,
            "already_valid": False,
            "message": "",
            "diagnostic_path": "",
            "home": str(home),
            "target": str(home / "Volume" / "settings.json"),
            "backup_path": "",
        }
    else:
        # 迁移失败也不能让程序打不开，里面每一步都自己兜底。
        result = _migrate_old_volume(home, environ, injected, home)
    _last_exe_dir = home
    _last_desktop_candidates = _desktop_candidates(
        desktop, user_home, environ, injected
    )
    _last_cookie_result = result
    if not injected:
        _cached_home = home
    return home


def last_cookie_result() -> dict | None:
    """最近一次启动迁移旧设置的结果（界面日志用）。"""
    return _last_cookie_result


def recover_cookie(
    home: Path | None = None,
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
) -> dict:
    """手动「自动找回 Cookie」：重新搜索旧位置并补，返回结果。

    结果含 found（这次补上了）/ already_valid（本来就好）/
    message（大白话）/ diagnostic_path（诊断日志在哪，exe
    旁边）。只补 Cookie，来源只读；已有带 sessionid_ss 的
    绝不覆盖。不写 APPDATA、不写桌面。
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
        exe_dir = _last_exe_dir or home
    if desktop is not None or user_home is not None or environ is not None:
        desktop_candidates = _desktop_candidates(
            desktop, user_home, environ, injected
        )
    elif _last_desktop_candidates:
        desktop_candidates = _last_desktop_candidates
    else:
        desktop_candidates = _desktop_candidates(None, None, None, False)
    try:
        (home / "Volume").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        old_homes = _old_homes(
            Path(exe_dir), desktop_candidates, home, environ, injected
        )
    except Exception:
        old_homes = []
    result = _fill_missing_cookies(
        Path(exe_dir), desktop_candidates, old_homes, home
    )
    _last_cookie_result = result
    return result


def _desktop_candidates(
    primary: Path | None,
    user_home: Path | None,
    environ: dict | None,
    injected: bool,
) -> list[Path]:
    """所有可能的桌面位置，按可信顺序排，去重。

    只供手动找回 Cookie 时只读搜索。顺序：注入/Windows 已知
    文件夹桌面 → 用户目录 Desktop/桌面 → OneDrive 环境变量
    下的 Desktop/桌面 → 用户目录 OneDrive*/Desktop。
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
    exe_dir: Path,
    desktop_candidates: list[Path],
    home: Path,
    environ: dict | None = None,
    injected: bool = False,
) -> list[Path]:
    """旧设置可能待的地方（手动找回 Cookie 只读搜索用）：
    旧版 APPDATA 记录指向的家目录、桌面上的旧点击版文件夹。
    每一项是“装着 Volume 的那一层”，和目标相同的跳过。"""
    homes: list[Path] = []
    raw: list[Path | None] = [_read_old_home(exe_dir, environ, injected)]
    raw.extend(d / APP_FOLDER_NAME for d in desktop_candidates)
    home_resolved = home.resolve()
    for candidate in raw:
        if candidate is None:
            continue
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved != home_resolved and resolved not in homes:
            homes.append(resolved)
    return homes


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

    先旧家目录，再各个桌面候选下的旧点击版/主文件夹
    （含 settings.json 直接放在文件夹根、桌面散落 Volume）。
    目标自己的 settings.json 不算来源。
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
    """手动找回：Cookie 没填好时，找现成 Cookie 补进自己的设置。

    判“没填好”看 sessionid_ss：空的、或有内容但没有登录
    标记的，都继续找；已有带标记的绝不覆盖。来源也只认带
    标记的，残缺的抄过来没用。cookie_tiktok 同理。只写这两
    项，其余设置原样保留；下载记录一条不抄。来源只读不写；
    找不到不报错。诊断日志写在 exe 旁边（不记 Cookie 值）。
    """
    target = home / "Volume" / "settings.json"
    diagnostic_path = home / DIAGNOSTIC_NAME
    lines = [
        "抖音下载器便携版 Cookie 诊断",
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"便携版文件夹（exe 所在目录）：{home}",
        f"设置文件：{target}",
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
            lines.append(f"设置文件：读不懂（{read_status}）")
        else:
            lines.append(
                "当前 Cookie："
                + _cookie_state_label(current.get("cookie"))
                + "；cookie_tiktok："
                + _cookie_state_label(current.get("cookie_tiktok"))
            )
    else:
        current = {}
        lines.append("设置文件：还不存在")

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
        lines.append("结果：Cookie 本来就有 sessionid_ss，没有覆盖。")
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
    if not path.is_file():
        return None
    return _read_settings_with_status(path)[0]
