"""基米奈桌宠核心逻辑、双源监控、抠像工具与 Qt 界面离屏烟雾测试。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from jiminai_pet.codex_quota import parse_rate_limits_payload
from jiminai_pet.llm_client import extract_candidate_memories
from jiminai_pet.monitors import DualActivityMonitor
from jiminai_pet.storage import LocalStore
import process_assets


class TestCoreLogic(unittest.TestCase):
    def test_storage_chat_memory_and_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = LocalStore(Path(td) / "test.db")
            sid = store.create_session("测试对话")
            store.add_message(sid, "user", "记住我喜欢紫粉星空配色")
            store.add_message(sid, "assistant", "记住啦喵~")
            self.assertEqual(len(store.get_messages(sid)), 2)
            self.assertEqual(len(store.search_messages("紫粉星空")), 1)

            cands = extract_candidate_memories("记住我喜欢紫粉星空配色")
            self.assertTrue(len(cands) >= 1)
            mid = store.add_memory(cands[0][0], category=cands[0][1], pinned=True)
            self.assertEqual(len(store.list_memories("紫粉")), 1)
            store.update_memory(mid, "喜欢星空紫蓝粉金", "偏好", True)
            self.assertEqual(store.list_memories()[0]["content"], "喜欢星空紫蓝粉金")
            store.delete_memory(mid)
            self.assertEqual(len(store.list_memories()), 0)

            self.assertTrue(store.record_token_event("e1", "Antigravity", "s1", "gemini-4", 1000, 500, 200))
            self.assertFalse(store.record_token_event("e1", "Antigravity", "s1", "gemini-4", 1000, 500, 200))
            self.assertTrue(store.record_token_event("e2", "Codex", "s2", "gpt-5", 300, 100, 0))
            summary = store.get_token_summary()
            self.assertEqual(summary.today_total, 1900)
            self.assertEqual(summary.by_source_total["Antigravity"], 1500)
            self.assertEqual(summary.by_source_total["Codex"], 400)

    def test_dual_monitor_antigravity_and_codex(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = LocalStore(base / "mon.db")
            ag_log = base / "brain" / "conv-001" / ".system_generated" / "logs" / "transcript.jsonl"
            ag_log.parent.mkdir(parents=True)
            ag_log.write_text("", encoding="utf-8")

            codex_log = base / "codex_sessions" / "2026-12-02" / "rollout-1.jsonl"
            codex_log.parent.mkdir(parents=True)
            codex_log.write_text("", encoding="utf-8")

            mon = DualActivityMonitor(
                store=store,
                antigravity_dir=base / "brain",
                codex_dir=base / "codex_sessions",
            )
            # 首次引导扫描
            snap0 = mon.poll()
            self.assertFalse(snap0.is_working)

            # 1) Antigravity 开始工作 + 调工具
            with ag_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE"}) + "\n")
                fh.write(
                    json.dumps(
                        {
                            "step_index": 1,
                            "source": "MODEL",
                            "type": "PLANNER_RESPONSE",
                            "status": "DONE",
                            "model": "gemini-4-neon",
                            "input_tokens": 1200,
                            "output_tokens": 300,
                            "tool_calls": [{"name": "write_file", "args": {}}],
                        }
                    )
                    + "\n"
                )
            snap1 = mon.poll()
            self.assertTrue(snap1.is_working)
            self.assertEqual(snap1.tasks[0].source, "antigravity")
            self.assertEqual(snap1.tasks[0].activity, "code")

            # 2) Codex 同时开始执行命令
            with codex_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}}) + "\n")
                fh.write(json.dumps({"type": "event_msg", "payload": {"type": "exec_command_begin", "name": "shell"}}) + "\n")
            snap2 = mon.poll()
            self.assertEqual(snap2.active_count, 2)

            # 3) Antigravity 完成任务
            with ag_log.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "step_index": 2,
                            "source": "MODEL",
                            "type": "PLANNER_RESPONSE",
                            "status": "DONE",
                            "model": "gemini-4-neon",
                            "input_tokens": 400,
                            "output_tokens": 200,
                        }
                    )
                    + "\n"
                )
            snap3 = mon.poll()
            self.assertEqual(len(snap3.newly_completed), 1)
            self.assertEqual(snap3.newly_completed[0].source, "antigravity")
            # Codex 仍在运行
            self.assertEqual(snap3.active_count, 1)

            # 4) Codex 完成任务并记录 Token
            with codex_log.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "id": "tok-1",
                            "type": "event_msg",
                            "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 500, "output_tokens": 150}}},
                        }
                    )
                    + "\n"
                )
                fh.write(json.dumps({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}}) + "\n")
            snap4 = mon.poll()
            self.assertFalse(snap4.is_working)
            self.assertEqual(len(snap4.newly_completed), 1)
            self.assertEqual(snap4.newly_completed[0].source, "codex")

            summary = store.get_token_summary()
            self.assertEqual(summary.by_source_total["Antigravity"], 2100)
            self.assertEqual(summary.ag_all_total, 2100)
            self.assertEqual(summary.by_source_total["Codex"], 650)

    def test_codex_quota_parsing_and_ag_full_history_scan(self) -> None:
        # 1) 验证 Codex CLI JSON-RPC 返回的 5h 与周剩余百分比解析
        rpc_payload = {
            "rateLimitsByLimitId": {
                "codex": {
                    "planType": "plus",
                    "primary": {"windowDurationMins": 300, "usedPercent": 28.5, "resetsAt": 1999999999},
                    "secondary": {"windowDurationMins": 10080, "usedPercent": 42, "resetsAt": 2000200000},
                }
            }
        }
        q = parse_rate_limits_payload(rpc_payload, source="cli")
        self.assertTrue(q.has_data)
        self.assertAlmostEqual(q.five_hour.remaining_percent, 71.5)
        self.assertAlmostEqual(q.weekly.remaining_percent, 58.0)
        self.assertEqual(q.plan, "plus")

        # 2) 验证 Codex 本地日志 rate_limits 兜底提取 & Antigravity 超过 15 个历史会话的全量累计 Token 统计
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = LocalStore(base / "hist.db")
            for i in range(18):
                ag_log = base / "brain" / f"conv-{i:03d}" / ".system_generated" / "logs" / "transcript.jsonl"
                ag_log.parent.mkdir(parents=True)
                ag_log.write_text(
                    json.dumps(
                        {
                            "step_index": 1,
                            "source": "MODEL",
                            "type": "PLANNER_RESPONSE",
                            "status": "DONE",
                            "input_tokens": 100,
                            "output_tokens": 50,
                            "cache_read_tokens": 25,
                            "created_at": "2026-12-01T10:00:00Z",
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )

            codex_log = base / "codex_sessions" / "rollout-q.jsonl"
            codex_log.parent.mkdir(parents=True)
            codex_log.write_text(
                json.dumps(
                    {
                        "type": "event_msg",
                        "payload": {
                            "type": "token_count",
                            "rate_limits": {
                                "primary": {"window_minutes": 300, "used_percent": 15},
                                "secondary": {"window_minutes": 10080, "used_percent": 30},
                            },
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            mon = DualActivityMonitor(store=store, antigravity_dir=base / "brain", codex_dir=base / "codex_sessions")
            snap = mon.poll()
            self.assertIsNotNone(snap.codex_quota_from_log)
            self.assertAlmostEqual(snap.codex_quota_from_log.five_hour.remaining_percent, 85.0)
            self.assertAlmostEqual(snap.codex_quota_from_log.weekly.remaining_percent, 70.0)

            summary = store.get_token_summary()
            self.assertEqual(summary.ag_all_total, 18 * 150)
            self.assertEqual(summary.ag_total_cache, 18 * 25)

    def test_chroma_key_green_and_white_protection(self) -> None:
        # 构造绿幕背景 + 中心紫蓝头发与纯白袖套
        img = Image.new("RGB", (100, 100), (0, 255, 0))
        for y in range(25, 75):
            for x in range(25, 50):
                img.putpixel((x, y), (124, 115, 240))  # 紫蓝发色
            for x in range(50, 75):
                img.putpixel((x, y), (255, 255, 255))  # 白色袖套
        keyed = process_assets.chroma_key_green(img)
        self.assertEqual(keyed.getpixel((5, 5))[3], 0)        # 绿幕完全透明
        self.assertEqual(keyed.getpixel((35, 50))[3], 255)    # 紫蓝完好保留
        self.assertEqual(keyed.getpixel((62, 50))[3], 255)    # 白色袖套完好保留

    def test_sustained_loop_and_hub_blending(self) -> None:
        # 1) 验证离线三段式与首尾回正衔接生成
        hub = Image.new("RGBA", (64, 64), (124, 115, 240, 255))
        frames = [Image.new("RGBA", (64, 64), (220, 134, 247, 255)) for _ in range(40)]
        blended, meta = process_assets.add_hub_and_loop_blends(
            frames,
            process_assets.ACTION_SPECS["work_pc"],
            hub_img=hub,
            blend_frames=6,
        )
        self.assertIsNotNone(meta)
        self.assertGreater(len(blended), len(frames))
        self.assertLess(meta["loopStart"], meta["loopEnd"])
        self.assertEqual(meta["totalFrames"], len(blended))

        # 2) 验证播放器三段式 enter -> loop -> exit 自动衔接下一个动作
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QApplication
        from jiminai_pet.animation import ActionClip, AnimationLibrary, PetAnimator

        _app = QApplication.instance() or QApplication([])
        lib = AnimationLibrary("light")
        pm = QPixmap(64, 64)
        clip = ActionClip(
            action_id="work_pc",
            label="用电脑工作",
            loop=True,
            fps=60,
            frames=[pm] * 60,
            sustained_profile={"loopStart": 10, "loopEnd": 45, "totalFrames": 60},
        )
        lib._cache["work_pc"] = clip
        lib.manifest = {"actions": {"work_pc": {"id": "work_pc", "fps": 60, "loop": True}}}

        anim = PetAnimator(lib, transition_sec=0.16)
        anim.play("work_pc", loop=True)
        self.assertEqual(anim.sustained_phase, "enter")
        # 推进到中段循环
        idx_loop, ended = anim._current_clip_frame_index(clip, anim.started_at + 0.25)
        self.assertFalse(ended)
        self.assertEqual(anim.sustained_phase, "loop")
        self.assertGreaterEqual(idx_loop, 10)
        # 请求自然收尾并衔接 idle_01
        self.assertTrue(anim.request_exit(next_action="idle_01", next_loop=True))
        anim._current_clip_frame_index(clip, anim.started_at + 1.0)
        self.assertEqual(anim.sustained_phase, "exit")
        _, ended_exit = anim._current_clip_frame_index(clip, anim._exit_start_ts + 0.5)
        self.assertTrue(ended_exit)

        # 3) 验证字节级 LRU 预算淘汰（确保多动作轮播不会无限吃内存）
        lib_mem = AnimationLibrary("light", max_cache_mb=64, initial_render_px=256)
        lib_mem._clear_all_caches(bump_gen=True)
        for i in range(5):
            big_clip = ActionClip(
                action_id=f"fake_{i}",
                label=f"fake_{i}",
                loop=True,
                fps=48,
                frames=[QPixmap(256, 256)],
                memory_bytes=25 * 1024 * 1024,
            )
            lib_mem._evict_if_needed(big_clip.memory_bytes, protect_action=big_clip.action_id)
            lib_mem._cache[big_clip.action_id] = big_clip
            lib_mem._cached_bytes_total += big_clip.memory_bytes
        self.assertLessEqual(lib_mem.cached_memory_bytes(), 64 * 1024 * 1024)
        self.assertIn("fake_4", lib_mem._cache)
        self.assertNotIn("fake_0", lib_mem._cache)

    def test_qt_windows_offscreen_smoke(self) -> None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory() as td:
            os.environ["JIMINAI_DATA_DIR"] = td
            from PySide6.QtWidgets import QApplication
            from jiminai_pet.animation import AnimationLibrary
            from jiminai_pet.audio import AudioManager
            from jiminai_pet.config import AppConfig
            from jiminai_pet.console_window import ConsoleWindow
            from jiminai_pet.pet_window import PetWindow
            from jiminai_pet.status_card import StatusCardWindow

            app = QApplication.instance() or QApplication([])
            cfg = AppConfig()
            store = LocalStore(Path(td) / "ui.db")
            lib = AnimationLibrary("light")
            audio = AudioManager(enabled=False)

            pet = PetWindow(cfg, lib, audio)
            card = StatusCardWindow(cfg.theme_mode)
            console = ConsoleWindow(cfg, store, lib, audio)

            pet.trigger_meow()
            pet.trigger_hiss(from_drag=False)
            self.assertEqual(pet.animator.action_id, "secret_hiss")
            self.assertIn("secret_hiss", process_assets.ACTION_SPECS)
            pet.set_pet_size(280, persist=False, show_tip=True)
            self.assertEqual(pet.width(), 280)
            pet.animator.play("work_pc", loop=True)
            pet.animator.play("drag_scruff", loop=True)
            pet._dock_to_edge("right")
            pet._undock_from_edge()
            card.set_expanded(True)
            q_demo = parse_rate_limits_payload(
                {
                    "rateLimits": {
                        "primary": {"windowDurationMins": 300, "usedPercent": 25},
                        "secondary": {"windowDurationMins": 10080, "usedPercent": 40},
                    }
                },
                source="cli",
            )
            card.update_codex_quota(q_demo)
            console.update_codex_quota(q_demo)
            self.assertEqual(card.lbl_5h_pct.text(), "75%")
            self.assertEqual(card.lbl_wk_pct.text(), "60%")
            self.assertIn("75%", card.capsule_metric_label.text())
            self.assertIn("60%", card.capsule_metric_label.text())
            card.set_expanded(False)
            console.switch_page("chat")
            console.switch_page("memory")
            console.switch_page("settings")
            console.apply_theme("light")
            console.apply_theme("dark")

            pet.close()
            card.close()
            console.close()
            app.processEvents()

    def test_music_monitor_hotkey_and_vision_api(self) -> None:
        from types import SimpleNamespace
        from jiminai_pet.config import AppConfig
        from jiminai_pet.hotkey import parse_hotkey_string
        from jiminai_pet.llm_client import build_vision_payload, encode_image_for_vision
        from jiminai_pet.music_monitor import (
            LocalMusicMonitor,
            MusicSnapshot,
            format_now_playing,
            is_allowed_local_music_app,
            parse_track_from_window_title,
        )

        # 1) 快捷键解析
        self.assertIsNotNone(parse_hotkey_string("Ctrl+Shift+A"))
        self.assertIsNotNone(parse_hotkey_string("Alt+F2"))
        self.assertIsNone(parse_hotkey_string("A"))  # 禁止劫持无修饰单字母键

        # 2) 本地音乐白名单与浏览器严格排除
        self.assertTrue(is_allowed_local_music_app("QQMusic.exe"))
        self.assertTrue(is_allowed_local_music_app("cloudmusic.exe"))
        self.assertTrue(is_allowed_local_music_app("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"))
        self.assertTrue(is_allowed_local_music_app("SodaMusic.exe"))
        self.assertFalse(is_allowed_local_music_app("chrome.exe"))
        self.assertFalse(is_allowed_local_music_app("msedge.exe"))
        self.assertFalse(is_allowed_local_music_app("firefox.exe"))
        self.assertEqual(format_now_playing("晴天", "周杰伦"), "正在播放: 晴天  周杰伦")
        self.assertEqual(parse_track_from_window_title("晴天 - 周杰伦 - 网易云音乐"), ("晴天", "周杰伦"))

        # 3) SMTC 过滤逻辑（忽略浏览器，只选本地音乐软件）
        mon = LocalMusicMonitor(enabled=True, pause_debounce_sec=0.0)
        snap = mon.evaluate_sessions(
            [
                {"app": "chrome.exe", "status": "Playing", "title": "某B站视频", "artist": "UP主"},
                {"app": "QQMusic.exe", "status": "Playing", "title": "众生", "artist": "Gary Chan"},
            ],
            allow_window_fallback=False,
        )
        self.assertTrue(snap.is_playing)
        self.assertEqual(snap.display_text, "正在播放: 众生  Gary Chan")

        # 4) 多模态识图请求构造（Gemini + OpenAI 兼容双模式）
        img = Image.new("RGB", (64, 48), (120, 90, 220))
        import io as _io
        buf = _io.BytesIO()
        img.save(buf, format="PNG")
        mime, b64 = encode_image_for_vision(buf.getvalue())
        self.assertEqual(mime, "image/jpeg")
        self.assertGreater(len(b64), 20)

        cfg = AppConfig(llm_provider="gemini", llm_api_key="test-key", llm_model="gemini-2.5-flash")
        _u, _h, params, payload = build_vision_payload(
            cfg, b64, mime, [{"role": "user", "content": "识别图中内容"}], []
        )
        self.assertEqual(params["key"], "test-key")
        self.assertEqual(payload["contents"][0]["parts"][0]["inline_data"]["mime_type"], "image/jpeg")

        cfg_oai = AppConfig(llm_provider="openai_compat", llm_api_key="sk-test", llm_base_url="https://api.example.com/v1", llm_model="gpt-4o")
        u2, h2, _p2, payload2 = build_vision_payload(
            cfg_oai, b64, mime, [{"role": "user", "content": "解释一下"}], []
        )
        self.assertTrue(u2.endswith("/chat/completions"))
        self.assertEqual(h2["Authorization"], "Bearer sk-test")
        self.assertEqual(payload2["messages"][1]["content"][1]["type"], "image_url")

        # 4.5) DeepSeek 主对话 + 独立视觉识图模型路由校验
        from jiminai_pet.llm_client import resolve_vision_credentials, send_vision_chat_completion
        cfg_ds = AppConfig(
            llm_provider="deepseek",
            llm_api_key="sk-ds-only",
            llm_base_url="https://api.deepseek.com",
            llm_model="deepseek-chat",
            vision_separate_enabled=False,
        )
        self.assertIn("纯文本模型", send_vision_chat_completion(cfg_ds, buf.getvalue(), [{"role": "user", "content": "识图"}], []))
        cfg_ds.vision_separate_enabled = True
        cfg_ds.vision_provider = "gemini"
        cfg_ds.vision_api_key = "gem-vis-key"
        cfg_ds.vision_model = "gemini-2.5-flash"
        vp, _vb, vk, vm = resolve_vision_credentials(cfg_ds)
        self.assertEqual((vp, vk, vm), ("gemini", "gem-vis-key", "gemini-2.5-flash"))
        _u3, _h3, p3, _pl3 = build_vision_payload(cfg_ds, b64, mime, [{"role": "user", "content": "看图"}], [])
        self.assertEqual(p3["key"], "gem-vis-key")

        # 5) 音乐与工作态优先级 + 浮窗组件离屏烟雾测试
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory() as td:
            os.environ["JIMINAI_DATA_DIR"] = td
            from PySide6.QtGui import QPixmap
            from PySide6.QtWidgets import QApplication
            from jiminai_pet.animation import AnimationLibrary
            from jiminai_pet.audio import AudioManager
            from jiminai_pet.music_bar import MusicNowPlayingBar
            from jiminai_pet.pet_window import PetWindow
            from jiminai_pet.vision_dialog import VisionAskDialog

            app = QApplication.instance() or QApplication([])
            store = LocalStore(Path(td) / "v.db")
            lib = AnimationLibrary("light")
            aud = AudioManager(enabled=False)
            pet = PetWindow(cfg, lib, aud)
            bar = MusicNowPlayingBar("dark")
            bar.set_playing_text(snap.display_text)
            self.assertEqual(bar._text, "正在播放: 众生  Gary Chan")

            # 空闲听歌 -> music_speaker
            pet.apply_music_snapshot(snap)
            self.assertEqual(pet.animator.action_id, "music_speaker")
            # 工作态启动 -> 切到 work_pc（底部播放条独立保留）
            pet.apply_monitor_snapshot(SimpleNamespace(newly_completed=False, is_working=True, primary_activity="code"))
            self.assertEqual(pet.animator.action_id, "work_pc")
            # 工作结束且仍在听歌 -> work_pc 优雅合电脑收尾并预约衔接 music_speaker
            pet.apply_monitor_snapshot(SimpleNamespace(newly_completed=True, is_working=False, primary_activity="idle"))
            if pet.animator.sustained_phase in ("enter", "loop", "exit"):
                self.assertIsNotNone(pet.animator._pending_next)
                self.assertEqual(pet.animator._pending_next[0], "music_speaker")
                pet.animator.play("music_speaker", loop=True)
            else:
                self.assertEqual(pet.animator.action_id, "music_speaker")
            # 停止听歌 -> music_speaker 优雅收起麦克风与小音箱并预约回 idle_01
            pet.apply_music_snapshot(MusicSnapshot())
            if pet.animator.sustained_phase in ("enter", "loop", "exit"):
                self.assertIsNotNone(pet.animator._pending_next)
                self.assertEqual(pet.animator._pending_next[0], "idle_01")
            else:
                self.assertEqual(pet.animator.action_id, "idle_01")

            from jiminai_pet.console_window import ConsoleWindow

            console = ConsoleWindow(cfg, store, lib, aud)
            ds_idx = console.cb_provider.findData("deepseek")
            self.assertGreaterEqual(ds_idx, 0)
            console.cb_provider.setCurrentIndex(ds_idx)
            self.assertEqual(console.ed_base_url.text(), "https://api.deepseek.com")
            self.assertEqual(console.cb_model.currentText(), "deepseek-chat")
            self.assertGreaterEqual(console.cb_model.findText("deepseek-reasoner"), 0)
            console.close()

            dlg = VisionAskDialog(cfg, store, QPixmap(120, 80), auto_ask=False)
            dlg.close()
            bar.close()
            pet.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
