import pytest

from alfred.assistant.intents import Followups, extract_slot_answer, parse_intent, parse_intents


@pytest.mark.parametrize("phrase,site,query", [
    ("google python dataclass slots", "google", "python dataclass slots"),
    ("search google for best ramen near me", "google", "best ramen near me"),
    ("search for pune weather", "google", "pune weather"),
    ("look up quantum computing on wikipedia", "wikipedia", "quantum computing"),
    ("search wikipedia for alan turing", "wikipedia", "alan turing"),
    ("search github for pynput", "github", "pynput"),
    ("navigate to pune airport", "maps", "pune airport"),
    ("directions to the taj mahal", "maps", "the taj mahal"),
    ("show me cafes near koregaon park on maps", "maps", "cafes near koregaon park"),
])
def test_search_intents(phrase, site, query):
    intent = parse_intent(phrase)
    assert intent is not None and intent.kind == "search"
    assert (intent.arg, intent.extra) == (site, query)


@pytest.mark.parametrize("phrase,site", [("open yotube", "youtube"), ("open gmial", "gmail"), ("open githb", "github")])
def test_typos_in_site_names(phrase, site):
    assert parse_intent(phrase) == parse_intent(f"open {site}")


@pytest.mark.parametrize("phrase", ["open chrome", "open notepad", "open vscode", "open code", "open excel"])
def test_app_names_are_not_mistaken_for_sites(phrase):
    intent = parse_intent(phrase)
    assert intent is not None and intent.kind == "open_any"       # resolved later against what is installed


def test_typo_in_youtube_word_inside_sentence():
    intent = parse_intent("in yotube play lofi")
    assert intent and intent.kind == "play" and intent.arg == "lofi"


def test_vague_youtube_request_asks_for_a_topic():
    for phrase in ["open the top video in youtube", "play something on youtube", "in youtube open the latest video"]:
        intent = parse_intent(phrase)
        assert intent is not None and intent.kind == "need_query", phrase


def test_chained_requests():
    kinds = [i.kind for i in parse_intents("open gmail and github")]
    assert kinds == ["open_site", "open_site"]
    kinds = [i.kind for i in parse_intents("play lofi beats and then open claude")]
    assert kinds == ["play", "ask_ai"]   # opening Claude with no prompt just opens it
    # a single request is still a single intent, and "open youtube and play X" does not open youtube twice
    assert [i.kind for i in parse_intents("open youtube and play doomsday trailer")] == ["play"]
    assert parse_intents("play tom and jerry")[0].arg == "tom and jerry"
    assert parse_intents("hello there") == []


@pytest.mark.parametrize("reply,expected", [
    ("the movie name is dooms day", "dooms day"),
    ("its called dune part two", "dune part two"),
    ("dooms day", "dooms day"),
    ("it's lofi beats", "lofi beats"),
])
def test_slot_answer_extraction(reply, expected):
    assert extract_slot_answer(reply) == expected


def test_followups_hold_one_pending_slot_and_the_last_action():
    f = Followups()
    f.ask("youtube", newest=True)
    assert f.take() == ("youtube", True) and f.take() is None
    intent = parse_intent("open gmail")
    f.remember([intent])
    assert f.last == [intent]


@pytest.mark.parametrize("phrase,kind,arg,extra", [
    ("can you play top 1 movie in india in netflix", "netflix_top", "india", "movie"),
    ("play the top 3 movies in the united states on netflix", "netflix_top", "united states", "movie"),
    ("play stranger things on netflix", "play_on", "netflix", "stranger things"),
    ("play arijit singh on spotify", "play_on", "spotify", "arijit singh"),
    ("play stranger things in the netflix app", "play_in_app", "netflix", "stranger things"),
    ("search netflix for dune", "search", "netflix", "dune"),
])
def test_play_on_other_services_never_goes_to_youtube(phrase, kind, arg, extra):
    intent = parse_intent(phrase)
    assert intent is not None and (intent.kind, intent.arg, intent.extra) == (kind, arg, extra)


def test_play_after_opening_netflix_means_netflix_not_youtube():
    intents = parse_intents("can you open netflix and play latest movie")
    assert [(i.kind, i.arg, i.extra) for i in intents] == [("play_in_app", "netflix", "latest movie")]    # one launch
    assert [i.kind for i in parse_intents("open netflix and play lofi on youtube")] == ["open_site", "play"]
    assert [i.kind for i in parse_intents("open youtube and play doomsday trailer")] == ["play"]
    assert parse_intent("netflix and chill tonight") is None


def test_bare_service_names_are_not_search_commands():
    assert parse_intent("spotify is not working") is None
