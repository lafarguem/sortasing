import subprocess
import sys


def test_commands_start_without_loading_the_audio_libraries():
    # torch alone took half a second to import, before every command: even `sorta --help` and `sorta songs`.
    code = ("import sys, sortasing.cli; "
            "print(sorted({'torch', 'librosa', 'demucs', 'mlx_whisper', 'sounddevice'} & set(sys.modules)))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"
