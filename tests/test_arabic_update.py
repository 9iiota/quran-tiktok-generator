import pytest

from qtg import arabic_update as au
from qtg import cli, config, pipeline
from qtg.library import Line, Recitation

# Ali 'Imran 3:16-17 in the current (Uthmani) text, as quran.com returns it
VERSES = {
    16: "ٱلَّذِينَ يَقُولُونَ رَبَّنَآ إِنَّنَآ ءَامَنَّا فَٱغْفِرْ لَنَا ذُنُوبَنَا وَقِنَا عَذَابَ ٱلنَّارِ",
    17: "ٱلصَّـٰبِرِينَ وَٱلصَّـٰدِقِينَ وَٱلْقَـٰنِتِينَ وَٱلْمُنفِقِينَ وَٱلْمُسْتَغْفِرِينَ بِٱلْأَسْحَارِ",
}
# ...and how your older file split it, in the older spelling (with a repeated line)
OLD = [
    (16, True, "الَّذِينَ يَقُولُونَ رَبَّنَا إِنَّنَا ءَامَنَّا"),
    (16, False, "فَاغْفِرْ لَنَا ذُنُوبَنَا"),
    (16, False, "فَاغْفِرْ لَنَا ذُنُوبَنَا"),
    (16, False, "وَقِنَا عَذَابَ النَّارِ"),
    (17, True, "الصَّبِرِينَ"),
    (17, False, "وَالصَّدِقِينَ"),
]


def lines(rows):
    return [Line(i, verse, starts, text) for i, (verse, starts, text) in enumerate(rows, start=1)]


def test_old_lines_get_the_current_text_with_the_same_splits():
    proposals = au.propose(lines(OLD), VERSES)
    assert [p.new for p in proposals] == [
        "ٱلَّذِينَ يَقُولُونَ رَبَّنَآ إِنَّنَآ ءَامَنَّا",
        "فَٱغْفِرْ لَنَا ذُنُوبَنَا",
        "فَٱغْفِرْ لَنَا ذُنُوبَنَا",  # the repeat stays a repeat
        "وَقِنَا عَذَابَ ٱلنَّارِ",
        "ٱلصَّـٰبِرِينَ",
        "وَٱلصَّـٰدِقِينَ",
    ]
    assert au.summary(proposals) == {"same": 0, "updated": 6, "check": 0, "outdated": 6}


def test_every_line_is_updated_but_only_spelling_differences_count_as_old():
    verses = {29: "مُّحَمَّدٌ رَّسُولُ ٱللَّهِ ۚ وَٱلَّذِينَ مَعَهُۥٓ أَشِدَّآءُ"}
    current = lines([(29, True, "مُّحَمَّدٌ رَّسُولُ ٱللَّهِ"), (29, False, "وَٱلَّذِينَ مَعَهُۥٓ أَشِدَّآءُ")])
    first, second = au.propose(current, verses)
    # a current line missing its stop mark still gets it...
    assert (first.new, first.status, first.outdated) == ("مُّحَمَّدٌ رَّسُولُ ٱللَّهِ ۚ", "updated", False)
    # ...and a line that is exactly current is left as it is
    assert (second.status, second.outdated) == ("same", False)
    old = lines([(29, True, "مُّحَمَّدٌ رَّسُولُ اللَّهِ")])
    proposal = au.propose(old, verses)[0]
    assert (proposal.new, proposal.outdated) == ("مُّحَمَّدٌ رَّسُولُ ٱللَّهِ ۚ", True)


def test_rub_el_hizb_sign_is_left_out():
    verses = {41: "۞ وَيَـٰقَوْمِ مَا لِىٓ أَدْعُوكُمْ"}
    proposal = au.propose(lines([(41, True, "وَيَقَوْمِ مَا لِى أَدْعُوكُمْ")]), verses)[0]
    assert proposal.new == "وَيَـٰقَوْمِ مَا لِىٓ أَدْعُوكُمْ"


def test_a_weak_match_is_still_replaced_but_flagged_for_checking():
    proposal = au.propose(lines([(16, True, "هذا نص لا علاقة له")]), VERSES)[0]
    assert proposal.status == "check" and proposal.changed and proposal.score < au.SURE


def test_word_diff_highlights_wording_not_diacritics():
    old, new = au.word_diff("الصَّبِرِينَ وَالصَّدِقِينَ", "ٱلصَّـٰبِرِينَ وَٱلْقَـٰنِتِينَ ۚ")
    assert [w["changed"] for w in old] == [False, True]  # same word, other spelling: not highlighted
    assert [w["changed"] for w in new] == [False, True, False]  # different word: highlighted; ۚ never


@pytest.fixture
def recitation(tmp_path, monkeypatch):
    folder = tmp_path / "Reciter" / "Ali 'Imran (3.16-17)"
    folder.mkdir(parents=True)
    rows = ["verse,ar,en"] + [f"{'3:' + str(v) if s else ''},{t},EN {i}" for i, (v, s, t) in enumerate(OLD)]
    (folder / "chapter.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    class FakeQuran:
        def arabic(self, chapter):
            return [VERSES.get(v, "") for v in range(1, 201)]

    monkeypatch.setattr(pipeline, "quran_client", lambda s: FakeQuran())
    return Recitation(folder)


def test_applying_changes_only_the_arabic_and_keeps_a_backup(recitation):
    before = recitation.lines_path.read_text(encoding="utf-8")
    proposals = pipeline.arabic_proposals(config.load(), recitation)
    assert pipeline.apply_arabic(recitation, proposals) == 6
    assert recitation.lines_path.with_name("chapter.csv.bak").read_text(encoding="utf-8") == before
    updated = recitation.lines
    assert updated[0].arabic.startswith("ٱلَّذِينَ")
    assert [l.translations["en"] for l in updated] == [f"EN {i}" for i in range(6)]
    assert [(l.verse, l.starts_verse) for l in updated] == [(v, s) for v, s, _ in OLD]


def test_cli_previews_without_writing(recitation, capsys, monkeypatch):
    settings = config.load()
    settings.recitations_dir = recitation.folder.parent.parent
    before = recitation.lines_path.read_text(encoding="utf-8")
    assert cli.cmd_arabic(settings, cli.parser().parse_args(["arabic", "imran"])) == 0
    assert recitation.lines_path.read_text(encoding="utf-8") == before
    assert "6 lines to update" in capsys.readouterr().out
    assert cli.cmd_arabic(settings, cli.parser().parse_args(["arabic", "imran", "--apply"])) == 0
    assert recitation.lines_path.read_text(encoding="utf-8") != before


def test_gui_endpoints(recitation, monkeypatch):
    from qtg.gui.server import create_app

    settings = config.load()
    settings.recitations_dir = recitation.folder.parent.parent
    client = create_app(settings).test_client()
    rid = "Reciter/Ali 'Imran (3.16-17)"
    detail = client.get(f"/api/recitation?r={rid}").json
    assert detail["old_arabic"] == 6 and detail["missing_languages"] == ["nl"]
    data = client.get(f"/api/recitation/arabic?r={rid}").json
    assert data["summary"]["updated"] == 6 and data["proposals"][1]["new"] == "فَٱغْفِرْ لَنَا ذُنُوبَنَا"
    assert [w["changed"] for w in data["proposals"][1]["new_words"]] == [False, False, False]
    assert recitation.lines_path.read_text(encoding="utf-8").count("ٱ") == 0  # nothing saved yet
    result = client.post("/api/recitation/arabic", json={"r": rid}).json  # "Replace all lines and save"
    assert result["changed"] == 6 and result["detail"]["old_arabic"] == 0
    assert recitation.lines_path.with_name("chapter.csv.bak").is_file()


def test_updater_gives_the_same_text_as_a_new_chapter_csv(tmp_path):
    """A whole verse from the updater must equal the verse a new chapter.csv gets."""
    from qtg import quran

    raw = {41: "۞ وَيَـٰقَوْمِ مَا لِىٓ أَدْعُوكُمْ إِلَى ٱلنَّجَوٰةِ ۖ وَتَدْعُونَنِىٓ إِلَى ٱلنَّارِ",
           42: "أُو۟لَـٰٓئِكَ عَلَىٰ هُدًى ۖ وَأُو۟لَـٰٓئِكَ هُمُ ٱلْمُفْلِحُونَ"}
    client = quran.QuranClient(tmp_path)
    client._get = lambda name, url: {"verses": [{"text_uthmani": raw.get(v, "")} for v in range(1, 50)]}
    fetched = client.arabic(40)  # what init/new write into a new chapter.csv
    verses = {v: fetched[v - 1] for v in raw}
    assert "۞" not in fetched[40] and "۟" not in fetched[41]
    old = lines([(41, True, "وَيَقَوْمِ مَا لِى أَدْعُوكُمْ إِلَى النَّجَوةِ وَتَدْعُونَنِى إِلَى النَّارِ"),
                 (42, True, "أُولَئِكَ عَلَى هُدًى وَأُولَئِكَ هُمُ الْمُفْلِحُونَ")])
    assert [p.new for p in au.propose(old, verses)] == [fetched[40], fetched[41]]


def test_quran_com_is_asked_politely(tmp_path, monkeypatch):
    """Spaced-out requests, retries after 'too many requests', and a cache so it's asked once."""
    from qtg import quran

    class Response:
        def __init__(self, status, headers=None):
            self.status_code, self.headers = status, headers or {}

        def raise_for_status(self):
            if self.status_code >= 400:
                import requests
                raise requests.HTTPError(str(self.status_code))

        def json(self):
            return {"verses": [{"text_uthmani": "قُلْ هُوَ ٱللَّهُ أَحَدٌ"}]}

    replies = [Response(429, {"Retry-After": "2"}), Response(503), Response(200)]
    calls, sleeps = [], []
    monkeypatch.setattr(quran.requests, "get", lambda url, timeout: calls.append(url) or replies.pop(0))
    monkeypatch.setattr(quran.time, "sleep", sleeps.append)
    client = quran.QuranClient(tmp_path)
    assert client.arabic(112) == ["قُلْ هُوَ ٱللَّهُ أَحَدٌ"]
    assert len(calls) == 3  # two failures retried
    assert 2.0 in sleeps  # waited as long as quran.com asked
    assert client.arabic(112) and len(calls) == 3  # second time: from the cache, no request


def test_quran_com_gives_up_with_a_clear_error(tmp_path, monkeypatch):
    from qtg import quran

    class Busy:
        status_code, headers = 429, {}

        def raise_for_status(self):
            import requests
            raise requests.HTTPError("429 Too Many Requests")

    monkeypatch.setattr(quran.requests, "get", lambda url, timeout: Busy())
    monkeypatch.setattr(quran.time, "sleep", lambda s: None)
    with pytest.raises(ConnectionError, match="quran.com"):
        quran.QuranClient(tmp_path).arabic(1)


def test_update_all_arabic(recitation):
    from qtg.gui import service

    settings = config.load()
    settings.recitations_dir = recitation.folder.parent.parent
    overview = service.old_arabic_overview(settings)
    assert [(r["id"], r["outdated"]) for r in overview["recitations"]] == [("Reciter/Ali 'Imran (3.16-17)", 6)]
    result = service.update_all_arabic(settings, [r["id"] for r in overview["recitations"]])
    assert result == {"results": [{"id": "Reciter/Ali 'Imran (3.16-17)", "changed": 6}],
                      "changed": 6, "updated": 1}
    assert service.old_arabic_overview(settings)["recitations"] == []
    assert recitation.lines_path.with_name("chapter.csv.bak").is_file()
