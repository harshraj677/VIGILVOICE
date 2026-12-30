"""Finding a name in any of the three scripts, and the file names of recordings."""
from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import DEV, FORM, LOCAL, Database, query, send
from fastapi.testclient import TestClient
from test_dashboard import D, MON, OTHER, recording
from test_detection_flow import THREAT, Scripted, call_with, quoting, run

from vigilvoice import file_names
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.names import marks, pattern, says
from vigilvoice.recording_crypto import KEY_BYTES, KeyRing, is_sealed
from vigilvoice.storage import LocalAudioStore

SAME = [("Ravi", "रवि आया"), ("Ravi", "ರವಿಗೆ ಹೇಳು"), ("रवि", "Tell Ravi."), ("ರವಿ", "tell ravi"),
        ("Suresh", "सुरेश को"), ("Suresh", "ಸುರೇಶನನ್ನು"), ("Sooresh", "Suresh"),
        ("ಸುರೇಶ್", "सुरेश"), ("Krishna", "कृष्ण"), ("ಕೃಷ್ಣ", "Krishna"), ("Ram", "राम"),
        ("Laxmi", "लक्ष्मी"), ("Lakshmi", "ಲಕ್ಷ್ಮಿ"), ("मंजुनाथ", "Manjunath"),
        ("Anand", "आनंद"), ("Anand", "आनन्द"), ("Ravi Kumar", "रवि कुमार"),
        ("Mohammed", "मोहम्मद"), ("Venkatesh", "ವೆಂಕಟೇಶ್")]
OTHERS = [("Ram", "रमेश"), ("Ram", "ರಮೇಶ"), ("Ravi", "Rave party"), ("Ravi", "travis"),
          ("Suresh", "सुरेखा"), ("Raju", "राजा"), ("राम", "Ramesh"), ("Anil", "सुनील")]


@pytest.mark.parametrize(("name", "line"), SAME)
def test_a_name_is_found_in_any_script(db: Database, name: str, line: str) -> None:
    sound = pattern(name)
    assert sound and re.search(sound, line, re.IGNORECASE)
    assert query(db.owner, "SELECT CAST(:t AS text) ~* CAST(:p AS text)", t=line, p=sound) == [
        (True,)]  # PostgreSQL reads the pattern in the same way


@pytest.mark.parametrize(("name", "line"), OTHERS)
def test_another_name_is_not(name: str, line: str) -> None:
    sound = pattern(name)
    assert sound and not re.search(sound, line, re.IGNORECASE)


def test_short_words_and_signs_are_found_by_their_letters_only() -> None:
    assert [pattern(x) for x in ("the", "a", "123", "100%", "__", "(a|b)*", "ра")] == [None] * 7


def test_marks_count_as_javascript_does() -> None:
    line = "😀 ರವಿಗೆ ಹೇಳು"
    [(a, b)] = marks("Ravi", line)
    assert line.encode("utf-16-le")[a * 2:b * 2].decode("utf-16-le") == "ರವಿಗೆ"


def test_search_finds_a_name_in_every_script_and_says_how(cfg: Settings, db: Database) -> None:
    call = recording(db, lines=("Tell Ravi to wait", "रवि को बोलो", "ರವಿಗೆ ಹೇಳು", "Rave music"))
    recording(db, prison="prison-b", lines=("रवि",))
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        for q in ("ravi", "रवि", "ರವಿ"):
            found = api.get(D + "/search", headers=MON, params={"q": q}).json()["results"]
            assert [x["text"] for x in found] == ["Tell Ravi to wait", "रवि को बोलो", "ರವಿಗೆ ಹೇಳು"]
            assert {x["callId"] for x in found} == {call} and all(x["marks"] for x in found)
            assert sorted(x["match"] for x in found) == ["letters", "sound", "sound"]


# File names

@pytest.mark.parametrize(("given", "kept"), [
    ("ravi call.wav", "ravi call.wav"), ("../../etc/ರವಿ ಕರೆ.mp3", "ರವಿ ಕರೆ.mp3"),
    ("C:\\Users\\x\\call.wav", "call.wav"), ("a\u202egpj.wav", "agpj.wav"),
    ("line\nbreak.wav", "linebreak.wav"), ("", None), (None, None), ("x/", None)])
def test_a_file_name_is_cleaned(given: str | None, kept: str | None) -> None:
    assert file_names.clean(given) == kept


def test_a_long_file_name_keeps_its_ending() -> None:
    kept = file_names.clean("n" * 500 + ".wav")
    assert kept and len(kept) == file_names.LONGEST and kept.endswith(".wav")


def test_a_file_name_is_encrypted_like_the_recording(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path, ring=KeyRing.of(b"k" * KEY_BYTES))
    call = uuid4()
    file_names.save(store, call, "ravi call.wav")
    path = store.path(file_names.key_of(call))
    assert is_sealed(path) and b"ravi" not in path.read_bytes()
    assert file_names.read(store, [call, uuid4()]) == {call: "ravi call.wav"}
    assert file_names.read(LocalAudioStore(tmp_path), [call]) == {}  # without the key: no name


def test_recordings_are_found_by_file_name_authority_and_number(cfg: Settings, db: Database
                                                                ) -> None:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        call = send(api, name="रवि call 2.wav", data={**FORM, "authorityRef": "ORDER-77"}
                    ).json()["callId"]
        old = recording(db, lines=("one",))  # from before names were kept

        def ids(headers: dict[str, str] = MON, **q: str) -> list[str]:
            r = api.get(D + "/calls", headers=headers, params=q)
            assert r.status_code == 200, r.text
            return [c["callId"] for c in r.json()["calls"]]

        for q in ("CALL 2", "Ravi", "रवि", "order-77", call[:8]):
            assert ids(q=q) == [call], q
        assert ids(q="nobody") == [] and ids(q="%") == [] and set(ids()) == {call, old}
        assert ids(OTHER, q="Ravi") == []
        shown = {c["callId"]: c["fileName"] for c in
                 api.get(D + "/calls", headers=MON).json()["calls"]}
        assert shown == {call: "रवि call 2.wav", old: None}
        assert api.get(f"{D}/calls/{call}", headers=MON).json()["fileName"] == "रवि call 2.wav"
        assert send(api, headers=DEV, name="other.wav", data={**FORM, "authorityRef": "ORDER-77"},
                    key=str(uuid4())).status_code == 409  # the same audio: the first name stays
    logged = query(db.owner, "SELECT detail::text FROM audit_log")
    assert not any("call 2" in str(x[0]) or "रवि" in str(x[0]) for x in logged)


def test_the_history_filters_by_what_was_found(cfg: Settings, db: Database) -> None:
    quiet, (loud, _) = recording(db, lines=("one",)), call_with(db, THREAT)
    run(cfg, Scripted(quoting("I will break his legs", "threat")))
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        def ids(**q: str) -> list[str]:
            return [c["callId"] for c in
                    api.get(D + "/calls", headers=MON, params=q).json()["calls"]]
        assert ids(waiting="true") == [loud] and set(ids()) == {quiet, loud}
        assert ids(category="threat") == [loud] and ids(category="escape") == []
        assert api.get(D + "/calls", headers=MON, params={"category": "x"}).status_code == 422
