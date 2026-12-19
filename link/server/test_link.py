"""Offline checks for the PS2 menu, OLK1 pad and video request. No games or drivers are started."""
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

spec = importlib.util.spec_from_file_location("stim_link_server", Path(__file__).with_name("link.py"))
link = importlib.util.module_from_spec(spec)
spec.loader.exec_module(link)


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.original = link.games
        link.games = []
        link.covers.clear()

    def tearDown(self):
        link.games = self.original
        link.covers.clear()

    def exchange(self, *chunks):
        client = Mock()
        client.recv.side_effect = [*chunks, b""]
        link.request(client)
        client.sendall.assert_called_once()
        head, body = client.sendall.call_args.args[0].split(b"\r\n\r\n", 1)
        self.assertIn(f"Content-Length: {len(body)}".encode(), head.split(b"\r\n"))
        return int(head.split()[1]), body

    def get(self, path):
        return self.exchange(b"GET ", path.encode() + b" HTTP/1.0\r\n", b"\r\n")

    def test_only_known_player_shortcuts_on_windows(self):
        root = Path(__file__).resolve().parent
        start = root / "Microsoft/Windows/Start Menu/Programs/Roblox/Roblox Player.lnk"
        desktop = root / "Desktop/Roblox Player.lnk"
        present = {start, desktop, start.with_name("Roblox Studio.lnk")}
        with patch.dict(link.os.environ, {"APPDATA": str(root), "USERPROFILE": str(root)}, clear=True), \
                patch.object(Path, "is_file", lambda p: p in present), patch.object(link.sys, "platform", "win32"):
            self.assertEqual(link.roblox_games(), [("roblox", "Roblox Player", str(start), None)])
            with patch.object(link.sys, "platform", "linux"):
                self.assertEqual(link.roblox_games(), [])
            present.remove(start)
            self.assertEqual(link.roblox_games()[0][2], str(desktop))
            present.remove(desktop)
            self.assertEqual(link.roblox_games(), [])

    def test_focus_existing_player_without_relaunch(self):
        with patch.object(link, "windows", return_value={45: 99}), patch.object(link, "exe", return_value="robloxplayerbeta.exe"), \
                patch.object(link.threading, "Thread") as worker, patch.object(link.os, "startfile", create=True) as launch:
            link.launch(("roblox", "Roblox Player", "Roblox Player.lnk", None))
            launch.assert_not_called()
            worker.assert_called_once_with(target=link.to_front, args=({},), kwargs={"player_only": True}, daemon=True)

    def test_catalog_and_launch_without_epic(self):
        player = ("roblox", "Roblox Player", "Roblox Player.lnk", None)
        library = [("STEAM", f"A{i}\nExtra", "steam://rungameid/1", None) for i in range(25)]
        with patch.object(link, "roblox_games", return_value=[player]), \
                patch.object(link, "epic_games", autospec=True, side_effect=KeyError("bad manifest")), \
                patch.object(link, "steam_games", return_value=library), \
                patch.object(link, "gfn_games", return_value=[]), patch("sys.stderr", new_callable=io.StringIO) as err:
            status, data = self.get("/catalog")
            self.assertEqual(status, 200)
            self.assertIn("epic_games", err.getvalue())
        lines = data.splitlines()
        self.assertEqual(lines[0], b"roblox\tRoblox Player")
        self.assertEqual(len(lines), 26)
        self.assertTrue(all(len(line.split(b"\t")[0]) <= 7 for line in lines))
        with patch.object(link, "windows", return_value={}), patch.object(link.threading, "Thread"), \
                patch.object(link.os, "startfile", create=True) as start, patch.object(link.subprocess, "Popen") as run:
            self.assertEqual(self.get("/launch/0"), (200, b""))
            start.assert_called_once_with(player[2])
            run.assert_not_called()
            start.side_effect = OSError("shortcut disappeared")
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(self.get("/launch/0"), (500, b""))
                self.assertIn("shortcut disappeared", err.getvalue())

    def test_local_covers_distinct_cached_ct16(self):
        link.games = [("roblox", "Roblox Player", "", None), ("EPIC", "Other game", "", "")]
        with patch.object(link.urllib.request, "urlopen", side_effect=AssertionError("network")), \
                patch.object(link, "title_card", wraps=link.title_card) as draw:
            status, data = self.get("/cover/0")
            self.assertEqual(status, 200)
            self.assertEqual(len(data), 256 * 368 * 2)
            self.assertTrue(all(high & 128 for high in data[1::2]))
            self.assertEqual(self.get("/cover/0"), (200, data))
            draw.assert_called_once()
            self.assertNotEqual(self.get("/cover/1")[1], data)

    def test_unavailable_artwork_falls_back(self):
        link.games = [("STEAM", "Example", "", "https://example.invalid/cover.jpg")]
        with patch.object(link.urllib.request, "urlopen", side_effect=TimeoutError), patch("sys.stderr", io.StringIO()):
            self.assertEqual(self.get("/cover/0"), (200, link.title_card("STEAM", "Example")))

    def test_gfn_can_use_original_banner_when_steam_fails(self):
        link.games = [("GFN", "Example", [], "banner")]
        with patch.object(link, "steam_cover", return_value="tall"), patch("sys.stderr", io.StringIO()), \
                patch.object(link, "c16", side_effect=[OSError(), b"converted"]) as convert:
            self.assertEqual(self.get("/cover/0"), (200, b"converted"))
            self.assertEqual(convert.call_args_list, [call("tall"), call("banner")])

    def test_raw_play_is_not_a_tcp_video_protocol(self):
        self.assertEqual(self.exchange(b"play\n"), (400, b""))

    def test_invalid_requests_never_launch(self):
        with patch.object(link, "launch") as launch:
            for path in ("/launch/0", "/launch/-1", "/launch/abc", "/cover/0", "/missing"):
                self.assertEqual(self.get(path), (404, b""))
            self.assertEqual(self.exchange(b"GET \r\n\r\n"), (400, b""))
            self.assertEqual(self.exchange(b"GET /launch/0 HTTP/1.0\r\n"), (400, b""))
            self.assertEqual(self.exchange(b"POST /launch/0 HTTP/1.1\r\n\r\n"), (405, b""))
            self.assertEqual(self.exchange(*([b"x" * 1024] * 8)), (431, b""))
            launch.assert_not_called()


def packet(seq, buttons=0, axes=(128, 128, 128, 128)):
    return link.PAD.pack(b"OLK1", seq, buttons, *axes)


class PadTests(unittest.TestCase):
    def receive(self, events):
        pad, sock, clock = Mock(), Mock(), Mock()
        buttons = Mock(**{name: name for _, name in link.XBOX})
        stats = dict(pkts=0, lost=0, bad=0)
        clock.monotonic.return_value = 0
        reports = iter(events)

        def recv(_):
            when, data = next(reports)
            clock.monotonic.return_value = when
            if isinstance(data, Exception):
                raise data
            return data, None

        sock.recvfrom.side_effect = recv
        with patch.object(link, "time", clock), self.assertRaises(StopIteration):
            link.receive_pad(sock, stats, pad, buttons)
        return pad, stats

    def test_layout_mapping_and_deadzone(self):
        self.assertEqual(link.PAD.size, 16)
        self.assertEqual([link.axis(i) for i in range(118, 139)], [0] * 21)
        self.assertLess(link.axis(117), 0)
        self.assertGreater(link.axis(139), 0)
        pad, stats = self.receive([(0, packet(1, 0x4500, (255, 0, 123, 255)))])
        self.assertEqual(stats["pkts"], 1)
        self.assertCountEqual(pad.press_button.call_args_list,
                              [call(button="XUSB_GAMEPAD_A"), call(button="XUSB_GAMEPAD_LEFT_SHOULDER")])
        pad.left_trigger.assert_called_once_with(value=255)
        pad.right_trigger.assert_called_once_with(value=0)
        pad.left_joystick.assert_called_once_with(x_value=32767, y_value=32767)
        pad.right_joystick.assert_called_once_with(x_value=0, y_value=-32767)
        self.assertEqual(pad.method_calls[-2:], [call.reset(), call.update()])

    def test_timeout_releases_once_and_accepts_restart(self):
        pad, stats = self.receive([(0, packet(500, link.CROSS)), (0.25, link.socket.timeout()),
                                   (1.25, link.socket.timeout()), (1.26, packet(0))])
        self.assertEqual(stats, dict(pkts=2, lost=0, bad=0))
        self.assertEqual([c for c in pad.method_calls if c[0] in ("reset", "update")],
                         [call.update(), call.reset(), call.update()] * 2)

    def test_noise_and_replays_do_not_keep_pad_pressed(self):
        pad, stats = self.receive([(0, packet(88, link.L2)), (0.1, packet(88)), (0.17, packet(87)),
                                   (0.23, b"x" * 16), (0.25, b"OLK1"), (0.26, packet(0))])
        self.assertEqual(stats, dict(pkts=2, lost=0, bad=4))
        self.assertEqual(pad.reset.call_count, 2)
        self.assertEqual(pad.left_trigger.call_args_list, [call(value=255), call(value=0)])

    def test_wrap_gap_and_late_press_after_release(self):
        pad, stats = self.receive([(0, packet(0xFFFFFFFF, link.START)), (0.01, packet(0)),
                                   (0.02, packet(0xFFFFFFFF, link.START)), (0.08, packet(4))])
        self.assertEqual(stats, dict(pkts=3, lost=3, bad=1))
        pad.press_button.assert_called_once_with(button="XUSB_GAMEPAD_START")


class VideoTests(unittest.TestCase):
    def stream_factory(self, *args):
        fast, live = Mock(), Mock()
        live.Live.side_effect = lambda options: options
        live.add_args.side_effect = lambda parser: parser.set_defaults(rate=12_000_000)
        with patch.dict(sys.modules, fastsrv=fast, livesrv=live), patch.object(sys, "path", sys.path.copy()), \
                patch.object(sys, "argv", ["link.py", "--no-audio", *args]), \
                patch.object(link.threading, "Thread"), patch.object(link, "serve"):
            link.main()
        return fast.serve.call_args.args[1]

    def test_transport_stats_reaches_udp_only_when_requested(self):
        tools = Path(__file__).resolve().parents[2] / "nuld-av" / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import fastsrv
            import livesrv
        for flags in ([], ["--transport-stats"]):
            with self.subTest(flags=flags), patch.dict(sys.modules, fastsrv=fastsrv, livesrv=livesrv), \
                    patch.object(sys, "path", sys.path.copy()), \
                    patch.object(sys, "argv", ["link.py", "--no-audio", "--client", "192.168.10.2", *flags]), \
                    patch.object(link.threading, "Thread"), patch.object(link, "serve"), \
                    patch.object(fastsrv, "serve") as fast:
                link.main()
                expected = {"allowed_ip": "192.168.10.2"}
                if flags:
                    expected["transport_stats"] = True
                self.assertEqual(fast.call_args.kwargs, expected)

    def test_picture_tokens_override_per_request_only(self):
        play = self.stream_factory("--picture", "smooth")
        for token, expected in (("q1", "balanced"), ("q2", "detail"), ("q3", "smooth"), ("q4", "classic")):
            options = play(f"play 1234 {token} 640x448 l")
            self.assertEqual((options.picture, options.size, options.letterbox), (expected, (640, 448), True))
        self.assertEqual(self.stream_factory()("play q3").picture, "smooth")
        self.assertEqual(play("play q99").picture, "smooth")
        self.assertEqual(play("play").picture, "smooth")

    def test_default_old_console_and_no_letterbox(self):
        play = self.stream_factory("--no-letterbox")
        options = play("play")
        self.assertEqual((options.picture, options.size), ("balanced", (1280, 720)))
        options = play("play 1234 640x512 l q2")
        self.assertEqual((options.picture, options.size, options.letterbox), ("detail", (640, 512), False))

    def test_pal_cadence(self):
        play = self.stream_factory()
        self.assertEqual(play("play 123 640x512").fps, 25)
        self.assertEqual(play("play 124 640x448").fps, 30)
        self.assertEqual(play("play 125 1280x720").fps, 30)

    def test_untrusted_pad_ignored(self):
        sock, pad = Mock(), Mock()
        sock.recvfrom.side_effect = [(packet(12,link.CROSS), ("192.168.10.99", 8098)), StopIteration]
        with self.assertRaises(StopIteration):
            link.receive_pad(sock, {}, pad, Mock(), "192.168.10.2")
        pad.update.assert_not_called()

    def test_extended_tuning_and_host_caps(self):
        play = self.stream_factory()
        for profile, name in (("q5","composite"), ("q6","adaptive")):
            self.assertEqual(play("play 7 640x448 " + profile).picture, name)
        normal = play("play ffffffff 640x448 p500 k10")
        self.assertEqual((normal.picture,normal.fps,normal.rate), ("composite",30,5_500_000))
        boost = play("play 0123abc4 640x448 p611 k10")
        self.assertEqual((boost.picture,boost.fps,boost.rate), ("adaptive",60,6_200_000))
        self.assertTrue(boost.boost)
        self.assertFalse(boost.interpolate)
        pal = play("play 2 640x512 l p522 k10")
        self.assertEqual((pal.fps,pal.rate,pal.letterbox,pal.interpolate), (50,4_500_000,True,True))
        self.assertEqual(play("play 3 640x448 p003 k10").rate,3_500_000)
        self.assertEqual(play("play 4 640x448 p611 k5").rate,3_100_000)
        self.assertEqual(play("play 5 1280x720 p621").fps,30)
        self.assertEqual(play("play 6 640x448 p999").picture,"balanced")
        self.assertFalse(play("play 7 640x448").interpolate)
        triple = play("play abcdef01 640x448 p530 k10")
        self.assertEqual((triple.picture,triple.fps,triple.interpolate,triple.interp_step,triple.scene),
                         ("composite",60,True,3,7.0))
        selective = play("play 0123abcd 640x448 p541 k10")
        self.assertEqual((selective.picture,selective.fps,selective.interpolate,selective.interp_step,selective.scene),
                         ("composite",60,True,2,3.0))
        self.assertEqual(play("play 0123abcd 640x512 p530 k10").fps,25)
        self.assertFalse(play("play 0123abcd 640x512 p530 k10").interpolate)
        direct = play("play 0123abcd 640x448 p511 k10")
        self.assertEqual((direct.fps,direct.interpolate,direct.boost,direct.rate),(60,False,True,6_200_000))
        caption=play("play abcdef01 640x448 p504 k10")
        self.assertEqual((caption.overlay,caption.budget,caption.fps,caption.rate,caption.interpolate),
                         (True,0,30,5_500_000,False))
        both=play("play abcdef01 640x448 p627 k10")
        self.assertEqual((both.overlay,both.budget,both.picture,both.fps,both.interpolate,both.rate),
                         (True,3,"adaptive",60,True,3_500_000))
        hd=play("play abcdef01 1280x720 p004 k10")
        self.assertEqual((hd.overlay,hd.budget,hd.fps,hd.picture,hd.rate),(True,0,30,"balanced",5_500_000))
        self.assertFalse(play("play abcdef01 640x448 p623 k10").overlay)
        self.assertEqual(play("play abcdef01 640x448 p623 k10").budget,3)

    def test_pacing_token_for_slow_ethernet(self):
        play = self.stream_factory()
        self.assertEqual(play("play 7 1280x720 k10").rate, 5_500_000)
        self.assertEqual(play("play 8 640x448 k5 q3").rate, 2_750_000)
        self.assertEqual(play("play 9 1280x720 k0").rate, 12_000_000)
        self.assertEqual(play("play").rate, 12_000_000)

    def test_bad_picture_option(self):
        with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as error:
            self.stream_factory("--picture", "unknown")
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()