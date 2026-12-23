"""Additional speech renderers. No shell interpolation of narration."""
import json
import os
import subprocess
import wave
from urllib import request

MODEL = "gpt-4o-mini-tts"
VOICES = {
    "gemini": ("Kore", "Puck", "Aoede", "Charon"),
    "openai": ("alloy", "coral", "nova", "onyx", "sage"),
    "windows": ("default",),
}


def openai(text, out, voice):
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("Не задан OPENAI_API_KEY")
    req = request.Request("https://api.openai.com/v1/audio/speech",
                          data=json.dumps(dict(model=MODEL, input=text, voice=voice,
                                               response_format="wav")).encode(),
                          headers={"Authorization": "Bearer " + key,
                                   "Content-Type": "application/json"})
    with request.urlopen(req, timeout=120) as response:
        raw = response.read()
    out.write_bytes(raw)


COMMAND = """
$ErrorActionPreference = 'Stop'
$s = New-Object -ComObject SAPI.SpVoice
$stream = New-Object -ComObject SAPI.SpFileStream
$stream.Open($env:STUDIO_WAV, 3, $false)
try {
    $s.AudioOutputStream = $stream
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
    [void]$s.Speak($text, 16)
} finally { $stream.Close() }
"""


def windows(text, out):
    import base64
    if os.name != "nt":
        raise ValueError("Требуется Windows с установленным голосом")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", COMMAND],
                   env=dict(os.environ, STUDIO_WAV=str(out.resolve())),
                   input=base64.b64encode(text.encode()), capture_output=True,
                   check=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)


def render(provider, text, out, voice):
    try:
        if provider == "windows":
            windows(text, out)
        elif provider == "openai":
            openai(text, out, voice)
        else:
            raise ValueError("Unknown speech provider")
        with wave.open(str(out), "rb") as wav:
            if not wav.readframes(1):
                raise ValueError("Пустой WAV")
    except Exception:
        out.unlink(missing_ok=True)
        raise
