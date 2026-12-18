"""Text to speech with the voices already installed in Windows (System.Speech through PowerShell).

One PowerShell process stays open and reads one line per sentence from its standard input, so
the text never goes through a command line. Without Windows or PowerShell it simply stays silent.
"""
import queue
import subprocess
import sys
import threading

from .i18n import get_lang

SCRIPT = (
    "[Console]::InputEncoding=[Text.Encoding]::UTF8;"
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.Rate=1;"
    "try{$s.SelectVoiceByHints('NotSet','NotSet',0,[Globalization.CultureInfo]'%s')}catch{};"
    "while(($l=[Console]::In.ReadLine()) -ne $null){ if($l.Trim()){ $s.Speak($l) } }"
)
CULTURE = {"es": "es-ES", "en": "en-US"}
MAX_QUEUE = 4            # old announcements are dropped rather than read late


class Speaker:
    def __init__(self, enabled, log):
        self.enabled = enabled
        self.log = log
        self._q = queue.Queue()
        self._proc = None
        self._lang = None
        self._stop = threading.Event()

    def start(self):
        if sys.platform == "win32":
            threading.Thread(target=self._run, name="speech", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._q.put(None)
        self._kill()

    def say(self, text):
        if not self.enabled:
            return
        while self._q.qsize() >= MAX_QUEUE:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self._q.put(" ".join(text.split()))

    def cancel(self):
        """Stop talking now."""
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self._kill()

    def _kill(self):
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.kill()

    def _spawn(self):
        lang = get_lang()
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT % CULTURE.get(lang, "en-US")],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._lang = lang

    def _run(self):
        while not self._stop.is_set():
            text = self._q.get()
            if text is None or not self.enabled:
                continue
            try:
                if not self._proc or self._proc.poll() is not None or self._lang != get_lang():
                    self._kill()
                    self._spawn()
                self._proc.stdin.write((text + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except (OSError, ValueError) as e:
                self.log("voice: %s" % e)
                self._kill()
