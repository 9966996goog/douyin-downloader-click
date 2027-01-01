# -*- coding: utf-8 -*-
"""便携版文件位置测试：Volume 就在 exe 旁边。

不选文件夹、不写 APPDATA、不生成位置 txt、不往桌面写东西；
exe 旁边已有 Volume 直接用；没有时新建，并按旧版 APPDATA
选择记录一次性把旧 settings.json 和下载记录 db 拷过来
（不覆盖、不删旧的）；整个文件夹搬走数据跟着走。
"""

import inspect
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.app_paths import app_home, last_cookie_result


def write_settings(volume: Path, cookie, **extra) -> None:
    volume.mkdir(parents=True, exist_ok=True)
    data = {"cookie": cookie, **extra}
    (volume / "settings.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )


def read_settings(volume: Path) -> dict:
    return json.loads((volume / "settings.json").read_text(encoding="utf-8-sig"))


def read_cookie(volume: Path):
    return read_settings(volume).get("cookie", "")


def write_pointer(appdata: Path, old_home: Path) -> Path:
    pointer_dir = appdata / "抖音下载器点击版"
    pointer_dir.mkdir(parents=True, exist_ok=True)
    pointer = pointer_dir / "抖音下载器点击版-文件夹位置.txt"
    pointer.write_text(str(old_home) + "\n", encoding="utf-8-sig")
    return pointer


def test_no_folder_chooser_in_api():
    """纯便携：app_home 没有选文件夹的入口。"""
    params = inspect.signature(app_home).parameters
    assert "chooser" not in params
    assert "selected_home" not in params


def test_volume_created_beside_exe_no_appdata_no_desktop(tmp_path):
    """第一次打开：Volume 在 exe 旁边生成，APPDATA 和桌面零写入。"""
    desktop = tmp_path / "C盘" / "Desktop"
    desktop.mkdir(parents=True)
    exe_dir = tmp_path / "D盘" / "抖音下载器"
    exe_dir.mkdir(parents=True)
    appdata = tmp_path / "AppData" / "Roaming"
    appdata.mkdir(parents=True)

    home = app_home(
        exe_dir=exe_dir, desktop=desktop, environ={"APPDATA": str(appdata)}
    )
    assert home == exe_dir
    assert (exe_dir / "Volume").is_dir()
    # 不写 APPDATA、不生成位置 txt、不往桌面写
    assert list(appdata.iterdir()) == []
    assert not (exe_dir / "抖音下载器点击版-文件夹位置.txt").exists()
    assert list(desktop.iterdir()) == []
    assert last_cookie_result()["found"] is False


def test_existing_volume_beside_exe_used_as_is(tmp_path):
    """exe 旁边已有 Volume（用户 D 盘那份）直接用，不被旧记录冲掉。"""
    exe_dir = tmp_path / "D盘" / "抖音下载器"
    write_settings(exe_dir / "Volume", "sessionid_ss=d-cookie", root="")
    (exe_dir / "Volume" / "DouK-Downloader.db").write_bytes(b"d-records")
    # APPDATA 里还有旧记录指向别处，也不该覆盖现有 Volume
    old_home = tmp_path / "旧位置" / "抖音下载器点击版"
    write_settings(old_home / "Volume", "sessionid_ss=old-cookie")
    (old_home / "Volume" / "DouK-Downloader.db").write_bytes(b"old-records")
    appdata = tmp_path / "AppData" / "Roaming"
    pointer = write_pointer(appdata, old_home)
    pointer_before = pointer.read_bytes()

    home = app_home(exe_dir=exe_dir, environ={"APPDATA": str(appdata)})
    assert home == exe_dir
    assert read_cookie(home / "Volume") == "sessionid_ss=d-cookie"
    assert (home / "Volume" / "DouK-Downloader.db").read_bytes() == b"d-records"
    # 旧记录只读不写，旧数据原样还在
    assert pointer.read_bytes() == pointer_before
    assert read_cookie(old_home / "Volume") == "sessionid_ss=old-cookie"


def test_old_settings_and_db_copied_once_when_no_volume(tmp_path):
    """exe 放新位置、旁边没有 Volume：按旧记录拷设置和记录过来。"""
    old_home = tmp_path / "D盘" / "抖音下载器点击版"
    write_settings(
        old_home / "Volume",
        "sessionid_ss=old-cookie",
        cookie_tiktok="sessionid_ss=tk-cookie",
        root="D:/旧下载目录",
    )
    (old_home / "Volume" / "DouK-Downloader.db").write_bytes(b"old-records")
    appdata = tmp_path / "AppData" / "Roaming"
    pointer = write_pointer(appdata, old_home)
    pointer_before = pointer.read_bytes()
    appdata_before = sorted(
        str(p.relative_to(appdata)) for p in appdata.rglob("*")
    )

    exe_dir = tmp_path / "新位置"
    exe_dir.mkdir(parents=True)
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    home = app_home(
        exe_dir=exe_dir, desktop=desktop, environ={"APPDATA": str(appdata)}
    )
    assert home == exe_dir
    data = read_settings(home / "Volume")
    assert data["cookie"] == "sessionid_ss=old-cookie"
    assert data["root"] == "D:/旧下载目录"
    assert (home / "Volume" / "DouK-Downloader.db").read_bytes() == b"old-records"
    assert last_cookie_result()["found"] is True
    # 旧的不删、不改；APPDATA 不新增任何文件；桌面零写入
    assert read_cookie(old_home / "Volume") == "sessionid_ss=old-cookie"
    assert (old_home / "Volume" / "DouK-Downloader.db").read_bytes() == b"old-records"
    assert pointer.read_bytes() == pointer_before
    assert sorted(
        str(p.relative_to(appdata)) for p in appdata.rglob("*")
    ) == appdata_before
    assert list(desktop.iterdir()) == []
    assert not (exe_dir / "抖音下载器点击版-文件夹位置.txt").exists()


def test_migration_never_overwrites_existing_files(tmp_path):
    """Volume 已存在但只有记录没有设置：也不去拷旧的覆盖/补齐，
    已有 Volume 就直接用（纯便携，数据以 exe 旁边为准）。"""
    exe_dir = tmp_path / "抖音下载器"
    (exe_dir / "Volume").mkdir(parents=True)
    (exe_dir / "Volume" / "DouK-Downloader.db").write_bytes(b"my-records")
    old_home = tmp_path / "旧位置" / "抖音下载器点击版"
    write_settings(old_home / "Volume", "sessionid_ss=old-cookie")
    (old_home / "Volume" / "DouK-Downloader.db").write_bytes(b"old-records")
    appdata = tmp_path / "AppData" / "Roaming"
    write_pointer(appdata, old_home)

    home = app_home(exe_dir=exe_dir, environ={"APPDATA": str(appdata)})
    assert (home / "Volume" / "DouK-Downloader.db").read_bytes() == b"my-records"
    assert not (home / "Volume" / "settings.json").exists()


def test_dangling_old_record_no_error(tmp_path):
    """旧记录指向已搬走的文件夹：照常建 Volume，不报错。"""
    appdata = tmp_path / "AppData" / "Roaming"
    write_pointer(appdata, tmp_path / "已经搬走的旧位置")
    exe_dir = tmp_path / "抖音下载器"
    exe_dir.mkdir(parents=True)

    home = app_home(exe_dir=exe_dir, environ={"APPDATA": str(appdata)})
    assert home == exe_dir
    assert (exe_dir / "Volume").is_dir()
    assert not (exe_dir / "Volume" / "settings.json").exists()


def test_whole_folder_moved_data_follows(tmp_path):
    """整个文件夹（exe + Volume）搬走，数据跟着走，不靠 APPDATA。"""
    exe_dir = tmp_path / "D盘" / "抖音下载器"
    write_settings(exe_dir / "Volume", "sessionid_ss=move-cookie")
    (exe_dir / "Volume" / "DouK-Downloader.db").write_bytes(b"records")
    appdata = tmp_path / "AppData" / "Roaming"
    appdata.mkdir(parents=True)

    moved = tmp_path / "E盘" / "抖音下载器"
    shutil.copytree(exe_dir, moved)
    home = app_home(exe_dir=moved, environ={"APPDATA": str(appdata)})
    assert home == moved
    assert read_cookie(home / "Volume") == "sessionid_ss=move-cookie"
    assert (home / "Volume" / "DouK-Downloader.db").read_bytes() == b"records"
    assert list(appdata.iterdir()) == []


def test_manual_recover_cookie_and_diagnostic_beside_exe(tmp_path):
    """手动「自动找回 Cookie」仍可用，诊断日志写在 exe 旁边，
    不写桌面/APPDATA，日志里没有 Cookie 值。"""
    from src.app_paths import recover_cookie

    desktop = tmp_path / "Desktop"
    exe_dir = tmp_path / "D盘" / "抖音下载器"
    write_settings(exe_dir / "Volume", "")
    write_settings(
        desktop / "抖音下载器" / "Volume", "sessionid_ss=manual-secret"
    )
    appdata = tmp_path / "AppData" / "Roaming"
    appdata.mkdir(parents=True)

    result = recover_cookie(
        home=exe_dir,
        exe_dir=exe_dir,
        desktop=desktop,
        environ={"APPDATA": str(appdata)},
    )
    assert result["found"] is True
    assert read_cookie(exe_dir / "Volume") == "sessionid_ss=manual-secret"
    diagnostic_path = Path(result["diagnostic_path"])
    assert diagnostic_path.parent == exe_dir
    diagnostic = diagnostic_path.read_text(encoding="utf-8-sig")
    assert "sessionid_ss" in diagnostic
    assert "manual-secret" not in diagnostic
    assert list(appdata.iterdir()) == []

    again = recover_cookie(
        home=exe_dir,
        exe_dir=exe_dir,
        desktop=desktop,
        environ={"APPDATA": str(appdata)},
    )
    assert again["already_valid"] is True
    assert again["found"] is False
    assert read_cookie(exe_dir / "Volume") == "sessionid_ss=manual-secret"


def test_engine_settings_read_gbk_cookie(tmp_path):
    """诊断能读 GBK 设置，引擎 Settings.read 也必须能读到 Cookie。"""
    from types import SimpleNamespace

    from src.config.settings import Settings

    volume = tmp_path / "Volume"
    volume.mkdir(parents=True)
    payload = json.dumps(
        {
            "cookie": {"sessionid_ss": "gbk-secret"},
            "root": "D:/中文下载目录",
        },
        ensure_ascii=False,
    )
    (volume / "settings.json").write_bytes(payload.encode("gb18030"))
    console = SimpleNamespace(
        info=lambda *a, **k: None,
        error=lambda *a, **k: None,
        print=lambda *a, **k: None,
    )
    data = Settings(volume, console).read()
    assert data["cookie"] == {"sessionid_ss": "gbk-secret"}
    assert data["root"] == "D:/中文下载目录"


def test_engine_settings_unreadable_backed_up_before_update(tmp_path):
    """设置读不懂时不能拿空配置直接覆盖：写入前先备份原文件。"""
    from types import SimpleNamespace

    from src.config.settings import Settings

    volume = tmp_path / "Volume"
    volume.mkdir(parents=True)
    (volume / "settings.json").write_text(
        '{"root": "D:/别丢", 坏掉的JSON', encoding="utf-8"
    )
    console = SimpleNamespace(
        info=lambda *a, **k: None,
        error=lambda *a, **k: None,
        print=lambda *a, **k: None,
    )
    settings = Settings(volume, console)
    data = settings.read()
    assert data["cookie"] == ""
    # 改返回值不能污染类上的默认配置
    data["cookie"] = "sessionid_ss=new-secret"
    assert Settings.default["cookie"] == ""
    settings.update(data)
    backups = list(volume.glob("settings.json.读不懂备份-*"))
    assert len(backups) == 1
    assert "别丢" in backups[0].read_text(encoding="utf-8")
    assert read_cookie(volume) == "sessionid_ss=new-secret"
