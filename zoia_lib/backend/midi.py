import ctypes
import os
import sys
from collections import deque
from threading import Event, Lock, Thread
from time import monotonic


CLOCK = 0xF8
START = 0xFA
CONTINUE = 0xFB
STOP = 0xFC
CLOCKS_PER_BEAT = 24
BYPASS_CC = 60


def _check_midi_service():
    # RtMidi can terminate the process if its native client cannot initialize.
    if sys.platform == "darwin":
        foundation = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core_midi = ctypes.CDLL("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
        foundation.CFStringCreateWithCString.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32)
        foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
        foundation.CFRelease.argtypes = (ctypes.c_void_p,)
        core_midi.MIDIClientCreate.argtypes = (
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)
        )
        name = foundation.CFStringCreateWithCString(None, b"ZOIA Librarian", 0x08000100)
        if not name:
            raise RuntimeError("Could not allocate the CoreMIDI client name.")
        client = ctypes.c_uint32()
        try:
            status = core_midi.MIDIClientCreate(name, None, None, ctypes.byref(client))
        finally:
            foundation.CFRelease(name)
        if status:
            raise RuntimeError(f"CoreMIDI is unavailable ({status}).")
        core_midi.MIDIClientDispose(client)
    elif sys.platform.startswith("linux") and not os.access("/dev/snd/seq", os.R_OK | os.W_OK):
        raise RuntimeError("The ALSA MIDI sequencer (/dev/snd/seq) is unavailable.")


class MidiConnection:
    def __init__(self):
        self.input = None
        self.output = None
        self.clock_error = None
        self._clock = None
        self._clock_stop = Event()
        self._send_lock = Lock()

    @staticmethod
    def _backend():
        import rtmidi2

        _check_midi_service()
        return rtmidi2

    def ports(self):
        backend = self._backend()
        return backend.MidiIn().ports, backend.MidiOut().ports

    def connect(self, input_port, output_port):
        self.close()
        self.clock_error = None
        backend = self._backend()
        try:
            if input_port is not None:
                self.input = backend.MidiIn()
                self.input.ignore_types(False, False, True)
                self._open_port(self.input, input_port)
            if output_port is not None:
                self.output = backend.MidiOut()
                self._open_port(self.output, output_port)
        except Exception:
            self.close()
            raise

    @staticmethod
    def _open_port(port, selection):
        index, name = selection
        names = port.ports
        if index >= len(names) or names[index] != name:
            raise RuntimeError("The MIDI ports changed. Refresh ports and select again.")
        port.open_port(index)

    def close(self):
        try:
            self.stop_clock()
        finally:
            try:
                if self.input is not None:
                    self.input.close_port()
            finally:
                try:
                    if self.output is not None:
                        self.output.close_port()
                finally:
                    self.input = self.output = None

    def send_cc(self, channel, controller, value):
        self._send(0xB0 | (channel - 1), controller, value)

    def send_sysex(self, message):
        self._send(*message)

    def _send(self, *message):
        with self._send_lock:
            self.output.send_raw(*message)

    def start_clock(self, bpm):
        self.stop_clock()
        self.clock_error = None
        self._send(START)
        self._clock_stop.clear()
        self._clock = Thread(target=self._run_clock, args=(bpm,), daemon=True)
        self._clock.start()

    def _run_clock(self, bpm):
        interval = 60 / (bpm * CLOCKS_PER_BEAT)
        deadline = monotonic() + interval
        try:
            while not self._clock_stop.wait(max(0, deadline - monotonic())):
                self._send(CLOCK)
                deadline += interval
                # Skip missed pulses after a long scheduling delay.
                if deadline <= monotonic():
                    deadline = monotonic() + interval
        except Exception as error:
            self.clock_error = error

    def stop_clock(self):
        if self._clock is not None:
            self._clock_stop.set()
            self._clock.join()
            self._clock = None
            self._send(STOP)

    @property
    def clock_running(self):
        return self._clock is not None

    def receive(self):
        if self.input is not None:
            # Limit each batch so busy ports cannot monopolize the GUI thread.
            for _ in range(256):
                message = self.input.get_message()
                if not message:
                    break
                yield message, self.input.deltatime


class IncomingClock:
    def __init__(self):
        self._intervals = deque(maxlen=CLOCKS_PER_BEAT)
        self._reset()

    def _reset(self):
        self._intervals.clear()
        self._last_tick = None
        self._elapsed = 0.0

    def feed(self, status, delta):
        # RtMidi reports time since the previous message, including intervening CCs.
        self._elapsed += delta
        if status in (START, CONTINUE, STOP):
            self._reset()
        elif status == CLOCK:
            if self._last_tick is not None and self._elapsed > 0:
                if self._elapsed > 1:
                    self._intervals.clear()
                else:
                    self._intervals.append(self._elapsed)
            self._elapsed = 0.0
            self._last_tick = monotonic()

    @property
    def bpm(self):
        if self._intervals and monotonic() - self._last_tick < 1:
            return 60 * len(self._intervals) / (CLOCKS_PER_BEAT * sum(self._intervals))
        return None
