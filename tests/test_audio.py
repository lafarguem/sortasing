import subprocess

from zong import audio


def test_a_phone_gets_apple_lossless_as_an_mp3(tmp_path):
    wav, take = tmp_path / "take.wav", tmp_path / "take.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", str(wav)], check=True)
    audio.export(wav, take, 0, 2)
    kind, sound = audio.for_phones(take)
    assert kind == "audio/mpeg"
    sent = tmp_path / "sent.mp3"
    sent.write_bytes(sound)
    assert abs(len(audio.load(sent)) / audio.SAMPLE_RATE - 2) < 0.1
    assert audio.for_phones(sent) == ("audio/mpeg", sound)  # as it is
