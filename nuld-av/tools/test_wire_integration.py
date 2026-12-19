"""In-process Live → fastsrv wire regression; no sockets, encoder, or PS2 needed."""
import contextlib
import io
import struct
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import fastsrv
import livesrv


PREAMBLE = b"psv 999999999 30 1 640 448\n".ljust(64, b"\0")
PEER = ("127.0.0.1", 9020)


def chunk(tag, data):
    return struct.pack("<c3xI", tag, len(data)) + data


def picture(kind, body):
    # Structurally representative PS2V, with synthetic (not decodable) picture data.
    head = struct.pack("<IIHBBI", len(body), 0, 0, kind, 0, 0)
    return chunk(b"V", head + body) + chunk(b"P", b"")


def audio(data):
    return chunk(b"A", data) + chunk(b"P", bytes(-len(data) % 16))


def sequence(pkt):
    return struct.unpack_from("<I", pkt, 2)[0]


class Pipe(io.BytesIO):
    """Fragment producer reads and invoke one hook between complete pictures."""

    def __init__(self, data, hook_at=None, hook=None):
        super().__init__(data)
        self.hook_at, self.hook = hook_at, hook

    def read(self, n):
        if self.hook is not None and self.tell() == self.hook_at:
            hook, self.hook = self.hook, None
            hook()
        return super().read(min(n, 73))


class Peer:
    """Accept only the next sequence, as the PS2 does, and report cumulative ACKs."""

    def __init__(self):
        self.expect, self.window, self.gap = 0, 3, False
        self.defer, self.lose = False, set()
        self.attempted, self.sent = [], []
        self.payload, self.ended = bytearray(), False

    def sendto(self, pkt, addr):
        assert addr == PEER
        self.attempted.append(pkt)
        if self.defer:
            self.defer = False
            raise BlockingIOError("mock send buffer temporarily full")
        self.sent.append(pkt)
        seq = sequence(pkt)
        if seq in self.lose:
            self.lose.remove(seq)  # send succeeds, but the receiver drops it once
        elif seq > self.expect:
            self.gap = True
        elif seq == self.expect:
            assert not self.ended, "new datagram after stream end"
            tag, data = pkt[:2], pkt[6:]
            if tag == b"PE":
                assert not data
                self.ended = True
            else:
                assert tag == b"PS" and 0 < len(data) <= fastsrv.PAY
                self.payload.extend(data)
            self.expect += 1
        return len(pkt)

    def ack(self, sender, now):
        sender.feedback(self.expect, self.window, int(self.gap), now)
        self.gap = False


class WireIntegration(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        with patch.object(livesrv, "HIGH", 0), patch.object(livesrv.threading, "Thread"), \
                patch.object(livesrv.time, "monotonic", side_effect=lambda: self.now), \
                contextlib.redirect_stdout(io.StringIO()):
            self.live = livesrv.Live(SimpleNamespace(
                size=(640, 448), fps=30, rate="4.5M", video_queue_frames=4, queue_stats=True,
            ))
        self.peer = Peer()
        self.sender = fastsrv._Client(PEER, 1024 * 1024, self.live, self.now, transport_stats=True)
        self.peer.ack(self.sender, self.now)

    def pump(self):
        self.now += .005
        return self.sender.pump(self.peer, self.now)

    def capture(self, *pipes, on_restart):
        pending = deque(pipes)
        live = self.live

        def spawn():
            live.pack = SimpleNamespace(stdout=pending.popleft())

        def kill():
            if pending:
                on_restart()
            else:
                live.closed = True

        with patch.object(live, "spawn", side_effect=spawn), patch.object(live, "kill", side_effect=kill), \
                patch.object(livesrv.time, "monotonic", side_effect=lambda: self.now), \
                patch.object(livesrv.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            live.reader()

    def finish(self, *units):
        for _ in range(16):
            self.pump()
            self.peer.ack(self.sender, self.now)
            if self.peer.ended:
                break
        self.assertTrue(self.peer.ended)
        stream = bytes(self.peer.payload)
        self.assertEqual(stream, PREAMBLE + b"".join(units))
        self.assertEqual(stream.count(PREAMBLE), 1)

    def test_startup_overrun_defers_output_until_valid_i(self):
        old = picture(1, b"o" * 16) + picture(2, b"p" * 16) * 4
        orphan = picture(2, b"x" * 16)
        first, predicted = picture(1, b"i" * 16), picture(2, b"n" * 16)

        def restarting():
            self.assertEqual((self.live.flushed, self.live.vwait), (1, 0))
            self.live.enqueue_audio(b"premature audio", self.now)
            self.assertFalse(self.pump())  # read returns None, not an end marker
            self.assertEqual(self.peer.attempted, [])
            self.assertIsNone(self.sender.end)

        self.capture(Pipe(PREAMBLE + old), Pipe(PREAMBLE + orphan + first + predicted),
                     on_restart=restarting)
        self.finish(first, predicted)

    def test_overrun_preserves_partial_i_and_cached_datagrams_after_gap(self):
        # The first I spans three full datagrams and a short tail. While it is
        # partially sent, saturate the unstarted queue and force a capture restart.
        old_i = picture(1, b"o" * (3 * fastsrv.PAY))
        stale = picture(2, b"x" * 16) * 5
        orphan = picture(2, b"p" * 16)
        new_i, predicted = picture(1, b"i" * 16), picture(2, b"n" * 16)
        fresh_audio = b"new audio payload"
        initial = PREAMBLE + old_i
        recovery_prefix = PREAMBLE + orphan + new_i

        def initial_ready():
            self.live.enqueue_audio(b"old audio queued but not started", self.now)
            self.peer.defer = True
            self.assertFalse(self.pump())
            self.assertEqual(self.sender.high, 0)
            self.peer.lose.add(1)
            self.assertTrue(self.pump())  # accept 0, lose 1, see gap upon 2
            self.assertEqual((self.peer.expect, self.peer.gap), (1, True))
            self.assertLess(self.live.at, len(self.live.cur))

        def restarting():
            self.assertEqual((self.live.flushed, self.live.dropped_video, self.live.dropped_audio), (1, 5, 1))
            self.peer.ack(self.sender, self.now)
            self.assertTrue(self.pump())  # retransmit 1 and 2, then finish old picture
            self.peer.ack(self.sender, self.now)
            self.assertFalse(self.pump())  # the new capture has not started yet
            self.assertIsNone(self.sender.end)
            self.assertEqual(bytes(self.peer.payload), initial)

        self.capture(
            Pipe(initial + stale, len(initial), initial_ready),
            Pipe(recovery_prefix + predicted, len(recovery_prefix),
                 lambda: self.live.enqueue_audio(fresh_audio, self.now)),
            on_restart=restarting,
        )
        self.finish(old_i, new_i, audio(fresh_audio), predicted)
        self.assertEqual(self.peer.attempted[0], self.peer.sent[0])
        for seq in (1, 2):
            with self.subTest(seq=seq):
                sends = [pkt for pkt in self.peer.sent if sequence(pkt) == seq]
                self.assertEqual(len(sends), 2)
                self.assertEqual(sends[0], sends[1])
        self.assertEqual(self.sender.stats.counts["resent"], 2)
        self.assertEqual(self.sender.taken, len(self.peer.payload))


if __name__ == "__main__":
    unittest.main()
