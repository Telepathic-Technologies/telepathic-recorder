#!/usr/bin/env python3
"""Focused copy-typing + eight-channel EEG; no screen or global key capture."""
import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from eeg_bridge import host_ns

PROMPTS = [
    'The quiet room has a window facing the garden.',
    'Please place the small book beside the lamp.',
    'A blue bicycle rests near the wooden fence.',
    'We walked along the river before breakfast.',
    'The train arrives early on Monday morning.',
    'Keep your hands relaxed while you type this sentence.',
    'Fresh bread and warm tea are on the table.',
    'The afternoon sunlight moves across the floor.',
    'I wrote a short note and closed the notebook.',
    'Several small birds landed on the empty bench.',
]


class Session:
    def __init__(self, parent, participant, seed):
        self.path = Path(parent).expanduser() / ('typing-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8])
        self.path.mkdir(parents=True, mode=0o700)
        os.chmod(self.path, 0o700)
        self.events = self.open_file('events.jsonl')
        self.keys = self.open_file('keyboard.jsonl')
        self.closed = False
        self.metadata = {'format_version': 1, 'mode': 'typing_only', 'state': 'open',
                         'participant': participant, 'task': 'copy-typing', 'seed': seed,
                         'eeg_required': True, 'expected_eeg_channels': 8,
                         'screen_recorded': False, 'audio_recorded': False,
                         'keyboard_scope': 'focused task input only', 'keyboard_text_recorded': True,
                         'clock': 'mach_absolute_time', 'key_timing': 'Tk callback receipt; raw Tk event time preserved',
                         'physical_alignment_verified': False}
        self.save()
        self.log('session_start', consent='user pressed Start on the recording notice')

    def open_file(self, name):
        return os.fdopen(os.open(self.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', buffering=1)

    def save(self):
        temporary = self.path / 'session.tmp'
        temporary.write_text(json.dumps(self.metadata, indent=2))
        temporary.replace(self.path / 'session.json')

    def log(self, kind, **fields):
        if self.closed:
            return
        stamp = fields.pop('host_ns', host_ns())
        row = {'type': kind, 'host_ns': stamp, **fields}
        target = self.keys if kind in ('down', 'up') else self.events
        target.write(json.dumps(row) + '\n')

    def close(self, error=False):
        if self.closed:
            return
        try:
            self.log('session_end')
            self.metadata.update(state='error' if error else 'closed', ended_host_ns=host_ns())
            self.save()
        finally:
            self.closed = True
            for file in (self.events, self.keys):
                try:
                    file.flush()
                    os.fsync(file.fileno())
                finally:
                    file.close()


class Task:
    def __init__(self, root, args):
        import tkinter as tk
        from tkinter import ttk
        self.root, self.args, self.tk = root, args, tk
        self.session = None
        self.child = None
        self.files = []
        self.part = 0
        self.active = False
        self.stopping = False
        self.exiting = False
        self.failed = False
        self.trial_open = False
        self.trial = 0
        self.await_next = False
        rng = random.Random(args.seed)
        self.prompts = [PROMPTS[i % len(PROMPTS)] for i in range(args.trials)]
        rng.shuffle(self.prompts)
        root.title('Telepathic · Typing training')
        root.geometry('820x490')
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Typing training', font=('', 24, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='Records EEG and keys typed in this field. No screen or background keyboard capture.', wraplength=740).pack(anchor='w', pady=10)
        self.status = tk.StringVar(value='Press Start to consent and connect EEG. Paste is disabled; press Enter after each sentence.')
        ttk.Label(frame, textvariable=self.status, wraplength=740).pack(anchor='w', pady=8)
        self.prompt = tk.StringVar(value='An eight-channel EEG LSL stream with valid timestamps is required.')
        ttk.Label(frame, textvariable=self.prompt, font=('', 18), wraplength=740).pack(anchor='w', pady=16)
        self.entry = tk.Text(frame, height=4, font=('', 18), wrap='word', state='disabled')
        self.entry.pack(fill='x')
        self.entry.bind('<KeyPress>', self.key_down)
        self.entry.bind('<KeyRelease>', self.key_up)
        for event in ('<<Paste>>', '<<PasteSelection>>', '<<Cut>>'):
            self.entry.bind(event, lambda _: 'break')
        self.entry.bind('<FocusOut>', lambda _: self.pause('input_focus_lost') if self.active else None)
        row = ttk.Frame(frame)
        row.pack(fill='x', pady=18)
        self.start_button = ttk.Button(row, text='Start / resume', command=self.start)
        self.start_button.pack(side='left')
        ttk.Button(row, text='Pause', command=lambda: self.pause('user_pause')).pack(side='left', padx=12)
        ttk.Button(row, text='Finish', command=self.finish).pack(side='left')
        root.protocol('WM_DELETE_WINDOW', self.exit)
        root.report_callback_exception = lambda kind, value, tb: self.fail(str(value))
        root.after(100, self.poll)

    def start(self):
        if self.active or self.child is not None or self.stopping or self.failed:
            return
        if self.session is None:
            self.session = Session(self.args.output, self.args.participant, self.args.seed)
            self.status.set('Connecting EEG and checking two seconds of timestamp causality…')
        try:
            self.part += 1
            prefix = 'part-%04d' % self.part
            self.ready = self.session.path / (prefix + '-eeg-ready.json')
            self.error_path = self.session.path / (prefix + '-eeg-stderr.log')
            self.files = [self.session.open_file(prefix + '-eeg.jsonl'), self.session.open_file(prefix + '-eeg-stderr.log')]
            self.child = subprocess.Popen([sys.executable, '-u', str(Path(__file__).with_name('eeg_bridge.py')),
                '--stream-name', self.args.stream_name, '--ready-file', str(self.ready)], stdout=self.files[0], stderr=self.files[1])
            self.deadline = time.monotonic() + 20
            self.start_button.configure(state='disabled')
            self.status.set('Connecting EEG and validating its clock. Typing is disabled until ready.')
        except Exception as exc:
            if self.child is None:
                self.close_files()
            self.fail(str(exc))

    def begin_trial(self):
        if self.trial >= len(self.prompts):
            self.finish()
            return
        self.entry.configure(state='normal')
        self.entry.delete('1.0', 'end')
        self.prompt.set(self.prompts[self.trial])
        self.await_next = False
        self.trial_open = True
        self.session.log('trial_start', trial=self.trial, part=self.part, target=self.prompts[self.trial])
        trial = self.trial
        self.root.after_idle(lambda: self.session.log('prompt_ui_idle', trial=trial) if self.active and self.trial == trial else None)
        self.status.set('Sentence %d of %d. Type it, then press Enter. Leaving the input field pauses recording.' % (self.trial+1, len(self.prompts)))
        self.entry.focus_set()

    def key_down(self, event):
        stamp = host_ns()
        if not self.active or self.root.focus_get() != self.entry:
            return 'break'
        if self.await_next:
            return 'break'
        self.session.log('down', host_ns=stamp, key_code=event.keycode, key_name=event.keysym,
                         key_char=event.char, tk_event_time_ms=event.time, modifiers=event.state, trial=self.trial, part=self.part)
        if event.keysym == 'Return':
            typed = self.entry.get('1.0', 'end-1c')
            self.session.log('trial_end', trial=self.trial, part=self.part, target=self.prompts[self.trial], typed=typed,
                             exact_match=typed == self.prompts[self.trial])
            self.trial_open = False
            self.await_next = True
            return 'break'
        if event.keysym == 'Escape':
            self.pause('escape')
            return 'break'

    def key_up(self, event):
        stamp = host_ns()
        if self.active and self.root.focus_get() == self.entry:
            self.session.log('up', host_ns=stamp, key_code=event.keycode, key_name=event.keysym,
                             tk_event_time_ms=event.time, modifiers=event.state, trial=self.trial, part=self.part)
            if event.keysym == 'Return' and self.await_next:
                self.trial += 1
                self.begin_trial()

    def pause(self, reason):
        if self.stopping:
            return
        self.active = False
        self.entry.configure(state='disabled')
        if self.session:
            try:
                self.session.log('pause_requested', reason=reason, part=self.part)
                if self.trial_open:
                    self.session.log('trial_aborted', trial=self.trial, part=self.part, reason=reason)
            except OSError:
                self.failed = True
            self.trial_open = False
        if self.child is not None and self.child.poll() is None:
            self.child.terminate()
            self.kill_at = time.monotonic() + 3
            self.stopping = True
        self.status.set('Paused. Resume manually; the current sentence restarts.')

    def fail(self, message):
        self.failed = True
        if self.session:
            try:
                self.session.log('error', message=message)
            except OSError:
                pass
        self.pause('error')
        self.status.set('Stopped: ' + message)
        self.start_button.configure(state='disabled')

    def finish(self):
        self.pause('session_end')
        self.exiting = True

    def exit(self):
        self.finish()

    def poll(self):
        try:
            if self.child is not None:
                code = self.child.poll()
                if self.stopping:
                    if code is None and time.monotonic() > self.kill_at:
                        self.child.kill()
                    if code is not None:
                        self.child = None
                        self.stopping = False
                        self.close_files()
                        self.start_button.configure(state='disabled' if self.failed else 'normal')
                elif code is not None:
                    self.child = None
                    self.close_files()
                    detail = self.error_path.read_text()[-1200:]
                    self.fail('EEG bridge exited. ' + detail)
                elif not self.active:
                    if self.ready.exists():
                        self.active = True
                        self.session.log('recording_started', part=self.part, unix_ns=time.time_ns())
                        self.begin_trial()
                    elif time.monotonic() > self.deadline:
                        self.fail('EEG calibration timed out.')
            if self.exiting and self.child is None:
                if self.session:
                    self.session.close(error=self.failed)
                    print('Saved locally:', self.session.path)
                self.root.destroy()
                return
        except Exception as exc:
            self.fail(str(exc))
        self.root.after(100, self.poll)

    def close_files(self):
        for file in self.files:
            file.close()
        self.files = []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stream-name', default='')
    parser.add_argument('--output', default=str(Path.home() / 'TelepathicRecordings'))
    parser.add_argument('--participant', default='P01')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--trials', type=int, default=10)
    args = parser.parse_args()
    if sys.platform != 'darwin' or args.trials < 1:
        parser.error('Requires macOS and at least one trial')
    import tkinter as tk
    root = tk.Tk()
    Task(root, args)
    root.mainloop()


if __name__ == '__main__':
    main()
