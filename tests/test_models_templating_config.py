import pytest

from snippethub.config import ConfigError, Settings
from snippethub.errors import ValidationError
from snippethub.models import AssetDraft, normalize_tags
from snippethub.templating import extract_variables, render


def test_variables_are_extracted_once_in_order_across_fields():
    assert extract_variables("Hi {{ name }}, {{company}}!", "Re: {{name}} / {{ticket_id}}") == (
        "name",
        "company",
        "ticket_id",
    )
    assert extract_variables("no vars {{ 1bad }} { {x} }") == ()


def test_render_substitutes_and_requires_all_values():
    assert render("Hi {{name}} from {{ org }}", {"name": "Ana", "org": "Acme"}) == "Hi Ana from Acme"
    with pytest.raises(ValidationError, match="org"):
        render("Hi {{name}} from {{org}}", {"name": "Ana", "org": "  "})
    assert render("Hi {{name}}", {}, strict=False) == "Hi {{name}}"


def test_render_never_re_expands_substituted_values():
    # a value that itself looks like a placeholder must come out literally
    assert render("A={{a}} B={{b}}", {"a": "{{b}}", "b": "X"}) == "A={{b}} B=X"


@pytest.mark.parametrize(
    "kw",
    [
        dict(title=" "),
        dict(body=""),
        dict(kind="video"),
        dict(visibility="public"),
        dict(visibility="team"),
        dict(title="x" * 201),
        dict(subject="s" * 301, kind="email"),
        dict(kind="code", language="cobol"),
        dict(tags=",".join(map(str, range(25)))),
    ],
)
def test_draft_validation_rejects_bad_input(kw):
    with pytest.raises(ValidationError):
        AssetDraft.create(**{**dict(kind="text", title="t", body="b"), **kw})


def test_draft_normalises_fields_by_kind():
    email = AssetDraft.create(kind="email", title="t", body="b", subject=" Hi ", language="python", tags=" A,a ,b")
    assert (email.subject, email.language, email.tags) == ("Hi", "plaintext", ("a", "b"))
    code = AssetDraft.create(kind="code", title="t", body="b", subject="ignored", language="python")
    assert (code.subject, code.language) == ("", "python")
    assert AssetDraft.create(kind="text", title="t", body="b", visibility="private", team_id=5).team_id is None
    assert normalize_tags(None) == ()


def load(**env):
    return Settings.from_env(environ=env)


def test_config_defaults_and_validation():
    s = load()
    assert s.admin_password is None and s.admin_username == "admin" and s.session_duration.total_seconds() == 8 * 3600
    assert "secret-password" not in repr(load(HUB_ADMIN_PASSWORD="secret-password-123"))
    for env in ({"HUB_ADMIN_PASSWORD": "short"}, {"HUB_ADMIN_USERNAME": "a b"}, {"HUB_SESSION_DURATION": "soon"},
                {"HUB_DB_JOURNAL": "BOGUS"}, {"HUB_LOGIN_MAX_ATTEMPTS": "0"}):  # fmt: skip
        with pytest.raises(ConfigError):
            load(**env)
