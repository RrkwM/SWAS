"""Browser integration on a disposable self_mod with real backend and worker."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import yaml
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def sandbox(root):
    root.mkdir()
    for name in ("gui.py", "deploy.localhost.yaml", "requirements.lock"):
        shutil.copy2(ROOT / name, root)
    shutil.copytree(ROOT / "module", root / "module", ignore=shutil.ignore_patterns("__pycache__"))
    # patch_startup clears PYTHONPATH. Instrument the disposable spawn entry so
    # backend and worker processes also attach the audit hook before imports.
    shutil.copytree(ROOT / "sw_core", root / "sw_core", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "tests/audit_startup.py", root / "audit_startup.py")
    gui = root / "gui.py"
    gui.write_text("import audit_startup\n" + gui.read_text(encoding="utf8"), encoding="utf8")
    return root


@contextmanager
def serve(root, cwd):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log = root / f"console-{port}.log"
    with log.open("wb") as output:
        process = subprocess.Popen(
            [sys.executable, str(root / "gui.py"), "--port", str(port)],
            cwd=cwd,
            env=dict(os.environ, PYTHONUTF8="1"),
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            client = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 25
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with client.open(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                raise AssertionError(log.read_text(encoding="utf8")[-3000:])
            yield url
        finally:
            if process.poll() is None:
                process.communicate(b"command:stop\n", timeout=25)
            assert process.returncode == 0, log.read_text(encoding="utf8")[-2500:]
    text = log.read_text(encoding="utf8")
    assert "[PROJECT_ROOT] " + root.as_posix() in text.replace("\\", "/")
    assert f"127.0.0.1:{port}" in text
    assert "Supervisor loop ended" in text
    assert 'Terminating worker process: "SWAS"' not in text
    if "Starting worker: SWAS" in text:
        assert "Worker stopped: SWAS, exitcode=0" in text


def login(browser, root, url, *, enter=False):
    page = browser.new_page(locale="zh-CN")
    page.set_default_timeout(12000)
    page.goto(url)
    cfg = yaml.safe_load((root / "config/deploy.yaml").read_text(encoding="utf8"))
    assert all(cfg["Adb"][k] is False for k in ("ReplaceAdb", "AutoConnect", "InstallUiautomator2"))
    assert cfg["Update"]["AutoUpdate"] is False
    field = page.get_by_role("textbox", name="密码")
    field.fill(cfg["Backend"]["Password"])
    submissions = []

    def track(request):
        if request.url == f"{url}/api/auth/login":
            submissions.append(request.method)

    page.on("request", track)
    if enter:
        field.press("Enter")
    else:
        page.get_by_role("button", name="登录", exact=True).click()
    expect(page.get_by_role("button", name="Open configuration: SWAS")).to_be_visible()
    page.remove_listener("request", track)
    assert submissions == ["POST"]
    page.get_by_role("button", name="通用设置", exact=True).click()
    expect(page.get_by_text("日志字段优先级", exact=True)).to_be_visible()
    return page


def test_login_click_rejects_wrong_password_then_retries(tmp_path):
    root = sandbox(tmp_path / "SWAS")
    with sync_playwright() as pw, serve(root, root) as url:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(locale="zh-CN")
        page.set_default_timeout(10000)
        page.goto(url)
        calls = []
        page.on(
            "request", lambda req: calls.append(req.method) if req.url == f"{url}/api/auth/login" else None
        )
        field = page.get_by_role("textbox", name="密码")
        button = page.get_by_role("button", name="登录", exact=True)
        field.fill("wrong-test-password")
        button.click()
        expect(page.get_by_text("登录失败，剩余")).to_be_visible()
        assert calls == ["POST"]
        expect(button).to_be_enabled()
        field.fill(yaml.safe_load((root / "config/deploy.yaml").read_bytes())["Backend"]["Password"])
        button.click()
        expect(page.get_by_role("button", name="Open configuration: SWAS")).to_be_visible()
        assert calls == ["POST", "POST"]
        browser.close()


def test_webui(tmp_path):
    """P0-02/04/05/07/10. Fresh browser context and fresh supervisor on restart."""
    root = sandbox(tmp_path / "SWAS")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        with serve(root, root) as url:
            page = login(browser, root, url)
            expect(page.get_by_text("魔力石放行比例（%）", exact=True)).to_be_visible()
            expect(page.get_by_role("textbox").nth(1)).to_have_value("20")
            page.get_by_role("checkbox").first.click()
            page.get_by_role("textbox").first.fill("27")
            page.get_by_role("textbox").first.press("Tab")
            page.get_by_role("button", name="编辑").first.click()
            source = page.get_by_role("button", name="拖动排序 任务名")
            target = page.get_by_role("button", name="拖动排序 时间")
            source.hover()
            box = target.bounding_box()
            page.mouse.down()
            page.mouse.move(box["x"] + 5, box["y"] + 3, steps=25)
            page.mouse.up()
            expect(page.get_by_role("button", name="上移 任务名")).to_be_disabled()
            # The drag overlay consumes clicks while its exit animation is active.
            page.wait_for_timeout(450)
            page.get_by_role("button", name="保存", exact=True).click()
            expect(page.get_by_role("dialog")).to_be_hidden()
            expect(page.locator("main [data-slot=badge]:visible")).to_have_text(
                ["任务名", "时间", "间隔", "邮箱", "友情点", "红水晶"]
            )
            page.close()

        with serve(root, tmp_path) as url:
            page = login(browser, root, url)
            expect(page.get_by_role("checkbox").first).to_be_checked()
            expect(page.get_by_role("textbox").first).to_have_value("27")
            expect(page.locator("main [data-slot=badge]:visible")).to_have_text(
                ["任务名", "时间", "间隔", "邮箱", "友情点", "红水晶"]
            )
            page.get_by_role("button", name="调度验证").click()
            disabled = page.get_by_role("button", name="已关闭")
            expect(disabled).to_have_count(2)
            disabled.first.click()
            expect(disabled).to_have_count(1)
            start = page.get_by_role("button", name="启动", exact=True)
            start.click()
            expect(page.get_by_role("img", name="Waiting")).to_be_visible(timeout=15000)
            times = page.get_by_role("main").get_by_role("textbox")
            expect(times.first).not_to_have_value("2020-01-01 00:00:00")
            expect(times.last).to_have_value("2020-01-01 00:00:00")
            disabled.click()
            expect(times.last).not_to_have_value("2020-01-01 00:00:00", timeout=15000)
            # The main Stop button kills the worker. Its adjacent pause icon
            # asks the scheduler to yield at its next checkpoint.
            page.locator("button:has(svg.lucide-circle-pause)").click()
            expect(start).to_be_visible(timeout=15000)
            page.close()
        browser.close()
    assert not (tmp_path / "config").exists()
    log = "".join(p.read_text(encoding="utf8") for p in sorted((root / "log").glob("*_SWAS.txt")))
    assert (
        log.index("ProbeAlpha | ")
        < log.index("Goto main page during wait")
        < log.index('Config "SWAS" modified')
        < log.index("ProbeBeta | ")
    )
    assert log.count(" | 27 min") == 2
    assert "scheduler-stopping" in log
    events = (root / "events.txt").read_text().splitlines()
    assert len(events) >= 5 and set(events) == {"attached"}


def test_recover_deploy_without_losing_tasks(tmp_path):
    """Exercise the documented recovery in a disposable profile."""
    root = sandbox(tmp_path / "SWAS")
    deploy = root / "config/deploy.yaml"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        with serve(root, root) as url:
            page = login(browser, root, url)
            page.get_by_role("textbox").first.fill("35")
            page.get_by_role("textbox").first.press("Tab")
            expect(page.get_by_text("设置已保存", exact=True).first).to_be_visible()
            page.close()
        previous = yaml.safe_load(deploy.read_bytes())["Backend"]["Password"]
        deploy.rename(deploy.with_suffix(".backup"))
        with serve(root, root) as url:
            page = login(browser, root, url, enter=True)
            expect(page.get_by_role("textbox").first).to_have_value("35")
            current = yaml.safe_load(deploy.read_bytes())["Backend"]["Password"]
            rotated = not secrets.compare_digest(previous, current)
            assert rotated
            page.close()
        browser.close()
    assert set((root / "events.txt").read_text().splitlines()) == {"attached"}


def test_native_preview_canvas(tmp_path):
    """Only the disposable worker receives a synthetic, controller-backed probe."""
    root = sandbox(tmp_path / "SWAS")
    shutil.copytree(ROOT / "assets", root / "assets")
    shutil.copy2(ROOT / "tests/memory.py", root / "memory_demo.py")
    main = root / "module/main.py"
    main.write_text(
        main.read_text(encoding="utf8").replace(
            "return MaaDevice(DeviceConfig.from_config(self.config))",
            """from memory_demo import MemoryController, scene
        frame=scene("Island")
        frame[248:376,92:240]=(0,0,255)
        frame[248:376,980:1128]=(255,0,0)
        return MaaDevice(DeviceConfig.from_config(self.config),MemoryController(frame))""",
        ),
        encoding="utf8",
    )
    probe = root / "module/tasks/probe.py"
    probe.write_text(
        probe.read_text(encoding="utf8")
        .replace("self.config = config", "self.config = config\n        self.device = device")
        .replace(
            "self._report()",
            """for _ in range(10):
            self.device.run("Locate",{"Island"})
        self._report()""",
        ),
        encoding="utf8",
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        with serve(root, root) as url:
            page = login(browser, root, url)
            page.get_by_role("button", name="调度验证").click()
            disabled = page.get_by_role("button", name="已关闭")
            expect(disabled).to_have_count(2)
            disabled.first.click()
            expect(disabled).to_have_count(1)
            page.get_by_role("button", name="Open configuration: SWAS").click()
            expect(page.locator("canvas")).to_have_count(1)
            start = page.get_by_role("button", name="启动", exact=True)
            start.click()
            page.wait_for_function(
                """() => {
              const frame=document.querySelector("canvas")
              if (!frame || frame.width!==640 || frame.height!==360) return false
              const target=document.createElement("canvas")
              target.width=640
              target.height=360
              const ctx=target.getContext("2d")
              ctx.drawImage(frame,0,0)
              const left=ctx.getImageData(80,150,1,1).data
              const right=ctx.getImageData(520,150,1,1).data
              return left[0]>245 && left[2]<10 && right[2]>245 && right[0]<10
            }""",
                timeout=15000,
            )
            # The worker still has ten native page checks to complete after its first preview.
            expect(page.get_by_role("img", name="Waiting")).to_be_visible(timeout=60000)
            page.locator("button:has(svg.lucide-circle-pause)").click()
            expect(start).to_be_visible(timeout=15000)
            page.close()
        browser.close()
    assert set((root / "events.txt").read_text().splitlines()) == {"attached"}


def test_foreground_and_gap_cards(tmp_path):
    """Seven separate disabled schedules and localized grants in the installed WebUI."""
    root = sandbox(tmp_path / "SWAS")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        with serve(root, root) as url:
            page = login(browser, root, url)
            page.get_by_role("button", name="前台任务", exact=True).click()
            main = page.get_by_role("main")
            disabled = main.get_by_role("button", name="已关闭")
            expect(disabled).to_have_count(6)
            for label in (
                "收取体力",
                "收取魔力石",
                "收取红水晶",
                "宝箱领取方式",
                "宝箱优先顺序",
                "允许挑战基安",
                "收取非体力邮件",
                "允许空队自动布置",
                "每盏灯预留体力",
                "领取当期达标箱",
                "领取五档积分奖",
            ):
                expect(main.get_by_text(label, exact=True)).to_be_visible()
            expect(main.locator("button[role=checkbox][aria-checked=true]")).to_have_count(20)
            expect(main.get_by_text("手动领取", exact=True)).to_be_visible()
            expect(main.locator("[data-slot=filter-order-pills]:visible")).to_have_count(2)
            expect(main.get_by_text("能量提取机间隔（小时）", exact=True)).to_have_count(0)
            page.get_by_role("button", name="后台连战", exact=True).click()
            expect(disabled).to_have_count(4)
            expect(main.get_by_text("幸运尾数", exact=True)).to_have_count(1)
            expect(main.get_by_text("每场预计秒数", exact=True)).to_have_count(0)
            for label in ("当日属性精髓", "剧情目标", "补差顺序"):
                expect(main.get_by_text(label, exact=True)).to_be_visible()
            expect(main.locator("[data-slot=badge]:visible")).to_have_text(["属性精髓", "剧情探访"])
            page.close()
        browser.close()


def test_priority_editors_are_independent_across_restarts(tmp_path):
    """Drag all five purchase plans. Editing order must not enable a task or authorize spending."""
    root = sandbox(tmp_path / "SWAS")
    groups = {"定时魔法商店": 2, "兑换与制作": 3}
    expected = {}

    def open_group(page, group):
        page.get_by_role("button", name=group, exact=True).click()
        rows = page.locator("main [data-slot=filter-order-pills]:visible")
        expect(rows).to_have_count(groups[group])
        expect(page.get_by_role("button", name="已关闭", exact=True)).to_have_count(groups[group])
        return [row.locator("[data-slot=badge]") for row in rows.all()]

    def check_flags(page, group):
        toggles = page.locator("main").get_by_role("checkbox")
        expect(toggles).to_have_count(0)
        inputs = page.locator("main").get_by_role("textbox")
        expected = 10 if group == "定时魔法商店" else 17
        # Each task also renders one editable date/time in its scheduler.
        expect(inputs).to_have_count(expected + groups[group])
        assert sum(box.input_value() == "0" for box in inputs.all()) == expected

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        with serve(root, root) as url:
            page = login(browser, root, url)
            for group in groups:
                lists = open_group(page, group)
                check_flags(page, group)
                expected[group] = [badges.all_text_contents() for badges in lists]
                if group == "定时魔法商店":
                    # The pack size changes between shelves. The label describes the item only.
                    assert all("未知召唤书" in map(str.strip, items) for items in expected[group])
                for index, items in enumerate(expected[group]):
                    assert len(items) >= 2 and len(set(items)) == len(items)
                    page.get_by_role("button", name="编辑", exact=True).nth(index).click()
                    dialog = page.get_by_role("dialog")
                    expect(dialog).to_be_visible()
                    # Put a different item at the head in each of the two shared-engine plans.
                    pick = 1 if index == 0 else len(items) - 1
                    moved = items[pick]
                    source = dialog.get_by_role("button", name="拖动排序 " + moved, exact=True)
                    target = dialog.get_by_role("button", name="拖动排序 " + items[0], exact=True)
                    source.hover()
                    box = target.bounding_box()
                    page.mouse.down()
                    page.mouse.move(box["x"] + 6, box["y"] + 3, steps=34)
                    page.mouse.up()
                    expect(dialog.get_by_role("button", name="上移 " + moved, exact=True)).to_be_disabled()
                    page.wait_for_timeout(450)
                    dialog.get_by_role("button", name="保存", exact=True).click()
                    expect(dialog).to_be_hidden()
                    items.insert(0, items.pop(pick))
                    for badges, order in zip(lists, expected[group], strict=True):
                        expect(badges).to_have_text(order)
                check_flags(page, group)
            page.close()
        with serve(root, tmp_path) as url:
            page = login(browser, root, url)
            for group, orders in expected.items():
                for badges, order in zip(open_group(page, group), orders, strict=True):
                    expect(badges).to_have_text(order)
                check_flags(page, group)
            page.close()
        browser.close()
